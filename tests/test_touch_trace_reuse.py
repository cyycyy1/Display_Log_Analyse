"""验证生成轨迹时能够复用上次分析提取的文件，减少重复解压和扫描。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

from PyQt5.QtCore import QDateTime
from PyQt5.QtWidgets import QApplication, QMessageBox

from services.touch_trace_generator import TouchTraceGenerator
from ui.main_window import MainWindow

APP = QApplication.instance() or QApplication([])


def _result(stats):
    return SimpleNamespace(stats=stats)


def test_ready_file_is_found_for_full_range_when_present_and_readable(tmp_path):
    window = MainWindow()
    try:
        path = tmp_path / "touch_input_desay8155.txt"
        path.write_text("line\n", encoding="utf-8")
        window.last_result = _result({"touch_trace_files": {"desay8155": {"path": str(path), "matched": 3}}})
        assert window._ready_touch_trace_file("desay8155", use_time=False) == (path, 3)
    finally:
        window.close()
        APP.processEvents()


def test_ready_file_is_none_without_a_matching_analysis_result(tmp_path):
    window = MainWindow()
    try:
        assert window._ready_touch_trace_file("desay8155", use_time=False) is None
        window.last_result = _result({})
        assert window._ready_touch_trace_file("desay8155", use_time=False) is None
        window.last_result = _result({"touch_trace_files": {"desay8155": {"path": "x", "matched": 1}}})
        assert window._ready_touch_trace_file("desay8155", use_time=False) is None
    finally:
        window.close()
        APP.processEvents()


def test_ready_file_is_none_when_the_file_no_longer_exists_on_disk(tmp_path):
    window = MainWindow()
    try:
        missing = tmp_path / "gone.txt"
        window.last_result = _result({"touch_trace_files": {"desay8155": {"path": str(missing), "matched": 5}}})
        assert window._ready_touch_trace_file("desay8155", use_time=False) is None
    finally:
        window.close()
        APP.processEvents()


def test_ready_file_uses_the_time_filtered_result_only_when_use_time_is_true(tmp_path):
    window = MainWindow()
    try:
        full = tmp_path / "full.txt"; full.write_text("a\n", encoding="utf-8")
        windowed = tmp_path / "windowed.txt"; windowed.write_text("b\n", encoding="utf-8")
        window.last_result = _result({"touch_trace_files": {"desay8155": {"path": str(full), "matched": 10}}})
        window._time_filtered_analysis_result = _result(
            {"touch_trace_files": {"desay8155": {"path": str(windowed), "matched": 2}}}
        )
        assert window._ready_touch_trace_file("desay8155", use_time=False) == (full, 10)
        assert window._ready_touch_trace_file("desay8155", use_time=True) == (windowed, 2)
        # 筛选条件尚未应用时没有对应的筛选结果，不能退回全量文件。
        window._time_filtered_analysis_result = None
        assert window._ready_touch_trace_file("desay8155", use_time=True) is None
    finally:
        window.close()
        APP.processEvents()


def _analysis_result(**overrides):
    fields = dict(
        product_frames={}, product_records=[], product_changes=[],
        errors=[],
        stats={},
    )
    fields.update(overrides)
    return SimpleNamespace(**fields)


def test_a_fresh_full_analysis_invalidates_a_stale_time_filtered_result(tmp_path):
    # 完成全量分析后，必须同时清除旧的时间筛选分析结果。
    window = MainWindow()
    try:
        stale = tmp_path / "stale.txt"
        stale.write_text("a\n", encoding="utf-8")
        window._time_filtered_analysis_result = _analysis_result(
            stats={"touch_trace_files": {"desay8155": {"path": str(stale), "matched": 9}}}
        )

        MainWindow._on_result_impl(window, _analysis_result())

        assert window._time_filtered_analysis_result is None
    finally:
        window.close()
        APP.processEvents()


def test_generate_touch_trace_refuses_a_stale_time_filtered_reuse(tmp_path, monkeypatch):
    # 即使旧筛选结果仍在，也必须拒绝复用过期文件。
    window = MainWindow()
    try:
        info_calls = []
        monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: info_calls.append(a) or None))
        monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: None))

        window.config = {"touch_trace": {"web_parser_type_default": "desay8155"}}
        window.current_profile = None
        window.last_scan = SimpleNamespace(files=[tmp_path / "some.log"])
        # 先设置开关和时间，避免相应信号使后续设置的结果失效。
        window.time_filter_enabled.setChecked(True)
        window.time_start.setDateTime(QDateTime(2026, 9, 4, 9, 0, 0))
        window.time_end.setDateTime(QDateTime(2026, 9, 4, 10, 0, 0))
        stale_trace = tmp_path / "touch_input_desay8155.txt"
        stale_trace.write_text("stale report line\n", encoding="utf-8")
        window._time_filtered_analysis_result = _analysis_result(
            stats={"touch_trace_files": {"desay8155": {"path": str(stale_trace), "matched": 5}}}
        )
        # 当前数据集尚未应用该时间窗口，不能复用旧轨迹。
        assert window.current_raw_dataset.time_start is None

        window.generate_touch_trace()

        assert window.touch_task is None, "must not launch a task with stale reused data"
        assert len(info_calls) == 1, "must show the 尚未应用 information dialog"
    finally:
        window.close()
        APP.processEvents()


def test_generate_sources_launches_from_a_prebuilt_file_without_extracting(tmp_path, monkeypatch):
    prebuilt = tmp_path / "touch_input_desay8155.txt"
    prebuilt.write_text(
        "2026-09-04 09:30:00.000 ivi_touch touch_num:1 standard frame:[0x1]\n",
        encoding="utf-8",
    )

    generator = TouchTraceGenerator(output_dir=tmp_path / "out")

    def unexpected_extract(*args, **kwargs):
        raise AssertionError("a prebuilt_input must skip extract_touch_lines entirely")

    monkeypatch.setattr(generator, "extract_touch_lines", unexpected_extract)
    monkeypatch.setattr(generator, "_find_web_exe", lambda configured: None)
    opened = []
    monkeypatch.setattr(generator, "_open_url", lambda url: opened.append(url) or True)

    result = generator.generate_sources(
        [], "desay8155", prebuilt_input=(prebuilt, 1)
    )

    assert result["matched"] == 1
    assert opened == [result["url"]]
    served = generator.output_dir / prebuilt.name
    assert served.read_text(encoding="utf-8") == prebuilt.read_text(encoding="utf-8")
