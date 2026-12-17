"""验证奇瑞 8155 的分析、时间筛选和网页报点文件复用流程。"""
import os
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
from urllib.request import urlopen
from urllib.parse import urlparse, parse_qs

from PyQt5.QtCore import QEventLoop, QTimer
from PyQt5.QtWidgets import QApplication, QMessageBox

from services.touch_trace_generator import TouchTraceGenerator
from ui.main_window import MainWindow

APP = QApplication.instance() or QApplication([])


def _frame(cmd, data, ts):
    prefix = f"{ts} mtouch.123 slog 200 ads_ivi[INFO]: "
    if cmd == 0x01:
        return prefix + "[display_process_tp_point,420] [1:{1272,1377,0xc0}]"
    values = [cmd, *data, *([0] * (14 - len(data)))]
    payload = " ".join(f"0x{b:02x}" for b in [*values, (sum(values) + 1) & 0xff])
    return prefix + f"[ads_process_messages,1125] [{payload}]"


def _wait_for_task(task, timeout_ms=15000):
    if task.isFinished():
        return
    loop = QEventLoop()
    task.finished.connect(loop.quit)
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec_()


def test_manual_selection_ignores_leftover_configs(tmp_path, monkeypatch):
    config = tmp_path / "config"
    config.mkdir()
    name = "chery_icc2_8155.json"
    (config / name).write_bytes((Path(__file__).parents[1] / "config" / name).read_bytes())
    (config / "other.json").write_text('{"host":{"id":"other","display_name":"Other"}}')
    monkeypatch.setattr(MainWindow, "BASE_DIR", tmp_path)
    window = MainWindow()
    try:
        assert window.config_combo.isEnabled()
        assert window.config_combo.count() == 1
        assert window.config_combo.currentText() == "Chery 8155"
        assert window.config_combo.currentData() == "chery_icc2_8155"
        assert "detection" not in window.config
        assert "base_profile" not in window.config
        window.device_combo.setCurrentIndex(2)
        window.set_source(str(tmp_path))
        window._path_edited(str(tmp_path / "next.log"))
        assert window.device_combo.currentIndex() == 2
        assert window.current_profile.host_id == "chery_icc2_8155"
    finally:
        window.close()
        APP.processEvents()


def test_generate_touch_trace_reuses_analysis_output_and_skips_extraction(tmp_path, monkeypatch):
    log_root = tmp_path / "ALLLog_x" / "qnxlogs"
    log_root.mkdir(parents=True)
    lines = [
        _frame(0x10, [1, 9], "2026-08-27 10:03:20.000"),
        _frame(0x14, [1, 4, 1, 0], "2026-08-27 10:03:20.100"),
        _frame(0x60, [0] * 11 + [0, 0, 0], "2026-08-27 10:03:20.500"),
        _frame(0x01, [1, 1, 0xC0, 4, 0xF8, 5, 0x61], "2026-08-27 10:03:21.000"),
    ]
    (log_root / "slog2info1.log").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def unexpected_extract(self, files, host_type, output_path=None, time_start=None, time_end=None):
        raise AssertionError(
            "generate_touch_trace() should reuse Analyzer.run()'s trace file, "
            "not re-decompress and re-scan the raw logs"
        )

    monkeypatch.setattr(TouchTraceGenerator, "extract_touch_lines", unexpected_extract)
    monkeypatch.setattr(TouchTraceGenerator, "_find_web_exe", lambda self, configured: None)
    # 模拟打开网址，防止测试真的在默认浏览器中打开标签页。
    monkeypatch.setattr(TouchTraceGenerator, "_open_url", lambda self, url: True)
    # 离屏测试中禁止弹出模态窗口，通过线程信号的内容判断轨迹是否生成成功。
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda *a, **k: print(a)))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    window = MainWindow()
    assert window.config_combo.count() == 1
    assert window.config_combo.currentText() == "Chery 8155"
    try:
        window.set_source(str(log_root))
        window.start_task()
        task = window.task
        _wait_for_task(task)
        assert window.current_profile is not None
        assert window.current_profile.host_id == "chery_icc2_8155"
        assert window.last_result is not None
        assert window.last_result.stats.get("touch_trace_files", {}).get("desay8155", {}).get("matched") == 1

        window.generate_touch_trace()
        assert window.touch_task is not None
        succeeded = []
        failed = []
        window.touch_task.succeeded.connect(succeeded.append)
        window.touch_task.failed.connect(failed.append)
        _wait_for_task(window.touch_task)

        assert failed == [], failed
        assert len(succeeded) == 1
        result = succeeded[0]
        assert result["matched"] == 1
        assert result["host_type"] == "desay8155"

        with urlopen(result["url"], timeout=5) as response:
            response.read()
        query = parse_qs(urlparse(result["url"]).query)
        base = result["url"].split("?")[0]
        with urlopen(base.rstrip("/") + query["log"][0], timeout=5) as response:
            served = response.read().decode("utf-8")
        assert "display_process_tp_point" in served
    finally:
        window.close()
        APP.processEvents()


def test_product_changes_and_trace_follow_applied_range(tmp_path, monkeypatch):
    from PyQt5.QtCore import QDateTime
    from services.raw_log_dataset import CurrentRawLogDataset

    def frame(second, command, data):
        return _frame(command, data, f"2026-08-27 10:03:{second:02d}.000")

    lines = [
        frame(20, 0x10, [1, 9]),
        frame(21, 0x14, [1, 4, 1, 0]),
        frame(22, 0x15, [13, 50, 6, 0, 1, 2, 0, 57, 77, 72, 4, 3]),
        frame(23, 0x01, [1, 1, 0xC0, 4, 0xF8, 5, 0x61]),
        frame(27, 0x15, [13, 50, 6, 1, 1, 2, 0, 57, 77, 72, 4, 3]),
        frame(30, 0x01, [1, 1, 0xC0, 4, 0xF8, 5, 0x61]),
        frame(34, 0x14, [1, 5, 1, 0]),
    ]
    root = tmp_path / "ALLLog_x" / "qnxlogs"
    root.mkdir(parents=True)
    (root / "slog2info1.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setattr("core.analyzer.app_path", lambda *parts: tmp_path.joinpath(*parts))
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda *a, **k: print(a)))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    window = MainWindow()
    assert window.config_combo.count() == 1
    assert window.config_combo.currentText() == "Chery 8155"
    window.current_raw_dataset = CurrentRawLogDataset(tmp_path)
    try:
        window.set_source(str(root))
        window.start.click()
        _wait_for_task(window.task)
        APP.processEvents()
        changes = window.product_info.change_table
        assert window.product_info.table.item(0, 1).text() == "德赛"
        assert changes.rowCount() == 2
        assert changes.item(0, 2).text() == "软件信息变化"
        assert changes.item(1, 2).text() == "疑似换屏"
        full, count = window._ready_touch_trace_file("desay8155", False)
        original = full.read_bytes()
        assert count == 2

        window.time_filter_enabled.setChecked(True)
        window.time_start.setDateTime(QDateTime(2026, 8, 27, 10, 3, 21))
        window.time_end.setDateTime(QDateTime(2026, 8, 27, 10, 3, 27))
        window.time_apply.click()
        _wait_for_task(window.time_filter_task)
        APP.processEvents()
        assert changes.rowCount() == 1
        narrowed, count = window._ready_touch_trace_file("desay8155", True)
        assert count == 1
        assert narrowed != full
        assert full.read_bytes() == original
        window.time_clear.click()
        assert changes.rowCount() == 2
        assert window._ready_touch_trace_file("desay8155", False) == (full, 2)
        window.set_source(str(root))
        assert changes.rowCount() == 0
        assert window.last_result is None
        assert not window.touch_trace.isEnabled()
    finally:
        window.close()
        APP.processEvents()


@pytest.mark.parametrize("code,expected", [(None, "-"), (5, "伯泰克"), (0xF9, "未知(0xF9)")])
def test_single_analysis_without_vendor_dialog(tmp_path, monkeypatch, code, expected):
    from core.analyzer import Analyzer
    from PyQt5.QtCore import QDateTime
    from services.raw_log_dataset import CurrentRawLogDataset

    def frame(second, cmd, values):
        return _frame(cmd, values, f"2026-08-27 10:03:{second:02d}.000")

    lines = [
        frame(20, 0x10, [1, 9]),
        frame(21, 0x01, []),
        frame(22, 0x15, [13, 50, 6, 0, 1, 2, 0, 57, 77, 72, 4, 3]),
        frame(23, 0x01, []),
        frame(24, 0x15, [13, 50, 6, 1, 1, 2, 0, 57, 77, 72, 4, 3]),
    ]
    if code is not None:
        lines.append(frame(25, 0x14, [code, 4, 1, 0]))
    path = tmp_path / "1_drive.log"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    calls, dialogs = [], []
    original = Analyzer.run

    def run_once(analyzer, files):
        calls.append(bool(analyzer.cfg.get("_time_filtered")))
        return original(analyzer, files)

    monkeypatch.setattr(Analyzer, "run", run_once)
    monkeypatch.setattr("core.analyzer.app_path", lambda *parts: tmp_path.joinpath(*parts))
    monkeypatch.setattr(QMessageBox, "exec_", lambda box: dialogs.append(box.windowTitle()))
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda *args: dialogs.append(args[1])))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *args: dialogs.append(args[1])))
    window = MainWindow()
    window.current_raw_dataset = CurrentRawLogDataset(tmp_path)
    try:
        window.set_source(str(path))
        window.start.click()
        _wait_for_task(window.task)
        APP.processEvents()
        table = window.product_info.table
        assert not dialogs and calls == [False]
        assert table.item(0, 1).text() == expected
        assert table.item(5, 1).text() == "06.01.00"
        assert window.product_info.change_table.rowCount() == 1
        assert len(window.last_result.touch_events) == 2
        assert window._ready_touch_trace_file("desay8155", False)[1] == 2

        window.time_filter_enabled.setChecked(True)
        window.time_start.setDateTime(QDateTime(2026, 8, 27, 10, 3, 22))
        window.time_end.setDateTime(QDateTime(2026, 8, 27, 10, 3, 24))
        window.time_apply.click()
        _wait_for_task(window.time_filter_task)
        APP.processEvents()
        assert table.item(0, 1).text() == "-"
        assert len(window._time_filtered_analysis_result.touch_events) == 1
        assert window._ready_touch_trace_file("desay8155", True)[1] == 1
        window.time_clear.click()
        assert table.item(0, 1).text() == expected
        assert not dialogs and calls == [False, True]
    finally:
        window.close()
        APP.processEvents()


def test_host_info_follows_active_range_and_survives_device_switch(tmp_path, monkeypatch):
    from PyQt5.QtCore import QDateTime
    from services.raw_log_dataset import CurrentRawLogDataset

    def part(second, value):
        return (f"2026-08-27 10:03:{second}.000 MDSS_DrvConfig_GetEolcfg_Date:891 "
                f"HIGH Offset: 128*128, GetEolcfg_Date: {value}.")

    log = tmp_path / "slog2info2.log"
    log.write_text("\n".join([
        part(20, "703007266AA"),
        _frame(0x14, [1, 4, 1, 0], "2026-08-27 10:03:21.000"),
        part(22, "703007266AB"),
        _frame(0x14, [1, 5, 1, 0], "2026-08-27 10:03:23.000"),
        "2026-08-27 10:03:24.000 MDSS_DrvConfig_GetConfigFilePath:5023 "
        "pParserCtx->pConfigFilePath = '/bin/qcdisplaycfg.xml'",
        part(25, "703007266AC"),
    ]), encoding="utf8")
    monkeypatch.setattr("core.analyzer.app_path", lambda *parts: tmp_path.joinpath(*parts))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *args: None))
    window = MainWindow()
    window.current_raw_dataset = CurrentRawLogDataset(tmp_path)
    try:
        window.set_source(str(log))
        window.start.click()
        _wait_for_task(window.task)
        APP.processEvents()
        host = window.product_info.host_values
        changes = window.product_info.change_table
        assert host["part_number"].text() == "703007266AC"
        assert host["display_config"].text() == "qcdisplaycfg.xml"
        assert [changes.item(i, 2).text() for i in range(3)] == [
            "主机信息变化", "疑似换屏", "主机信息变化",
        ]
        window.time_filter_enabled.setChecked(True)
        window.device_combo.setCurrentIndex(2)
        assert changes.rowCount() == 2
        assert changes.item(0, 1).text() == "主机"
        assert "703007266AA → 703007266AB" in changes.item(0, 3).text()
        window.time_start.setDateTime(QDateTime(2026, 8, 27, 10, 3, 21))
        window.time_end.setDateTime(QDateTime(2026, 8, 27, 10, 3, 23))
        window.time_apply.click()
        _wait_for_task(window.time_filter_task)
        APP.processEvents()
        assert host["part_number"].text() == "703007266AB"
        assert host["display_config"].text() == "-"
        assert changes.rowCount() == 0
        window.time_end.setDateTime(QDateTime(2026, 8, 27, 10, 3, 26))
        window.device_combo.setCurrentIndex(0)
        assert host["part_number"].text() == "703007266AB"
        window.time_clear.click()
        assert host["part_number"].text() == "703007266AC"
        assert changes.rowCount() == 3
        window.set_source(str(log))
        assert all(value.text() == "-" for value in host.values())
        assert changes.rowCount() == 0
    finally:
        window.close()
        APP.processEvents()
