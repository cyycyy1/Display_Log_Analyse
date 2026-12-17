from core.analyzer import Analyzer


def test_all_finger_leave_preserves_timestamp(tmp_path):
    marker = "2026-07-20 11:29:25.799 [INFO]: ivi_touch[ads,638] ======ALL FINGER LEAVE!======"
    source = tmp_path / "slog2.log"
    source.write_text(marker, encoding="utf-8")
    result = Analyzer({}).run([source])
    assert result.errors == []
    assert [e["eventType"] for e in result.touch_events] == ["all_finger_leave"]
    assert result.stats["min_timestamp"] == "2026-07-20 11:29:25.799"
