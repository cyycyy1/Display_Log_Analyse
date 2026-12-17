import tarfile
from pathlib import Path

import pytest

from core.extractor import ExtractionError, Extractor
from core.scanner import LogScanner


LEGACY_NAMES = ("temp_unzip", "temp_unzip_QNXRunInfo_extract")
QNX_CONFIG = {
    "extract": {
        "main_archive": "QNXRunInfo.tar.gz",
        "fallback_log_dirs": ["var/qnxlogs/slog2", "qnxlogs/slog2"],
    }
}


def _write(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _qnx_archive(path, payload_root, filename):
    log = _write(payload_root / "var" / "qnxlogs" / "slog2" / filename, filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, "w:gz") as archive:
        archive.add(payload_root / "var", arcname="var")
    return log


@pytest.mark.parametrize("legacy_name", LEGACY_NAMES)
def test_scanner_prunes_exact_legacy_directories_without_mutating_them(tmp_path, legacy_name):
    good = _write(tmp_path / "qnxlogs" / "slog2" / "good.log", "good")
    stale = _write(tmp_path / "old" / legacy_name / "wrapper" / "qnxlogs" / "slog2" / "stale.log", "stale")
    before = (stale.read_bytes(), stale.stat().st_mtime_ns)

    result = LogScanner().scan([tmp_path])

    assert result.files == [good]
    assert stale.exists()
    assert (stale.read_bytes(), stale.stat().st_mtime_ns) == before


def test_scanner_prunes_casefolded_name_but_keeps_near_names(tmp_path):
    excluded = _write(tmp_path / "TEMP_UNZIP" / "qnxlogs" / "slog2" / "excluded.log")
    backup = _write(tmp_path / "temp_unzip_backup" / "qnxlogs" / "slog2" / "backup.log", "backup")
    prefixed = _write(tmp_path / "my_temp_unzip" / "qnxlogs" / "slog2" / "prefixed.log", "prefixed")

    result = LogScanner().scan([tmp_path])

    assert result.files == [backup, prefixed]
    assert excluded.exists()


def test_scanner_prunes_legacy_directory_at_arbitrary_depth(tmp_path):
    good = _write(tmp_path / "genuine" / "qnxlogs" / "slog2" / "good.log")
    _write(tmp_path / "old_backup" / "deeper" / "temp_unzip" / "qnxlogs" / "slog2" / "stale.log")
    assert LogScanner().scan([tmp_path]).files == [good]


def test_extractor_ignores_stale_qnx_archive_and_keeps_genuine_archive(tmp_path):
    stale_archive = tmp_path / "temp_unzip" / "QNXRunInfo.tar.gz"
    genuine_archive = tmp_path / "genuine" / "QNXRunInfo.tar.gz"
    _qnx_archive(stale_archive, tmp_path / "stale_payload", "stale.log")
    _qnx_archive(genuine_archive, tmp_path / "good_payload", "good.log")
    stale_before = (stale_archive.read_bytes(), stale_archive.stat().st_mtime_ns)
    extractor = Extractor()
    try:
        sources = extractor.prepare(tmp_path, QNX_CONFIG)
        source_text = "\n".join(str(path).casefold() for path in sources)
        assert "good.log" not in source_text  # 检查根目录集合而非单个文件。
        assert len(extractor.extracted_roots) == 1
        extracted_names = {path.name for root in extractor.extracted_roots for path in root.rglob("*.log")}
        assert extracted_names == {"good.log"}
        assert (stale_archive.read_bytes(), stale_archive.stat().st_mtime_ns) == stale_before
    finally:
        extractor.cleanup()


@pytest.mark.parametrize("legacy_name", LEGACY_NAMES)
def test_explicit_selected_legacy_root_is_not_accepted(tmp_path, legacy_name):
    root = tmp_path / legacy_name
    stale = _write(root / "qnxlogs" / "slog2" / "stale.log")
    assert LogScanner().scan([root]).files == []
    with pytest.raises(ExtractionError):
        Extractor().prepare(root, QNX_CONFIG)
    assert stale.exists()


def test_direct_file_inside_near_name_remains_supported(tmp_path):
    direct = _write(tmp_path / "temp_unzip_backup" / "arbitrary-name.log", "direct")
    assert LogScanner().scan([direct]).files == [direct]


def test_parent_scan_skips_live_unpack_directories_but_explicit_roots_work(tmp_path):
    source = tmp_path / "source"
    _qnx_archive(source / "QNXRunInfo.tar.gz", tmp_path / "payload", "inside.log")
    original = _write(source / "dla_unpack_backup" / "qnxlogs" / "slog2" / "outside.log", "original")
    extractor = Extractor()
    try:
        prepared = extractor.prepare(source, QNX_CONFIG)
        assert [path.name for path in LogScanner().scan(prepared).files] == ["inside.log", "outside.log"]
        assert LogScanner().scan([source]).files == [original]
    finally:
        extractor.cleanup()
    assert original.read_text() == "original"
