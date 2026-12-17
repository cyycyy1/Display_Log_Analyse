from pathlib import Path

from config.profile_registry import ProfileRegistry
from core.analyzer import Analyzer
from core.task import AnalyzeTask
from services.product_service import ProductService
from services.host8155_adapter import Host8155LineAdapter
from services.line_adapter_registry import LineAdapterRegistry


ROOT = Path(__file__).parents[1]


def _cluster(frame, pid="123"):
    return (
        f"2026-08-19 17:45:43.960 2026-08-19 17-45-43 "
        f"ads_cluster.{pid} slog 1 DESAY_SV_[ads_process_messages,1488]-[{frame}]"
    )


def _ivi(frame, pid="456"):
    return (
        f"2026-08-19 17:45:43.960 2026-08-19 17-45-43 "
        f"mtouch.{pid} slog 200 ads_ivi[INFO]: [ads_process_messages,1125] [{frame}]"
    )


def _frame(command, *data):
    values = [command, *data, *([0] * (14 - len(data)))]
    return " ".join(f"0x{n:02x}" for n in [*values, (sum(values) + 1) & 0xff])


def test_profile_dispatch_selects_only_8155_adapter():
    registry = ProfileRegistry.discover(ROOT / "config")
    assert LineAdapterRegistry.for_config(registry.get("chery_icc2_8155")).__name__ == "Host8155LineAdapter"
    assert LineAdapterRegistry.for_config({"host": {"id": "unknown"}}) is None


def test_cluster_normalizes_command_and_authoritative_first_timestamp():
    record = Host8155LineAdapter.parse(_cluster(_frame(0x14), pid="9999999"), source="x.log")
    assert record is not None
    assert record.timestamp == "2026-08-19 17:45:43.960"
    assert record.device == record.canonical_device == "cluster_touch"
    assert record.module == "ads_cluster"
    assert record.function == "ads_process_messages"
    assert record.command == 0x14
    assert record.log_buf_line().startswith(
        "2026-08-19 17:45:43.960 [INFO]: cluster_touch[ads_process_messages,C:14] log_buf[0x14"
    )


def test_cluster_accepts_multiple_ids_and_ivi_protocol_ids():
    for command in (0x13, 0x14, 0x15, 0x60):
        assert Host8155LineAdapter.parse(_cluster(_frame(command))) is not None
        record = Host8155LineAdapter.parse(_ivi(_frame(command)))
        assert record is not None
        assert record.canonical_device == "ivi_touch"
        assert record.command == command


def test_non_frame_and_incomplete_envelopes_are_ignored():
    assert Host8155LineAdapter.parse("2026-08-19 17:45:43.960 DESAY_SV_[upgrade]-password") is None
    assert Host8155LineAdapter.parse(_cluster("0x14 0 0")) is None
    assert Host8155LineAdapter.parse(_cluster(_frame(0x14).replace("0x14", "0xZZ", 1))) is None
    assert Host8155LineAdapter.parse(_cluster(_frame(0x14) + " [0x15 ...]")) is None


def test_ivi_requires_process_and_module_envelope():
    line = _ivi(_frame(0x60))
    assert Host8155LineAdapter.parse(line.replace("ads_ivi[INFO]: ", "")) is None
    assert Host8155LineAdapter.parse(line.replace("[ads_process_messages,1125] ", "")) is None
    assert Host8155LineAdapter.parse(line.replace("mtouch.456", "display_process_tp_point")) is None


def test_analyzer_uses_selected_8155_adapter_without_touch_decoding(tmp_path):
    path = tmp_path / "capture.log"
    path.write_text(_cluster(_frame(0x60)) + "\n", encoding="utf-8")
    profile = ProfileRegistry.discover(ROOT / "config").get("chery_icc2_8155")
    cfg = profile.to_legacy_dict()
    result = Analyzer(cfg).run([path])
    assert result.errors == []
    assert result.product_records == []
    assert result.touch_events == []


def _raw_touch(points, pid="1835074", first="2026-08-19 17:45:52.533", second="2026-08-19 17-45-52"):
    values = " ".join(f"{slot}:{{{x},{y},0x{status:x}}}" for slot, x, y, status in points)
    return (
        f"{first}       {second}           mtouch.{pid}                slog 200 "
        f"ads_ivi[INFO]: [display_process_tp_point,420] [{values} ]"
    )


def test_8155_touch_normalizes_single_point_and_maps_statuses():
    for status, action in ((0xC0, "down"), (0x94, "move"), (0x20, "up")):
        record = Host8155LineAdapter.parse_touch(_raw_touch([(1, 1912, 910, status)]), source="logical.log")
        assert record is not None
        assert record.timestamp == "2026-08-19 17:45:52.533"
        assert record.canonical_device == "ivi_touch"
        assert record.source == "logical.log"
        event = __import__("services.touch_event_extractor", fromlist=["TouchEventExtractor"]).TouchEventExtractor().extract([record.touch_line()])[0]
        assert (event["fingerId"], event["x"], event["y"], event["eventType"]) == ("ID1", 1912, 910, action)


def test_8155_touch_rejects_protocol_lines_and_malformed_points():
    raw = _raw_touch([(1, 1, 2, 0xC0)])
    assert Host8155LineAdapter.parse_touch(raw.replace("display_process_tp_point", "ads_process_messages")) is None
    assert Host8155LineAdapter.parse_touch(raw.replace("ads_ivi[INFO]", "other[INFO]")) is None
    assert Host8155LineAdapter.parse_touch(raw.replace("{1,2,0xc0}", "{1,2,0xZZ}")) is None
    assert Host8155LineAdapter.parse_touch(raw.replace("[1:{1,2,0xc0} ]", "[1:{1,2,0xc0} trailing ]")) is None


def test_8155_touch_normalizes_two_points_and_preserves_order_and_boundaries():
    raw = _raw_touch([(1, 0, 0, 0xC0), (2, 2535, 1439, 0x94)])
    record = Host8155LineAdapter.parse_touch(raw)
    assert record is not None
    from services.touch_event_extractor import TouchEventExtractor

    events = TouchEventExtractor().extract([record.touch_line()])
    assert [(e["fingerId"], e["x"], e["y"], e["eventType"]) for e in events] == [
        ("ID1", 0, 0, "down"), ("ID2", 2535, 1439, "move")
    ]


def test_8155_touch_unknown_status_fails_without_partial_events():
    assert Host8155LineAdapter.parse_touch(_raw_touch([(1, 1, 2, 0x61)])) is None


def test_production_analyzetask_routes_8155_touch_by_adapter_device(tmp_path):
    path = tmp_path / "capture.log"
    supplier = _ivi(_frame(0x14, 1, 4, 1))
    touch = _raw_touch([(1, 1912, 910, 0xC0)])
    path.write_text(supplier + "\n" + touch + "\n", encoding="utf-8")

    profile = ProfileRegistry.discover(ROOT / "config").get("chery_icc2_8155")
    holder = []
    task = AnalyzeTask(path, profile)
    task.result.connect(holder.append)
    task.run()

    result = holder[0]
    assert result.errors == []
    assert ProductService.build_multi(result.product_records)[0]["info"]["vendor"] == "德赛"
    assert len(result.touch_events) == 1
    assert result.touch_events[0]["device"] == "ivi_touch"
    assert result.touch_events[0]["eventType"] == "down"


def _run_8155_production(path):
    profile = ProfileRegistry.discover(ROOT / "config").get("chery_icc2_8155")
    holder = []
    task = AnalyzeTask(path, profile)
    task.result.connect(holder.append)
    task.run()
    return holder[0]


def _8155_supplier_line(code="0x1"):
    return _ivi(_frame(0x14, int(code, 16), 4, 1))


def test_8155_production_preserves_down_move_up_and_multitouch_payload(tmp_path):
    path = tmp_path / "touch.log"
    lines = [
        _8155_supplier_line(),
        _raw_touch([(1, 10, 20, 0xC0)]),
        _raw_touch([(1, 11, 21, 0x94), (2, 30, 40, 0x94)]),
        _raw_touch([(1, 12, 22, 0x20), (2, 30, 40, 0x20)]),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = _run_8155_production(path)

    assert result.errors == []
    assert [(event["device"], event["fingerId"], event["eventType"], event["x"], event["y"])
            for event in result.touch_events] == [
        ("ivi_touch", "ID1", "down", 10, 20),
        ("ivi_touch", "ID1", "move", 11, 21),
        ("ivi_touch", "ID2", "move", 30, 40),
        ("ivi_touch", "ID1", "up", 12, 22),
        ("ivi_touch", "ID2", "up", 30, 40),
    ]
    assert all(event["source"].startswith("2026-08-19 17:45:") for event in result.touch_events)
    assert [event["timestampStr"] for event in result.touch_events] == [
        "2026-08-19 17:45:52.533",
        "2026-08-19 17:45:52.533",
        "2026-08-19 17:45:52.533",
        "2026-08-19 17:45:52.533",
        "2026-08-19 17:45:52.533",
    ]


def test_8155_standalone_and_production_analyzer_use_same_touch_device(tmp_path):
    path = tmp_path / "touch.log"
    path.write_text(
        _8155_supplier_line() + "\n" + _raw_touch([(1, 1912, 910, 0xC0)]) + "\n",
        encoding="utf-8",
    )
    profile = ProfileRegistry.discover(ROOT / "config").get("chery_icc2_8155")
    cfg = profile.to_legacy_dict()
    standalone = Analyzer(cfg).run([path])
    production = _run_8155_production(path)

    fields = ("timestampStr", "device", "fingerId", "x", "y", "eventType")
    assert [[event[field] for field in fields] for event in standalone.touch_events] == \
        [[event[field] for field in fields] for event in production.touch_events]


def test_8155_third_party_keeps_product_and_touch(tmp_path):
    path = tmp_path / "third-party.log"
    path.write_text(
        _8155_supplier_line("0x5") + "\n" + _raw_touch([(1, 1, 2, 0xC0)]) + "\n",
        encoding="utf-8",
    )

    result = _run_8155_production(path)

    assert result.errors == []
    assert ProductService.build_multi(result.product_records)[0]["info"]["vendor"] == "伯泰克"
    assert [event["eventType"] for event in result.touch_events] == ["down"]
