"""验证所选时间段与实际日志不相交时给出空结果提示。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

from PyQt5.QtCore import QDateTime
from PyQt5.QtWidgets import QApplication, QMessageBox

from ui.main_window import MainWindow, _time_filtered_window_has_real_overlap

APP = QApplication.instance() or QApplication([])


def _filtered_result(**overrides):
    fields = dict(
        product_records=[], product_changes=[],
        errors=[], stats={},
    )
    fields.update(overrides)
    return SimpleNamespace(**fields)


def test_empty_time_window_warns_instead_of_silently_showing_nothing(monkeypatch):
    window = MainWindow()
    try:
        warnings = []
        monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: warnings.append(a) or None))

        window._on_time_filter_ready({"files": [], "result": _filtered_result()})

        assert len(warnings) == 1
        assert "没有匹配到任何原始日志" in warnings[0][2]
        assert "时间筛选完成，但该时间范围内没有匹配的原始日志" in window.status.text()
    finally:
        window.close()
        APP.processEvents()


def test_a_matching_time_window_does_not_warn(tmp_path, monkeypatch):
    window = MainWindow()
    try:
        warnings = []
        monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: warnings.append(a) or None))
        matched_file = tmp_path / "narrowed.log"
        matched_file.write_text("2026-09-04 09:31:00.000 inside window\n", encoding="utf-8")
        window.time_start.setDateTime(QDateTime(2026, 9, 4, 9, 0, 0))
        window.time_end.setDateTime(QDateTime(2026, 9, 4, 10, 0, 0))

        window._on_time_filter_ready({
            "files": [matched_file],
            "result": _filtered_result(stats={
                "min_timestamp": "2026-09-04 09:31:00.000",
                "max_timestamp": "2026-09-04 09:31:00.000",
            }),
        })

        assert warnings == []
        assert "1 个文件" in window.status.text()
    finally:
        window.close()
        APP.processEvents()


def test_a_window_entirely_before_the_data_still_warns_despite_one_spurious_file(tmp_path, monkeypatch):
    # 区间早于所有日志时可能仍取到第一行，需核实重新分析后的实际时间范围。
    window = MainWindow()
    try:
        warnings = []
        monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: warnings.append(a) or None))
        spurious_file = tmp_path / "narrowed.log"
        spurious_file.write_text("2026-09-04 10:00:00.000 first real line\n", encoding="utf-8")
        window.time_start.setDateTime(QDateTime(2026, 8, 24, 0, 0, 0))
        window.time_end.setDateTime(QDateTime(2026, 8, 24, 23, 59, 59))

        window._on_time_filter_ready({
            "files": [spurious_file],
            "result": _filtered_result(stats={
                "min_timestamp": "2026-09-04 10:00:00.000",
                "max_timestamp": "2026-09-04 10:00:00.000",
            }),
        })

        assert len(warnings) == 1
        assert "没有匹配到任何原始日志" in warnings[0][2]
        assert "时间筛选完成，但该时间范围内没有匹配的原始日志" in window.status.text()
    finally:
        window.close()
        APP.processEvents()


def test_overlap_helper_treats_a_missing_timestamp_bound_as_no_overlap():
    from datetime import datetime
    start, end = datetime(2026, 8, 24), datetime(2026, 8, 25)
    assert _time_filtered_window_has_real_overlap(_filtered_result(stats={}), start, end) is False
    assert _time_filtered_window_has_real_overlap(
        _filtered_result(stats={"min_timestamp": "2026-08-24 12:00:00.000"}), start, end,
    ) is False, "max_timestamp missing too -- must not assume a match from a partial pair"


def test_overlap_helper_recognizes_a_window_entirely_after_the_data():
    from datetime import datetime
    start, end = datetime(2026, 9, 10), datetime(2026, 9, 11)
    result = _filtered_result(stats={
        "min_timestamp": "2026-08-01 00:00:00.000",
        "max_timestamp": "2026-08-02 00:00:00.000",
    })
    assert _time_filtered_window_has_real_overlap(result, start, end) is False
