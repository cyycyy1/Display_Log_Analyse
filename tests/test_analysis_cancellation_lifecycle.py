import os
import tarfile
from threading import Event
from types import SimpleNamespace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtCore import QEventLoop, QTimer
from PyQt5.QtWidgets import QApplication, QLabel, QPushButton

import core.task as task_module
from core.task import AnalyzeTask
from ui.main_window import MainWindow

APP = QApplication.instance() or QApplication([])


class FakeTask:
    def __init__(self, running=True, outcome=None):
        self.running = running
        self.outcome = outcome
        self.stop_requested = False

    def isRunning(self):
        return self.running

    def stop(self):
        self.stop_requested = True


def make_window_state(task):
    return SimpleNamespace(
        task=task,
        start=QPushButton(),
        stop=QPushButton(),
        status=QLabel("状态：分析中"),
    )


def test_stop_active_task_sets_stopping_and_repeated_stop_is_safe():
    task = FakeTask(running=True)
    window = make_window_state(task)

    MainWindow.stop_task(window)
    MainWindow.stop_task(window)

    assert task.stop_requested
    assert window.status.text() == "状态：正在停止..."


def test_cancelled_native_finished_restores_controls_and_clears_task():
    task = FakeTask(running=False, outcome="cancelled")
    window = make_window_state(task)
    window.start.setEnabled(False)
    window.stop.setEnabled(True)

    MainWindow.on_task_thread_finished(window, task)

    assert window.start.isEnabled()
    assert not window.stop.isEnabled()
    assert window.status.text() == "状态：已停止"
    assert window.task is None


def test_success_and_error_semantics_survive_native_finished():
    success = FakeTask(running=False, outcome="success")
    window = make_window_state(success)
    window.status.setText("状态：分析完成")
    MainWindow.on_task_thread_finished(window, success)
    assert window.status.text() == "状态：分析完成"

    error = FakeTask(running=False, outcome="error")
    window = make_window_state(error)
    window.status.setText("状态：错误")
    MainWindow.on_task_thread_finished(window, error)
    assert window.status.text() == "状态：错误"


def test_stop_after_finished_is_ignored():
    task = FakeTask(running=False, outcome="success")
    window = make_window_state(task)
    window.status.setText("状态：分析完成")

    MainWindow.stop_task(window)

    assert not task.stop_requested
    assert window.status.text() == "状态：分析完成"


def test_stale_task_finished_cannot_clear_newer_task():
    old = FakeTask(running=False, outcome="cancelled")
    new = FakeTask(running=True)
    window = make_window_state(new)
    window.start.setEnabled(False)
    window.stop.setEnabled(True)

    MainWindow.on_task_thread_finished(window, old)

    assert window.task is new
    assert not window.start.isEnabled()
    assert window.stop.isEnabled()


def test_analyzer_stop_suppresses_result_and_success(monkeypatch, tmp_path):
    log = tmp_path / "input.log"
    log.write_text("line", encoding="utf-8")
    task = AnalyzeTask(str(log), {})
    emitted = {"result": 0, "ok": 0, "error": 0}
    task.result.connect(lambda _result: emitted.__setitem__("result", emitted["result"] + 1))
    task.finished_ok.connect(lambda: emitted.__setitem__("ok", emitted["ok"] + 1))
    task.error.connect(lambda _error: emitted.__setitem__("error", emitted["error"] + 1))

    class FakeExtractor:
        def __init__(self, _status):
            self.cleaned = False

        def prepare(self, source, _cfg, _policy):
            return [source]

        def cleanup(self):
            self.cleaned = True

    class FakeScanner:
        def __init__(self, policy=None):
            pass

        def scan(self, sources, **_kwargs):
            return SimpleNamespace(files=sources)

    class FakeAnalyzer:
        def __init__(self, *_args, **_kwargs):
            pass

        def run(self, _files):
            task.stop()
            return SimpleNamespace(stats={})

    monkeypatch.setattr(task_module, "Extractor", FakeExtractor)
    monkeypatch.setattr(task_module, "LogScanner", FakeScanner)
    monkeypatch.setattr(task_module, "Analyzer", FakeAnalyzer)

    task.run()

    assert task.outcome == "cancelled"
    assert emitted == {"result": 0, "ok": 0, "error": 0}


def _make_input(kind, tmp_path):
    if kind == "direct":
        target = tmp_path / "input.log"
        target.write_text("line\n" * 1000, encoding="utf-8")
        return target
    root = tmp_path / kind
    log = root / "qnxlogs" / "slog2" / "outer.log"
    log.parent.mkdir(parents=True)
    log.write_text("outer", encoding="utf-8")
    if kind == "qnxruninfo":
        payload = tmp_path / "payload" / "var" / "qnxlogs" / "slog2"
        payload.mkdir(parents=True)
        (payload / "inner.log").write_text("inner", encoding="utf-8")
        with tarfile.open(root / "QNXRunInfo.tar.gz", "w:gz") as archive:
            archive.add(tmp_path / "payload" / "var", arcname="var")
    return root


@pytest.mark.parametrize("kind", ["direct", "directory", "qnxruninfo"])
def test_real_thread_cancellation_restores_ui_and_allows_replacement(kind, tmp_path, monkeypatch):
    source = _make_input(kind, tmp_path)
    before_temps = set(tmp_path.rglob("dla_unpack_*"))
    task = AnalyzeTask(str(source), {"extract": {"main_archive": "QNXRunInfo.tar.gz"}})
    window = make_window_state(task)
    window.start.setEnabled(False)
    window.stop.setEnabled(True)
    loop = QEventLoop()
    task.finished.connect(lambda: MainWindow.on_task_thread_finished(window, task))
    task.finished.connect(loop.quit)

    # 等待后台任务实际开始后再停止，避免短输入在取消前就已处理完成。
    stop_sent = Event()
    run_analysis = task_module.Analyzer.run

    def wait_for_stop(analyzer, files):
        stop_sent.wait(timeout=3)
        return run_analysis(analyzer, files)

    def cancel_after_scan(_scan):
        MainWindow.stop_task(window)
        stop_sent.set()

    monkeypatch.setattr(task_module.Analyzer, "run", wait_for_stop)
    task.scanned.connect(cancel_after_scan)
    task.start()
    QTimer.singleShot(5000, loop.quit)
    loop.exec_()

    assert not task.isRunning()
    assert task.stop_requested
    assert task.outcome == "cancelled"
    assert window.task is None
    assert window.start.isEnabled()
    assert not window.stop.isEnabled()
    assert window.status.text() == "状态：已停止"
    assert set(tmp_path.rglob("dla_unpack_*")) == before_temps
    if kind == "qnxruninfo":
        assert (source / "QNXRunInfo/var/qnxlogs/slog2/inner.log").is_file()

    replacement = FakeTask(running=True)
    window.task = replacement
    window.start.setEnabled(False)
    window.stop.setEnabled(True)
    MainWindow.stop_task(window)
    assert replacement.stop_requested


def test_two_real_analysis_cycles_can_start_after_cancellation(tmp_path):
    source = _make_input("direct", tmp_path)
    window = make_window_state(None)

    for _ in range(2):
        task = AnalyzeTask(str(source), {})
        window.task = task
        window.start.setEnabled(False)
        window.stop.setEnabled(True)
        loop = QEventLoop()
        task.finished.connect(lambda task=task: MainWindow.on_task_thread_finished(window, task))
        task.finished.connect(loop.quit)
        task.start()
        QTimer.singleShot(0, lambda: MainWindow.stop_task(window))
        QTimer.singleShot(5000, loop.quit)
        loop.exec_()

        assert not task.isRunning()
        assert task.outcome == "cancelled"
        assert window.task is None
        assert window.start.isEnabled()
        assert not window.stop.isEnabled()
