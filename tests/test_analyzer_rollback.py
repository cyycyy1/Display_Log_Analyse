from pathlib import Path
from core.analyzer import Analyzer


def test_analyzer_does_not_count_non_timestamp_lines_as_rollbacks(tmp_path):
    p = tmp_path / "1.log"
    p.write_text(
        "2026-08-19 12:00:00.000 [INFO]: first\n"
        "continuation without timestamp\n"
        "2026-08-19 12:00:01.000 [INFO]: second\n",
        encoding="utf-8",
    )
    cfg = {"log_filters": {}, "device_mapping": {}, "buttons": []}
    result = Analyzer(cfg, []).run([p])
    assert result.stats["rollback_count"] == 0
    assert result.stats["timestamped_line_count"] == 2
    assert result.stats["untimestamped_line_count"] == 1
