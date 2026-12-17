import tarfile
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace

import core.task as task_module
from core.extractor import Extractor
from core.source_lease import ManagedSourceLease
from core.task import AnalyzeTask
from services.raw_log_dataset import CurrentRawLogDataset
from ui.main_window import MainWindow, TimeFilterTask, TouchTraceTask


CONFIG = {
    "extract": {"main_archive": "QNXRunInfo.tar.gz", "fallback_log_dirs": ["qnxlogs/slog2"]}
}


def _zip_log(path, name="qnxlogs/slog2/input.log"):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(name, "line\n")


def test_lease_release_is_idempotent_and_waits_for_consumer(tmp_path):
    root = tmp_path / "managed"
    root.mkdir()
    (root / "input.log").write_text("line")
    lease = ManagedSourceLease()
    lease.add_root(root)
    hold = lease.acquire()

    lease.release()
    lease.release()
    assert root.exists()
    hold.release()
    hold.release()
    assert not root.exists()


def test_cleanup_failure_is_reported_without_raising(monkeypatch, tmp_path):
    root = tmp_path / "managed"
    root.mkdir()
    messages = []
    lease = ManagedSourceLease(messages.append)
    lease.add_root(root)
    monkeypatch.setattr("core.source_lease.shutil.rmtree", lambda *_a, **_k: (_ for _ in ()).throw(OSError("locked")))

    lease.release()

    assert root.exists()
    assert messages and "locked" in messages[0]


def test_outer_archives_keep_named_sibling_roots(tmp_path):
    first_archive = tmp_path / "first.zip"
    second_archive = tmp_path / "second.zip"
    _zip_log(first_archive)
    _zip_log(second_archive)
    before = {p.name for p in tmp_path.iterdir()}

    first = Extractor()
    second = Extractor()
    first_sources = first.prepare(first_archive, CONFIG)
    second_sources = second.prepare(second_archive, CONFIG)
    first_root = first.extracted_roots[0]
    second_root = second.extracted_roots[0]

    assert first_root != second_root
    assert first_root.parent == second_root.parent == tmp_path
    assert {p.name for p in tmp_path.iterdir()} == before | {first_root.name, second_root.name}
    assert first_sources[0].is_dir() and second_sources[0].is_dir()
    first.cleanup()
    second.cleanup()
    assert first_root == tmp_path / "first" and first_root.exists()
    assert second_root == tmp_path / "second" and second_root.exists()


def test_parallel_extractors_have_distinct_roots(tmp_path):
    archives = [tmp_path / f"{index}.zip" for index in range(2)]
    for archive in archives:
        _zip_log(archive)
    roots = []
    extractors = []

    def prepare(path):
        extractor = Extractor()
        extractor.prepare(path, CONFIG)
        extractors.append(extractor)
        roots.append(extractor.extracted_roots[0])

    threads = [threading.Thread(target=prepare, args=(archive,)) for archive in archives]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(set(roots)) == 2
    for extractor in extractors:
        extractor.cleanup()


def test_outer_and_qnx_roots_are_not_deleted_on_lease_release(tmp_path):
    payload = tmp_path / "payload" / "var" / "qnxlogs" / "slog2"
    payload.mkdir(parents=True)
    (payload / "inner.log").write_text("inner")
    inner = tmp_path / "QNXRunInfo.tar.gz"
    with tarfile.open(inner, "w:gz") as archive:
        archive.add(tmp_path / "payload" / "var", arcname="var")
    outer = tmp_path / "outer.zip"
    with zipfile.ZipFile(outer, "w") as archive:
        archive.write(inner, inner.name)
        archive.writestr("qnxlogs/slog2/outer.log", "outer")

    extractor = Extractor()
    sources = extractor.prepare(outer, CONFIG)
    roots = extractor.extracted_roots
    assert len(roots) == 2
    assert all(root.exists() for root in roots)
    assert roots[0].parent == outer.parent
    assert roots[1].parent == roots[0]
    assert roots[1] in sources[0].parents
    lease = extractor.take_source_lease()
    extractor.cleanup()
    assert all(root.exists() for root in roots)
    lease.release()
    assert all(root.exists() for root in roots)
    assert roots == [tmp_path / "outer", tmp_path / "outer/QNXRunInfo"]


def test_dataset_replacement_defers_cleanup_until_hold_releases(tmp_path):
    old_root = tmp_path / "old"
    old_root.mkdir()
    old_file = old_root / "old.log"
    old_file.write_text("old")
    lease = ManagedSourceLease()
    lease.add_root(old_root)
    dataset = CurrentRawLogDataset(tmp_path)
    dataset.set_source([old_file], lease=lease)
    hold = dataset.acquire_source_lease()

    user_file = tmp_path / "user.log"
    user_file.write_text("user")
    dataset.set_source([user_file])
    assert old_root.exists()
    hold.release()
    assert not old_root.exists()
    dataset.release_sources()
    assert user_file.exists()


def test_post_analysis_tasks_release_their_holds_on_success_and_error(monkeypatch, tmp_path):
    root = tmp_path / "managed"
    root.mkdir()
    source = root / "input.log"
    source.write_text("line")
    lease = ManagedSourceLease()
    lease.add_root(root)
    dataset = CurrentRawLogDataset(tmp_path)
    dataset.set_source([source], lease=lease)

    monkeypatch.setattr("ui.main_window.TouchTraceGenerator.generate_sources", lambda *_a, **_k: {})
    touch = TouchTraceTask([source], "x", 8, source_hold=dataset.acquire_source_lease())
    dataset.release_sources()
    touch.run()
    assert not root.exists()

    root2 = tmp_path / "managed2"
    root2.mkdir()
    source2 = root2 / "input.log"
    source2.write_text("line")
    lease2 = ManagedSourceLease()
    lease2.add_root(root2)
    dataset.set_source([source2], lease=lease2)
    monkeypatch.setattr(dataset, "apply_time_range", lambda *_a: (_ for _ in ()).throw(RuntimeError("boom")))
    time_task = TimeFilterTask(dataset, None, None, {}, source_hold=dataset.acquire_source_lease())
    dataset.release_sources()
    time_task.run()
    assert not root2.exists()


def test_task_success_transfers_lease_and_failure_cleans(monkeypatch, tmp_path):
    managed = tmp_path / "managed"
    managed.mkdir()
    source = managed / "input.log"
    source.write_text("line")
    lease = ManagedSourceLease()
    lease.add_root(managed)

    class FakeExtractor:
        def __init__(self, _status): self.lease = lease
        def prepare(self, *_args): return [source]
        def take_source_lease(self): value, self.lease = self.lease, None; return value
        def cleanup(self):
            if self.lease is not None: self.lease.release()
    class FakeScanner:
        def __init__(self, **_kwargs): pass
        def scan(self, sources, **_kwargs): return SimpleNamespace(files=sources)
    class FakeAnalyzer:
        def __init__(self, *_args, **_kwargs): pass
        def run(self, _files): return SimpleNamespace(stats={})
    monkeypatch.setattr(task_module, "Extractor", FakeExtractor)
    monkeypatch.setattr(task_module, "LogScanner", FakeScanner)
    monkeypatch.setattr(task_module, "Analyzer", FakeAnalyzer)

    task = AnalyzeTask(str(source), {})
    results = []
    task.result.connect(results.append)
    task.run()
    assert task.outcome == "success" and managed.exists()
    task.take_source_lease().release()
    assert not managed.exists()


def test_task_cancellation_cleans_untransferred_lease(monkeypatch, tmp_path):
    managed = tmp_path / "cancelled"
    managed.mkdir()
    source = managed / "input.log"
    source.write_text("line")
    lease = ManagedSourceLease()
    lease.add_root(managed)

    class FakeExtractor:
        def __init__(self, _status): self.lease = lease
        def prepare(self, *_args): return [source]
        def cleanup(self): self.lease.release()
    class FakeScanner:
        def __init__(self, **_kwargs): pass
        def scan(self, sources, **_kwargs): return SimpleNamespace(files=sources)
    monkeypatch.setattr(task_module, "Extractor", FakeExtractor)
    monkeypatch.setattr(task_module, "LogScanner", FakeScanner)

    task = AnalyzeTask(str(source), {})
    task.stop()
    task.run()
    assert task.outcome == "cancelled"
    assert not managed.exists()


def test_task_extraction_error_cleans_new_outer_root(tmp_path):
    corrupt = tmp_path / "corrupt.zip"
    corrupt.write_bytes(b"not a zip")
    before = set(tmp_path.glob("dla_unpack_*"))
    task = AnalyzeTask(str(corrupt), CONFIG)
    task.run()
    assert task.outcome == "error"
    assert task.source_lease is None
    assert set(tmp_path.glob("dla_unpack_*")) == before
    assert not (tmp_path / "corrupt").exists()


def test_mainwindow_result_adopts_task_lease_and_releases_on_close(tmp_path):
    root = tmp_path / "managed"
    root.mkdir()
    source = root / "input.log"
    source.write_text("line")
    lease = ManagedSourceLease()
    lease.add_root(root)

    class FakeTask:
        scan_result = SimpleNamespace(files=[source])
        def take_source_lease(self): value, self.lease = self.lease, None; return value
    task = FakeTask()
    task.lease = lease
    dataset = CurrentRawLogDataset(tmp_path)
    window = SimpleNamespace(task=task, current_raw_dataset=dataset, last_scan=None, on_result=lambda _r: None)
    MainWindow.on_task_result(window, task, object())
    assert dataset.source_files == [source] and root.exists()
    dataset.release_sources()
    assert not root.exists()
