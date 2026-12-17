import tarfile
import zipfile
import stat
from pathlib import Path

from archive_samples import write_7z
import pytest

from core.extractor import Extractor, ExtractionError
from core.log_source_policy import LogSourcePolicy


CONFIG = {
    "extract": {
        "temp_root_name": "temp_unzip",
        "main_archive": "QNXRunInfo.tar.gz",
        "search_pattern": "**/qlog/dltlogs",
    }
}


def write_log(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_tar_gz(tar_path, source_dir):
    with tarfile.open(tar_path, "w:gz") as tar:
        tar.add(source_dir, arcname=".")


def make_directory_qnxruninfo(root, tmp_path, text="inner"):
    write_log(root / "qnxlogs" / "slog2" / "outer.log", "outer")
    payload = tmp_path / (root.name + "_payload")
    write_log(payload / "var" / "qnxlogs" / "slog2" / "inner.log", text)
    make_tar_gz(root / "QNXRunInfo.tar.gz", payload)


def test_directory_input_collects_slog2_and_pack(tmp_path):
    write_log(tmp_path / "qnxlogs" / "slog2" / "outer.log")
    write_log(tmp_path / "qnxlogs" / "slog2" / "pack" / "inner.log")

    sources = Extractor().prepare(tmp_path, CONFIG)
    source_paths = {p.resolve() for p in sources}

    assert (tmp_path / "qnxlogs" / "slog2").resolve() in source_paths
    assert (tmp_path / "qnxlogs" / "slog2" / "pack").resolve() in source_paths


def test_archive_collects_outer_and_qnxruninfo_logs(tmp_path):
    package = tmp_path / "package"
    write_log(package / "qnxlogs" / "slog2" / "outer.log")

    tar_root = tmp_path / "tar_root"
    write_log(tar_root / "var" / "qnxlogs" / "slog2" / "inner.log")
    main_tar = package / "QNXRunInfo.tar.gz"
    main_tar.parent.mkdir(parents=True, exist_ok=True)
    make_tar_gz(main_tar, tar_root)

    zip_path = tmp_path / "logs.zip"
    with zipfile.ZipFile(zip_path, "w") as z:
        for p in package.rglob("*"):
            if p.is_file():
                z.write(p, p.relative_to(package))

    extractor = Extractor()
    try:
        sources = extractor.prepare(zip_path, CONFIG)
        source_text = "\n".join(str(p) for p in sources)
        assert "qnxlogs" in source_text
        assert "QNXRunInfo" in source_text
        assert "var" in source_text
    finally:
        extractor.cleanup()


def test_7z_archive_collects_outer_and_qnxruninfo_logs(tmp_path):
    # 验证顶层 7z 包与 ZIP 包一样，可以同时收集外层和内部日志。
    package = tmp_path / "package"
    write_log(package / "qnxlogs" / "slog2" / "outer.log")

    tar_root = tmp_path / "tar_root"
    write_log(tar_root / "var" / "qnxlogs" / "slog2" / "inner.log")
    main_tar = package / "QNXRunInfo.tar.gz"
    main_tar.parent.mkdir(parents=True, exist_ok=True)
    make_tar_gz(main_tar, tar_root)

    sevenzip_path = tmp_path / "logs.7z"
    write_7z(sevenzip_path, [(p.relative_to(package), p.read_bytes())
                            for p in package.rglob("*") if p.is_file()])

    extractor = Extractor()
    try:
        sources = extractor.prepare(sevenzip_path, CONFIG)
        source_text = "\n".join(str(p) for p in sources)
        assert "qnxlogs" in source_text
        assert "QNXRunInfo" in source_text
        assert "var" in source_text
    finally:
        extractor.cleanup()


def test_direct_log_file_is_accepted(tmp_path):
    for name in ("test.log", "test.txt", "test.gz"):
        log = tmp_path / "some" / "nested" / name
        write_log(log)
        sources = Extractor().prepare(log, CONFIG)
        assert sources == [log]


def test_multi_selecting_plain_log_files_is_accepted(tmp_path):
    a, b = tmp_path / "1.log", tmp_path / "2.log"
    write_log(a); write_log(b)
    assert Extractor().prepare([a, b], CONFIG) == [a, b]


@pytest.mark.parametrize("name", ["package.tar.gz", "package.tgz", "package.rar"])
def test_multi_selecting_an_unextracted_archive_fails_clearly(tmp_path, name):
    # 多选时每个文件直接交给扫描器，不能把需要单独解包的整包文件当成日志。
    archive = tmp_path / name
    archive.write_bytes(b"not really a valid archive, content is irrelevant here")
    with pytest.raises(ExtractionError, match="未解压的压缩包"):
        Extractor().prepare([archive], CONFIG)


def test_multi_selecting_a_single_member_zip_is_still_accepted(tmp_path):
    # 只有一个成员的 ZIP 可以作为轮转日志直接读取。
    path = tmp_path / "rotated.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("log.txt", "hello\n")
    assert Extractor().prepare([path], CONFIG) == [path]


def test_multi_selecting_a_multi_member_zip_fails_clearly(tmp_path):
    path = tmp_path / "package.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("a.txt", "a")
        z.writestr("b.txt", "b")
    with pytest.raises(ExtractionError, match="未解压的压缩包"):
        Extractor().prepare([path], CONFIG)


def test_multi_selecting_a_single_member_7z_is_still_accepted(tmp_path):
    path = tmp_path / "rotated.7z"
    write_7z(path, [("log.txt", "hello\n")])
    assert Extractor().prepare([path], CONFIG) == [path]


def test_multi_selecting_a_multi_member_7z_fails_clearly(tmp_path):
    path = tmp_path / "package.7z"
    write_7z(path, [("a.txt", "a"), ("b.txt", "b")])
    with pytest.raises(ExtractionError, match="未解压的压缩包"):
        Extractor().prepare([path], CONFIG)


def test_selecting_pack_directory_is_accepted(tmp_path):
    pack = tmp_path / "qnxlogs" / "slog2" / "pack"
    write_log(pack / "test.log")

    sources = Extractor().prepare(pack, CONFIG)

    assert pack.resolve() in {p.resolve() for p in sources}


def test_missing_input_raises(tmp_path):
    with pytest.raises(ExtractionError):
        Extractor().prepare(tmp_path / "missing", CONFIG)


@pytest.mark.parametrize("source", ["ProgramFiles", "PATH"])
def test_find_full_7zip_on_windows(tmp_path, monkeypatch, source):
    from utils import seven_zip

    folder = tmp_path / "7-Zip"
    folder.mkdir()
    for key in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv(source, str(folder if source == "PATH" else tmp_path))
    (folder / "7z.exe").touch()
    with pytest.raises(seven_zip.SevenZipUnavailable, match="7z.dll"):
        seven_zip.executable()
    (folder / "7z.dll").touch()
    assert seven_zip.executable() == folder / "7z.exe"


def test_missing_engine_keeps_source_and_allows_plain_logs(tmp_path, monkeypatch):
    from utils import seven_zip

    def missing():
        raise seven_zip.SevenZipUnavailable("请安装 7-Zip")

    monkeypatch.setattr(seven_zip, "executable", missing)
    archive = tmp_path / "test.rar"
    archive.write_bytes(b"source")
    with pytest.raises(ExtractionError, match="7-Zip"):
        Extractor().prepare(archive, CONFIG)
    assert archive.read_bytes() == b"source"
    assert not archive.with_suffix("").exists()
    log = tmp_path / "test.log"
    write_log(log)
    assert Extractor().prepare(log, CONFIG) == [log]


def test_selected_directory_with_direct_logs_is_accepted(tmp_path):
    # 用户可以选择任意名称的目录，日志文件可直接位于其下。
    selected = tmp_path / "1_2026-07-20-11-34-50"
    write_log(selected / "slog2.log")
    write_log(selected / "2_2026-07-20-11-35-00")

    sources = Extractor().prepare(selected, CONFIG)

    assert selected.resolve() in {p.resolve() for p in sources}


def test_nested_arbitrary_log_directory_is_not_treated_as_log_source(tmp_path):
    write_log(tmp_path / "some" / "vehicle_spi_log" / "unexpected.log")

    with pytest.raises(ExtractionError):
        Extractor().prepare(tmp_path, CONFIG)


def test_standalone_pack_directory_is_accepted(tmp_path):
    pack = tmp_path / "pack"
    write_log(pack / "test.log")

    sources = Extractor().prepare(pack, CONFIG)

    assert pack.resolve() in {p.resolve() for p in sources}


def test_logs_and_dltlogs_are_not_log_sources(tmp_path):
    write_log(tmp_path / "logs" / "a.log")
    write_log(tmp_path / "dltlogs" / "b.log")

    with pytest.raises(ExtractionError):
        Extractor().prepare(tmp_path, CONFIG)


def test_search_pattern_cannot_reintroduce_dltlogs(tmp_path):
    write_log(tmp_path / "qlog" / "dltlogs" / "a.log")

    with pytest.raises(ExtractionError):
        Extractor().prepare(tmp_path, CONFIG)


def test_recursive_pack_under_systeminfo_is_ignored(tmp_path):
    from core.extractor import Extractor
    (tmp_path / "qnxlogs" / "systeminfo" / "pack").mkdir(parents=True)
    (tmp_path / "qnxlogs" / "systeminfo" / "pack" / "bad.log").write_text("bad")
    (tmp_path / "qnxlogs" / "slog2" / "pack").mkdir(parents=True)
    (tmp_path / "qnxlogs" / "slog2" / "pack" / "good.log").write_text("good")
    cfg = {"extract": {}}
    sources = Extractor()._find_log_sources([tmp_path], cfg)
    assert any(p.name == "slog2" for p in sources)
    assert not any(str(p).replace('\\','/').endswith("systeminfo/pack") for p in sources)


def test_directory_input_also_extracts_qnxruninfo(tmp_path):
    import tarfile
    from core.extractor import Extractor
    root = tmp_path / "logs"
    (root / "qnxlogs" / "slog2").mkdir(parents=True)
    (root / "qnxlogs" / "slog2" / "outer.log").write_text("outer")
    payload = tmp_path / "payload"
    (payload / "var" / "qnxlogs" / "slog2").mkdir(parents=True)
    (payload / "var" / "qnxlogs" / "slog2" / "inner.log").write_text("inner")
    tar_path = root / "QNXRunInfo.tar.gz"
    with tarfile.open(tar_path, "w:gz") as t:
        t.add(payload / "var", arcname="var")
    cfg = {"extract": {"main_archive": "QNXRunInfo.tar.gz", "temp_root_name": "temp_unzip"}}
    sources = Extractor().prepare(root, cfg)
    paths = {str(p).replace('\\','/') for p in sources}
    assert any(p.endswith("qnxlogs/slog2") for p in paths)
    assert any(p.endswith("QNXRunInfo/var/qnxlogs/slog2") for p in paths)


def test_directory_input_orders_qnxruninfo_before_outer_qnxlogs(tmp_path):
    root = tmp_path / "logs"
    (root / "qnxlogs" / "slog2").mkdir(parents=True)
    (root / "qnxlogs" / "slog2" / "new.log").write_text("new")
    payload = tmp_path / "payload"
    (payload / "var" / "qnxlogs" / "slog2").mkdir(parents=True)
    (payload / "var" / "qnxlogs" / "slog2" / "old.log").write_text("old")
    tar_path = root / "QNXRunInfo.tar.gz"
    with tarfile.open(tar_path, "w:gz") as t:
        t.add(payload / "var", arcname="var")

    cfg = {"extract": {"main_archive": "QNXRunInfo.tar.gz", "temp_root_name": "temp_unzip"}}
    sources = Extractor().prepare(root, cfg)
    paths = [str(p).replace('\\', '/') for p in sources]
    qnx_idx = next(i for i, p in enumerate(paths) if p.endswith("QNXRunInfo/var/qnxlogs/slog2"))
    outer_idx = next(i for i, p in enumerate(paths) if p.endswith("logs/qnxlogs/slog2"))
    assert qnx_idx < outer_idx


def test_qnxruninfo_root_persists_and_is_reused(tmp_path):
    root = tmp_path / "logs"
    make_directory_qnxruninfo(root, tmp_path)

    first = Extractor()
    first_sources = first.prepare(root, CONFIG)
    first_temp = first.extracted_roots[0]
    extracted_file = next(first_temp.rglob("inner.log"))
    assert first_temp.parent == root.resolve()
    assert extracted_file.read_text(encoding="utf-8") == "inner"
    assert not (root / "temp_unzip_QNXRunInfo_extract").exists()
    first.cleanup()
    assert first_temp == root / "QNXRunInfo" and first_temp.exists()

    second = Extractor()
    second.prepare(root, CONFIG)
    second_temp = second.extracted_roots[0]
    assert second_temp == first_temp
    second.cleanup()
    assert second_temp.exists()


def test_stale_legacy_tree_is_untouched_and_not_used_for_archive_discovery(tmp_path):
    root = tmp_path / "logs"
    make_directory_qnxruninfo(root, tmp_path, "fresh")
    stale = root / "temp_unzip_QNXRunInfo_extract"
    stale_log = stale / "log" / "dota" / "elog_vdi.log"
    write_log(stale_log, "stale")
    nested_payload = tmp_path / "legacy_payload"
    write_log(nested_payload / "var" / "qnxlogs" / "slog2" / "bad.log", "bad")
    make_tar_gz(stale / "QNXRunInfo.tar.gz", nested_payload)

    extractor = Extractor()
    stale_log.chmod(stat.S_IREAD)
    try:
        sources = extractor.prepare(root, CONFIG)
        assert stale_log.read_text(encoding="utf-8") == "stale"
        assert len(extractor.extracted_roots) == 1
        assert not any(stale == path or stale in path.parents for path in sources)
    finally:
        extractor.cleanup()
        stale_log.chmod(stat.S_IWRITE)


def test_qnxruninfo_remains_after_downstream_exception(tmp_path):
    root = tmp_path / "logs"
    make_directory_qnxruninfo(root, tmp_path)
    extractor = Extractor()
    temp_root = None
    with pytest.raises(RuntimeError, match="downstream"):
        try:
            sources = extractor.prepare(root, CONFIG)
            temp_root = extractor.extracted_roots[0]
            assert all(path.exists() for path in sources)
            raise RuntimeError("downstream")
        finally:
            extractor.cleanup()
    assert temp_root is not None and temp_root.exists()


def test_corrupt_qnxruninfo_error_is_propagated_and_temp_can_be_cleaned(tmp_path):
    root = tmp_path / "logs"
    write_log(root / "qnxlogs" / "slog2" / "outer.log")
    (root / "QNXRunInfo.tar.gz").write_bytes(b"not a tar archive")
    extractor = Extractor()
    with pytest.raises(ExtractionError):
        try:
            extractor.prepare(root, CONFIG)
        finally:
            extractor.cleanup()
    assert extractor.extracted_roots == []


def test_zip_orders_qnxruninfo_before_outer_qnxlogs(tmp_path):
    package = tmp_path / "package"
    (package / "qnxlogs" / "slog2").mkdir(parents=True)
    (package / "qnxlogs" / "slog2" / "new.log").write_text("new")
    payload = tmp_path / "payload"
    (payload / "var" / "qnxlogs" / "slog2").mkdir(parents=True)
    (payload / "var" / "qnxlogs" / "slog2" / "old.log").write_text("old")
    tar_path = package / "QNXRunInfo.tar.gz"
    with tarfile.open(tar_path, "w:gz") as t:
        t.add(payload / "var", arcname="var")

    zip_path = tmp_path / "logs.zip"
    with zipfile.ZipFile(zip_path, "w") as z:
        for p in package.rglob("*"):
            if p.is_file():
                z.write(p, p.relative_to(package))

    extractor = Extractor()
    try:
        sources = extractor.prepare(zip_path, CONFIG)
        paths = [str(p).replace('\\', '/') for p in sources]
        qnx_idx = next(i for i, p in enumerate(paths) if "QNXRunInfo/var/qnxlogs/slog2" in p)
        outer_idx = next(i for i, p in enumerate(paths) if p == (extractor.extracted_roots[0] / "qnxlogs/slog2").as_posix())
        assert qnx_idx < outer_idx
    finally:
        extractor.cleanup()


@pytest.mark.parametrize(
    ("main_archive", "inner_archive"),
    [
        ("QNXRunInfo.tar.gz", Path("QNXRunInfo.tar.gz")),
        ("qnx/QNXRunInfo.tar.gz", Path("qnx/QNXRunInfo.tar.gz")),
    ],
)
def test_wrapped_outer_zip_preserves_qnxruninfo_before_outer_sources(
    tmp_path, main_archive, inner_archive
):
    package = tmp_path / "package" / "wrapper"
    write_log(package / "qnxlogs" / "slog2" / "outer.log", "outer")
    payload = tmp_path / "payload"
    write_log(payload / "var" / "qnxlogs" / "slog2" / "inner.log", "inner")
    tar_path = package / inner_archive
    tar_path.parent.mkdir(parents=True, exist_ok=True)
    make_tar_gz(tar_path, payload)
    archive = tmp_path / "logs.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for path in package.rglob("*"):
            if path.is_file():
                z.write(path, path.relative_to(tmp_path / "package"))
    cfg = {
        "extract": {"main_archive": main_archive, "temp_root_name": "outer"},
        "log_sources": {
            "archive_paths": ["var/qnxlogs/slog2", "qnxlogs/slog2"],
            "directory_rules": [
                {"extension": ".log", "directory": "var/qnxlogs/slog2"},
                {"extension": ".log", "directory": "qnxlogs/slog2"},
            ],
        },
    }
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    extractor = Extractor()
    try:
        sources = extractor.prepare(archive, cfg, policy)
        paths = [str(path).replace("\\", "/") for path in sources]
        inner_index = next(index for index, path in enumerate(paths) if path.endswith("var/qnxlogs/slog2"))
        outer_index = next(index for index, path in enumerate(paths) if path.endswith("wrapper/qnxlogs/slog2"))
        assert inner_index < outer_index
    finally:
        extractor.cleanup()


def test_corrupt_outer_zip_still_propagates_archive_error(tmp_path):
    archive = tmp_path / "broken.zip"
    archive.write_bytes(b"not a zip archive")

    extractor = Extractor()
    try:
        with pytest.raises(ExtractionError):
            extractor.prepare(archive, CONFIG)
    finally:
        extractor.cleanup()


def test_read_only_archive_parent_does_not_fall_back_to_temp(tmp_path, monkeypatch):
    archive = tmp_path / "logs.zip"
    archive.touch()
    calls = []

    def deny_creation(*, prefix, dir):
        calls.append(dir)
        raise PermissionError("拒绝写入")

    monkeypatch.setattr("core.extractor.tempfile.TemporaryDirectory", deny_creation)
    extractor = Extractor()
    with pytest.raises(ExtractionError, match="写入权限") as error:
        extractor.prepare(archive, CONFIG)
    assert str(tmp_path) in str(error.value)
    assert calls == [tmp_path]
    assert extractor.extracted_roots == []
    assert archive.exists()
