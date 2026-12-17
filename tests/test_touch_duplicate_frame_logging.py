from services.host8155_adapter import Host8155LineAdapter
from core.analyzer import Analyzer
from services.touch_event_extractor import TouchEventExtractor


FRAME_X = "0x1 0x2 0x1 0x90 0x9 0xcf 0x5 0x5b 0x2 0xc0 0x2 0xa7 0x5 0x58 0 0x95"
FRAME_SINGLE = "0x1 0x2 0x1 0x90 0x9 0xc1 0x5 0x9f 0x2 0xc0 0 0xcb 0x5 0x75 0 0xa"


def line(ts, frame, prefix="id=0, down, x=1, y=1", device="ivi_touch"):
    return f"{ts} ads_service.65576 slog2 [INFO]: {device}[ads_touch_info_proc,606] touch_num:2, {prefix}, standard frame:[{frame}]"


def analyzer_events(lines, tmp_path):
    path = tmp_path / "touch.log"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    cfg = {"device_mapping": {}, "log_filters": {}, "buttons": []}
    result = Analyzer(cfg, []).run([path])
    return result.touch_events


def test_single_line_multitouch_decodes_all_points_without_second_record():
    events = TouchEventExtractor().extract([line("2024-01-01 00:00:52.701", FRAME_SINGLE)])
    assert [(e["fingerId"], e["eventType"], e["x"], e["y"]) for e in events] == [
        ("ID1", "move", 0x09C1, 0x059F),
        ("ID2", "down", 0x00CB, 0x0575),
    ]


def test_analyzer_touch_admission_skips_extractor_for_impossible_line(tmp_path, monkeypatch):
    path = tmp_path / "ordinary.log"
    path.write_text(
        "2024-01-01 00:00:01.000 [INFO]: ordinary runtime line\n",
        encoding="utf-8",
    )
    calls = []

    def counted_extract(self, lines):
        calls.extend(lines)
        return []

    monkeypatch.setattr(TouchEventExtractor, "extract", counted_extract)
    result = Analyzer({"device_mapping": {}, "log_filters": {}, "buttons": []}, []).run([path])
    assert result.errors == []
    assert result.touch_events == []
    assert calls == []


def test_analyzer_touch_admission_keeps_all_finger_leave_without_frame_identity(tmp_path, monkeypatch):
    path = tmp_path / "all_leave.log"
    source = "2024-01-01 00:00:01.000 [INFO]: ivi_touch[x] ====ALL FINGER LEAVE!==="
    path.write_text(source + "\n", encoding="utf-8")
    calls = []
    original_extract = TouchEventExtractor.extract

    def counted_extract(self, lines):
        calls.extend(lines)
        return original_extract(self, lines)

    monkeypatch.setattr(TouchEventExtractor, "extract", counted_extract)
    result = Analyzer({"device_mapping": {}, "log_filters": {}, "buttons": []}, []).run([path])
    assert calls == [source]
    assert [event["eventType"] for event in result.touch_events] == ["all_finger_leave"]


def test_analyzer_touch_admission_keeps_valid_frame(tmp_path, monkeypatch):
    source = line("2024-01-01 00:00:01.000", FRAME_SINGLE)
    path = tmp_path / "frame.log"
    path.write_text(source + "\n", encoding="utf-8")
    calls = []
    original_extract = TouchEventExtractor.extract

    def counted_extract(self, lines):
        calls.extend(lines)
        return original_extract(self, lines)

    monkeypatch.setattr(TouchEventExtractor, "extract", counted_extract)
    result = Analyzer({"device_mapping": {}, "log_filters": {}, "buttons": []}, []).run([path])
    assert calls == [source]
    assert len(result.touch_events) == 2


def test_analyzer_passes_each_file_identity_without_cross_file_mixing(tmp_path, monkeypatch):
    first = tmp_path / "first.log"
    second = tmp_path / "second.log"
    first_line = line("2024-01-01 00:00:01.000", FRAME_SINGLE)
    second_line = line("2024-01-01 00:00:02.000", FRAME_X)
    first.write_text(first_line + "\n", encoding="utf-8")
    second.write_text(second_line + "\n", encoding="utf-8")

    adapter_sources = []
    frame_sources = []
    original_adapter_parse = Host8155LineAdapter.parse
    original_frame_identity = TouchEventExtractor.frame_identity

    def capture_adapter_source(cls, source_line, *, source=""):
        adapter_sources.append(source)
        return original_adapter_parse(source_line, source=source)

    def capture_frame_source(cls, source_line, source_identity=""):
        frame_sources.append(source_identity)
        return original_frame_identity(source_line, source_identity)

    monkeypatch.setattr(Host8155LineAdapter, "parse", classmethod(capture_adapter_source))
    monkeypatch.setattr(TouchEventExtractor, "frame_identity", classmethod(capture_frame_source))

    result = Analyzer({"host": {"id": "chery_icc2_8155"}}).run(
        [first, second]
    )

    assert adapter_sources == [str(first), str(second)]
    assert frame_sources == [str(first), str(second)]
    assert [event["timestampStr"] for event in result.touch_events] == [
        "2024-01-01 00:00:01.000",
        "2024-01-01 00:00:01.000",
        "2024-01-01 00:00:02.000",
        "2024-01-01 00:00:02.000",
    ]


def test_adjacent_duplicate_multitouch_print_is_decoded_once(tmp_path):
    lines = [
        line("2024-01-01 00:00:22.272", FRAME_X, "id=0, down, x=2511, y=1371"),
        line("2024-01-01 00:00:22.272", FRAME_X, "id=1, down, x=679, y=1368"),
    ]
    events = analyzer_events(lines, tmp_path)
    assert len(events) == 2
    assert [(e["fingerId"], e["eventType"]) for e in events] == [("ID1", "move"), ("ID2", "down")]


def test_three_contiguous_duplicates_are_collapsed_without_touch_num_logic(tmp_path):
    lines = [line("2024-01-01 00:00:22.272", FRAME_X, f"id={i}, down, x={i}, y={i}") for i in range(3)]
    assert len(analyzer_events(lines, tmp_path)) == 2


def test_same_frame_different_timestamp_is_preserved(tmp_path):
    assert len(analyzer_events([line("2024-01-01 00:00:01.000", FRAME_X), line("2024-01-01 00:00:02.000", FRAME_X)], tmp_path)) == 4


def test_exact_full_timestamp_duplicate_still_collapses(tmp_path):
    same = line("2024/01/01 00:00:01.394813", FRAME_X)
    assert len(analyzer_events([same, same, same], tmp_path)) == 2


def test_display_timestamp_and_identity_timestamp_are_decoupled():
    source = line("2024/01/01 00:00:01.394813", FRAME_X)
    normalized = source
    identity = TouchEventExtractor.frame_identity(normalized, source_identity="sample.log")
    events = TouchEventExtractor().extract([normalized])
    assert identity[1] == "2024-01-01 00:00:01.394813"
    assert events[0]["timestampStr"] == "2024-01-01 00:00:01.394"


def test_same_timestamp_different_frame_and_x_y_x_are_preserved(tmp_path):
    lines = [line("2024-01-01 00:00:01.000", FRAME_X), line("2024-01-01 00:00:01.000", FRAME_SINGLE), line("2024-01-01 00:00:01.000", FRAME_X)]
    assert len(analyzer_events(lines, tmp_path)) == 6


def test_same_timestamp_same_frame_different_device_is_preserved(tmp_path):
    lines = [line("2024-01-01 00:00:01.000", FRAME_X, device="ivi_touch"), line("2024-01-01 00:00:01.000", FRAME_X, device="cluster_touch")]
    assert len(analyzer_events(lines, tmp_path)) == 4


def test_genuine_repeated_down_survives_normalization(tmp_path):
    down = "0x1 0x1 0x2 0xc0 0 1 0 2"
    lines = [line("2024-01-01 00:00:01.000", down), line("2024-01-01 00:00:02.000", down)]
    events = analyzer_events(lines, tmp_path)
    assert [event["eventType"] for event in events] == ["down", "down"]


def test_frame_identity_preserves_old_tuple_contract_for_standard_frame():
    identity = TouchEventExtractor.frame_identity(
        line("2024-01-01 00:00:01.394813", FRAME_X),
        source_identity="qnxruninfo/a.log",
    )

    assert identity[:5] == (
        "qnxruninfo/a.log",
        "2024-01-01 00:00:01.394813",
        "ads_service.65576",
        "ivi_touch",
        "ads_touch_info_proc",
    )
    assert identity[5] == (("standard", tuple(int(token, 16) for token in FRAME_X.split())),)


def test_frame_identity_keeps_extended_and_single_line_multitouch_frames():
    source = (
        "2024-01-01 00:00:01.000 ads_service.1 slog2 [INFO]: "
        "ivi_touch[ads_touch_info_proc,1] standard frame:[0x01 0x01 0x01 0xC0 0 1 0 2], "
        "extended frame:[0x02 0x02 0x90 0 3 0 4]"
    )

    identity = TouchEventExtractor.frame_identity(source, source_identity="a.log")

    assert identity[5] == (
        ("standard", (1, 1, 1, 0xC0, 0, 1, 0, 2)),
        ("extended", (2, 2, 0x90, 0, 3, 0, 4)),
    )


def test_frame_identity_ignores_non_authoritative_textual_touch_fields():
    first = line("2024-01-01 00:00:01.000", FRAME_X, "id=0, down, x=1, y=1")
    second = line("2024-01-01 00:00:01.000", FRAME_X, "id=99, up, x=999, y=999")

    assert TouchEventExtractor.frame_identity(first, "a.log") == \
        TouchEventExtractor.frame_identity(second, "a.log")


def test_frame_identity_keeps_timestamp_device_and_source_distinctions():
    base = line("2024-01-01 00:00:01.000", FRAME_X, device="ivi_touch")
    assert TouchEventExtractor.frame_identity(base, "a.log") != \
        TouchEventExtractor.frame_identity(line("2024-01-01 00:00:02.000", FRAME_X), "a.log")
    assert TouchEventExtractor.frame_identity(base, "a.log") != \
        TouchEventExtractor.frame_identity(line("2024-01-01 00:00:01.000", FRAME_X, device="cluster_touch"), "a.log")
    assert TouchEventExtractor.frame_identity(base, "a.log") != \
        TouchEventExtractor.frame_identity(base, "b.log")


def test_frame_identity_returns_none_for_missing_timestamp_malformed_and_non_touch_lines():
    valid_frame = line("2024-01-01 00:00:01.000", FRAME_X)
    assert TouchEventExtractor.frame_identity(valid_frame.split(" ", 1)[1]) is None
    assert TouchEventExtractor.frame_identity(
        "2024-01-01 00:00:01.000 ivi_touch standard frame:[0xZZ]"
    ) is None
    assert TouchEventExtractor.frame_identity(
        "2024-01-01 00:00:01.000 [INFO]: ivi_touch[x,1] log_buf[0x60 0x00]"
    ) is None
    assert TouchEventExtractor.frame_identity("unrelated text") is None
