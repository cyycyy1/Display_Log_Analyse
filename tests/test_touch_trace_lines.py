from datetime import datetime

from core.host_adapter import CheryHostAdapter
from services.touch_trace_lines import line_datetime, trace_line


def test_8155_report_is_trimmed_and_only_point_lists_are_kept():
    adapter = CheryHostAdapter()
    prefix = b"mtouch.123 ads_ivi[INFO]: [display_process_tp_point,420] "
    line = prefix + b"[1:{781,835,0xc0}]"
    assert trace_line(b"  " + line + b"  \r\n", "desay8155", adapter) == line + b"\n"
    assert trace_line(prefix + b"ext:[0x02 0x03]", "desay8155", adapter) is None
    assert trace_line(b"unrelated", "desay8155", adapter) is None


def test_line_datetime_accepts_both_separators_and_rejects_untimestamped():
    assert line_datetime(b"2026-09-04 09:30:38.113 x") == datetime(2026, 9, 4, 9, 30, 38, 113000)
    assert line_datetime(b"2026/09/04 09:30:38.113 x") == datetime(2026, 9, 4, 9, 30, 38, 113000)
    assert line_datetime(b"2026-09-04 09:30:38 x") == datetime(2026, 9, 4, 9, 30, 38)
    assert line_datetime(b"continuation line with no timestamp") is None
    assert line_datetime(b"") is None
