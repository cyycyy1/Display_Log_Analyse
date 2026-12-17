import io
import gzip
import json
import tarfile
from types import MappingProxyType
from pathlib import Path

import pytest

from core.extractor import ExtractionError, Extractor
from core.log_source_policy import LogSourcePolicy
from core.scanner import LogScanner


def _tar_bytes(members):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        for name, payload in members:
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
    return stream.getvalue()


def _config(**rule_overrides):
    rule = {
        "path": "var/qnxruninfo/qnxlog/QNXLogPackage.tar.gz",
        "log_root": "sysinfo/qnxlogs",
        "root_patterns": ["[0-9]*.log"],
        "current_patterns": ["slog2info1.log", "slog2info2.log"],
        "pack_directory": "pack",
        "pack_pattern": "*.tar.gz",
        "pack_member_pattern": "*.log",
        "max_members": 128,
        "max_total_bytes": 32 * 1024 * 1024,
        "max_pack_member_bytes": 1024 * 1024,
    }
    rule.update(rule_overrides)
    return {
        "extract": {"input_type": "extracted", "main_archive": "QNXRunInfo.tar.gz"},
        "log_sources": {
            "archive_paths": [],
            "directory_rules": [{"extension": ".log", "directory": "logical"}],
            "ignored_extensions": [".txt"],
            "logical_archives": [rule],
        },
    }


def _expanded_config(**rule_overrides):
    cfg = _config()
    rule = {
        "path_suffix": "qnxlog/sysinfo/qnxlogs",
        "root_patterns": ["[0-9]*.log"],
        "current_patterns": ["slog2info1.log", "slog2info2.log"],
        "pack_directory": "pack",
        "pack_pattern": "*.tar.gz",
        "pack_member_pattern": "*.log",
        "max_pack_member_bytes": 1024 * 1024,
    }
    rule.update(rule_overrides)
    cfg["log_sources"]["expanded_log_sources"] = [rule]
    return cfg


def _production_8155_config():
    path = Path(__file__).resolve().parents[1] / "config" / "chery_icc2_8155.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _write_expanded_qnxlogs(tmp_path, files=(), packs=()):
    root = (
        tmp_path / "QNXRunInfo" / "var" / "qnxruninfo" / "qnxlog"
        / "sysinfo" / "qnxlogs"
    )
    root.mkdir(parents=True)
    for name, payload in files:
        (root / name).write_bytes(payload)
    for name, members in packs:
        (root / "pack").mkdir(exist_ok=True)
        (root / "pack" / name).write_bytes(_tar_bytes(members))
    return root


def _write_qnxruninfo(selected, tmp_path, package_members):
    nested = _tar_bytes(package_members)
    payload = tmp_path / "qnxruninfo_payload"
    archive_path = payload / "QNXRunInfo" / "var" / "qnxruninfo" / "qnxlog" / "QNXLogPackage.tar.gz"
    archive_path.parent.mkdir(parents=True)
    archive_path.write_bytes(nested)
    selected.mkdir(parents=True, exist_ok=True)
    with tarfile.open(selected / "QNXRunInfo.tar.gz", "w:gz") as archive:
        archive.add(payload / "QNXRunInfo", arcname="QNXRunInfo")


def _logical_files(selected, tmp_path, members, *, cfg=None, status=None):
    _write_qnxruninfo(selected, tmp_path, members)
    cfg = cfg or _config()
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    extractor = Extractor(status=status)
    sources = extractor.prepare(selected, cfg, policy)
    result = LogScanner(policy).scan(sources)
    return extractor, result.files


def test_one_member_pack_archives_become_ordered_logical_logs(tmp_path):
    selected = tmp_path / "selected"
    members = [
        ("/sysinfo/qnxlogs/225_2026-05-25-20-56-52.log", b"2026-05-25 20:56:10.565 root 225\n"),
        ("/sysinfo/qnxlogs/3384_2026-06-10-16-57-08.log", b"2000-01-01 00:04:08.290 rollback\n"),
        ("/sysinfo/qnxlogs/3559_2000-01-01-00-00-09.log", b"2026-06-17 20:45:27.172 bad filename timestamp\n"),
        ("/sysinfo/qnxlogs/4630_2026-08-10-19-09-59.log", b"2026-08-10 18:48:24.019 root 4630\n"),
        ("/sysinfo/qnxlogs/4943_2026-08-19-15-21-48.log", b"root 4943\n"),
        ("/sysinfo/qnxlogs/slog2info1.log", b"current\n"),
        ("/sysinfo/qnxlogs/slog2info2.log", b""),
        ("/sysinfo/qnxlogs/copyout/fastlog1/slog2info.log", b"snapshot\n"),
        ("/sysinfo/qnxlogs/pack/4931_2026-08-19-13-37-30.tar.gz", _tar_bytes([
            ("/sysinfo/qnxlogs/4931_2026-08-19-13-37-30.log", b"logical 4931\n")
        ])),
        ("/sysinfo/qnxlogs/pack/4939_2026-08-19-23-44-30.tar.gz", _tar_bytes([
            ("/sysinfo/qnxlogs/4939_2026-08-19-23-44-30.log", b"2026-08-19 14:38:55.528 wrong filename metadata\n")
        ])),
        ("/sysinfo/qnxlogs/pack/4943_2026-08-19-15-21-48.tar.gz", b""),
        ("/sysinfo/qnxlogs/pack/4953_2026-08-19-17-41-26.tar.gz", _tar_bytes([
            ("/sysinfo/qnxlogs/4953_2026-08-19-17-41-26.log", b"logical 4953\n")
        ])),
    ]

    extractor, files = _logical_files(selected, tmp_path, members)
    try:
        assert [path.name for path in files] == [
            "225_2026-05-25-20-56-52.log",
            "3384_2026-06-10-16-57-08.log",
            "3559_2000-01-01-00-00-09.log",
            "4630_2026-08-10-19-09-59.log",
            "4931_2026-08-19-13-37-30.log",
            "4939_2026-08-19-23-44-30.log",
            "4943_2026-08-19-15-21-48.log",
            "4953_2026-08-19-17-41-26.log",
            "slog2info1.log",
        ]
        main, package, pack = extractor.extracted_roots
        assert main.parent == selected
        assert package.parent == next(main.rglob("QNXLogPackage.tar.gz")).parent
        assert pack == package / "sysinfo/qnxlogs/pack/解压日志"
        assert len(list(pack.glob("*.log"))) == 3
        assert all(path.parent == pack for path in files if path.name.startswith(("4931_", "4939_", "4953_")))
        assert next(path for path in files if path.name.startswith("4931_")).read_text() == "logical 4931\n"
        assert not any(path.name.endswith(".tar.gz") for path in files)
        assert not any(path.name == "slog2info2.log" for path in files)
        assert not any("copyout" in path.parts for path in files)
    finally:
        roots = extractor.extracted_roots
        extractor.cleanup()
        assert all(root.exists() for root in roots)


def test_duplicate_sequence_prefers_root_log_over_valid_pack(tmp_path):
    members = [
        ("/sysinfo/qnxlogs/4943_current.log", b"root wins\n"),
        ("/sysinfo/qnxlogs/pack/4943_archive.tar.gz", _tar_bytes([
            ("/sysinfo/qnxlogs/4943_archive.log", b"pack loses\n")
        ])),
    ]
    extractor, files = _logical_files(tmp_path / "selected", tmp_path, members)
    try:
        assert [path.name for path in files] == ["4943_current.log"]
        assert files[0].read_text() == "root wins\n"
    finally:
        extractor.cleanup()


def test_logical_archive_accepts_loaded_profile_mapping(tmp_path):
    selected = tmp_path / "selected"
    members = [
        ("/sysinfo/qnxlogs/225_loaded.log", b"loaded profile\n"),
    ]
    rule = MappingProxyType(_config()["log_sources"]["logical_archives"][0])
    cfg = _config()
    cfg["log_sources"] = MappingProxyType(
        {**cfg["log_sources"], "logical_archives": (rule,)}
    )
    extractor, files = _logical_files(selected, tmp_path, members, cfg=cfg)
    try:
        assert [path.name for path in files] == ["225_loaded.log"]
    finally:
        extractor.cleanup()


@pytest.mark.parametrize("payload", [b"", b"not a tar archive"])
def test_empty_or_malformed_pack_is_skipped_safely(tmp_path, payload):
    messages = []
    members = [
        ("/sysinfo/qnxlogs/pack/4943_bad.tar.gz", payload),
        ("/sysinfo/qnxlogs/slog2info1.log", b"current\n"),
    ]
    extractor, files = _logical_files(
        tmp_path / "selected", tmp_path, members, status=messages.append
    )
    try:
        assert [path.name for path in files] == ["slog2info1.log"]
        assert any("4943_bad.tar.gz" in message for message in messages)
    finally:
        extractor.cleanup()


def test_multi_member_pack_is_rejected_instead_of_silently_adding_members(tmp_path):
    messages = []
    members = [
        ("/sysinfo/qnxlogs/pack/4931_multi.tar.gz", _tar_bytes([
            ("/sysinfo/qnxlogs/4931_a.log", b"a\n"),
            ("/sysinfo/qnxlogs/4931_b.log", b"b\n"),
        ])),
        ("/sysinfo/qnxlogs/slog2info1.log", b"current\n"),
    ]
    extractor, files = _logical_files(
        tmp_path / "selected", tmp_path, members, status=messages.append
    )
    try:
        assert [path.name for path in files] == ["slog2info1.log"]
        assert any("4931_multi.tar.gz" in message and "1" in message for message in messages)
    finally:
        extractor.cleanup()


def test_pack_member_sequence_must_match_archive_sequence(tmp_path):
    messages = []
    members = [
        ("/sysinfo/qnxlogs/pack/4931_wrong.tar.gz", _tar_bytes([
            ("/sysinfo/qnxlogs/9999_wrong.log", b"wrong sequence\n")
        ])),
        ("/sysinfo/qnxlogs/slog2info1.log", b"current\n"),
    ]
    extractor, files = _logical_files(
        tmp_path / "selected", tmp_path, members, status=messages.append
    )
    try:
        assert [path.name for path in files] == ["slog2info1.log"]
        assert any("4931_wrong.tar.gz" in message for message in messages)
    finally:
        extractor.cleanup()


def test_expanded_qnxlogs_selects_current_logs_and_unpacks_rotation(tmp_path):
    root = _write_expanded_qnxlogs(
        tmp_path,
        files=[
            ("362_2026-06-14-11-44-12.log", b"root 362\n"),
            ("slog2info1.log", b"current one\n"),
            ("slog2info2.log", b"current two\n"),
            ("not_a_declared_source.log", b"ignore\n"),
            ("ignored.txt", b"ignore\n"),
        ],
        packs=[
            ("363_2026-06-14-12-04-05.tar.gz", [
                ("/sysinfo/qnxlogs/363_2026-06-14-12-04-05.log", b"pack 363\n"),
            ]),
        ],
    )
    cfg = _expanded_config()
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    extractor = Extractor()
    try:
        sources = extractor.prepare(root, cfg, policy)
        result = LogScanner(policy).scan(sources)
        assert [path.name for path in result.files] == [
            "362_2026-06-14-11-44-12.log",
            "363_2026-06-14-12-04-05.log",
            "slog2info1.log",
            "slog2info2.log",
        ]
        assert result.files[1].read_text() == "pack 363\n"
        assert all(path.suffix == ".log" for path in result.files)
        assert result.duplicates == []
        assert result.errors == []
    finally:
        roots = extractor.extracted_roots
        extractor.cleanup()
        assert all(root.exists() for root in roots)


def test_standalone_8155_qnxlogs_directory_uses_profile_pack_rules(tmp_path):
    root = tmp_path / "qnxlogs"
    root.mkdir()
    (root / "2249_current.log").write_bytes(b"root 2249\n")
    (root / "slog2info2.log").write_bytes(b"current\n")
    (root / "copyout").mkdir()
    (root / "copyout" / "2251_copy.log").write_bytes(b"ignore\n")
    pack = root / "pack"
    pack.mkdir()
    (pack / "2250_rotation.tar.gz").write_bytes(_tar_bytes([
        ("/sysinfo/qnxlogs/2250_rotation.log", b"pack 2250\n"),
    ]))
    cfg = _production_8155_config()
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    extractor = Extractor()
    try:
        files = LogScanner(policy).scan(extractor.prepare(root, cfg, policy)).files
        assert [path.name for path in files] == [
            "2249_current.log", "2250_rotation.log", "slog2info2.log",
        ]
        assert files[1].read_bytes() == b"pack 2250\n"
    finally:
        extractor.cleanup()


@pytest.mark.parametrize("file_selection", [False, True])
def test_8155_pack_archive_selected_as_archive_or_one_file(tmp_path, file_selection):
    pack = tmp_path / "qnxlogs" / "pack"
    pack.mkdir(parents=True)
    archive = pack / "2250_rotation.tar.gz"
    archive.write_bytes(_tar_bytes([
        ("/sysinfo/qnxlogs/2250_rotation.log", b"pack 2250\n"),
    ]))
    cfg = _production_8155_config()
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    extractor = Extractor()
    try:
        selected = [archive] if file_selection else archive
        files = LogScanner(policy).scan(extractor.prepare(selected, cfg, policy)).files
        assert [path.name for path in files] == ["2250_rotation.log"]
        assert files[0].read_bytes() == b"pack 2250\n"
    finally:
        extractor.cleanup()


def test_8155_multiple_selected_pack_archives_are_scanned_in_sequence(tmp_path):
    pack = tmp_path / "qnxlogs" / "pack"
    pack.mkdir(parents=True)
    archives = []
    for sequence in (2792, 2793, 2794, 2795):
        archive = pack / f"{sequence}_rotation.tar.gz"
        archive.write_bytes(_tar_bytes([
            (f"/sysinfo/qnxlogs/{sequence}_rotation.log", f"pack {sequence}\n".encode()),
        ]))
        archives.append(archive)
    cfg = _production_8155_config()
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    extractor = Extractor()
    roots = []
    try:
        selected = [archives[3], archives[0], archives[2], archives[1]]
        result = LogScanner(policy).scan(extractor.prepare(selected, cfg, policy))
        assert [path.name for path in result.files] == [
            f"{sequence}_rotation.log" for sequence in (2792, 2793, 2794, 2795)
        ]
        assert [path.read_bytes() for path in result.files] == [
            f"pack {sequence}\n".encode() for sequence in (2792, 2793, 2794, 2795)
        ]
        assert not result.errors
        roots = list(extractor.extracted_roots)
        assert roots == [pack / "解压日志"]
        assert all(path.parent == roots[0] for path in result.files)
    finally:
        extractor.cleanup()
    assert all(root.exists() for root in roots)


def test_8155_selected_pack_archive_can_mix_with_plain_and_gzip_logs(tmp_path):
    pack = tmp_path / "qnxlogs" / "pack"
    pack.mkdir(parents=True)
    archive = pack / "2793_rotation.tar.gz"
    archive.write_bytes(_tar_bytes([
        ("/sysinfo/qnxlogs/2793_rotation.log", b"pack 2793\n"),
    ]))
    plain = tmp_path / "2792_current.log"
    plain.write_bytes(b"plain 2792\n")
    compressed = tmp_path / "2794_current.gz"
    compressed.write_bytes(gzip.compress(b"gzip 2794\n"))
    cfg = _production_8155_config()
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    extractor = Extractor()
    try:
        result = LogScanner(policy).scan(
            extractor.prepare([compressed, archive, plain], cfg, policy)
        )
        assert [path.name for path in result.files] == [
            "2792_current.log", "2793_rotation.log", "2794_current.gz",
        ]
        assert not result.errors
    finally:
        extractor.cleanup()


@pytest.mark.parametrize("file_selection", [False, True])
def test_8155_direct_gzip_log_is_scanned(tmp_path, file_selection):
    path = tmp_path / "2250_rotation.gz"
    path.write_bytes(gzip.compress(b"2026-09-22 09:29:33.000 [INFO]: log\n"))
    cfg = _production_8155_config()
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    selected = [path] if file_selection else path
    sources = Extractor().prepare(selected, cfg, policy)
    files = LogScanner(policy).scan(sources).files
    assert files == [path]


def test_8155_selected_pack_rejects_unsafe_member_without_generic_fallback(tmp_path):
    pack = tmp_path / "qnxlogs" / "pack"
    pack.mkdir(parents=True)
    archive = pack / "2250_rotation.tar.gz"
    archive.write_bytes(_tar_bytes([("../../escape.log", b"unsafe\n")]))
    cfg = _production_8155_config()
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    extractor = Extractor()
    try:
        with pytest.raises(ExtractionError, match="没有有效的单个日志文件"):
            extractor.prepare(archive, cfg, policy)
        assert not (tmp_path / "escape.log").exists()
    finally:
        extractor.cleanup()


def test_expanded_qnxlogs_keeps_root_rotation_authoritative(tmp_path):
    root = _write_expanded_qnxlogs(
        tmp_path,
        files=[("362_current.log", b"root wins\n")],
        packs=[("362_archive.tar.gz", [("/sysinfo/qnxlogs/362_archive.log", b"pack loses\n")])],
    )
    cfg = _expanded_config()
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    extractor = Extractor()
    try:
        result = LogScanner(policy).scan(extractor.prepare(root, cfg, policy))
        assert [path.name for path in result.files] == ["362_current.log"]
        assert result.files[0].read_text() == "root wins\n"
    finally:
        extractor.cleanup()


@pytest.mark.parametrize("members", [
    [],
    [("/sysinfo/qnxlogs/363_a.log", b"a\n"), ("/sysinfo/qnxlogs/363_b.log", b"b\n")],
    [("../../escape.log", b"escape\n")],
])
def test_expanded_qnxlogs_rejects_invalid_pack_members(tmp_path, members):
    root = _write_expanded_qnxlogs(
        tmp_path,
        files=[("slog2info2.log", b"current\n")],
        packs=[("363_bad.tar.gz", members)],
    )
    cfg = _expanded_config()
    messages = []
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    extractor = Extractor(status=messages.append)
    try:
        result = LogScanner(policy).scan(extractor.prepare(root, cfg, policy))
        assert [path.name for path in result.files] == ["slog2info2.log"]
        assert any("363_bad.tar.gz" in message for message in messages)
        assert not (tmp_path / "escape.log").exists()
    finally:
        extractor.cleanup()


def test_packaged_qnxlogs_admits_nonempty_slog2info2_consistently(tmp_path):
    extractor, files = _logical_files(
        tmp_path / "selected",
        tmp_path,
        [("/sysinfo/qnxlogs/slog2info2.log", b"current two\n")],
        cfg=_production_8155_config(),
    )
    try:
        assert [path.name for path in files] == ["slog2info2.log"]
    finally:
        extractor.cleanup()


def test_declared_package_tar_rejects_traversal(tmp_path):
    selected = tmp_path / "selected"
    _write_qnxruninfo(selected, tmp_path, [("../../escape.log", b"escape\n")])
    cfg = _config()
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    extractor = Extractor()
    try:
        with pytest.raises(ExtractionError, match="路径越界"):
            extractor.prepare(selected, cfg, policy)
        assert not (tmp_path / "escape.log").exists()
    finally:
        extractor.cleanup()


def test_declared_package_tar_enforces_size_limit(tmp_path):
    selected = tmp_path / "selected"
    _write_qnxruninfo(
        selected,
        tmp_path,
        [("/sysinfo/qnxlogs/225_large.log", b"0123456789")],
    )
    cfg = _config(max_total_bytes=5)
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    extractor = Extractor()
    try:
        with pytest.raises(ExtractionError) as exc_info:
            extractor.prepare(selected, cfg, policy)
        assert "QNXLogPackage.tar.gz" in str(exc_info.value)
    finally:
        extractor.cleanup()


def test_expanded_logs_create_output_only_for_packs_to_extract(tmp_path):
    root = tmp_path / "qnxlogs"
    pack = root / "pack"
    pack.mkdir(parents=True)
    plain = root / "1_first.log"
    plain.write_bytes(b"first")
    config = _production_8155_config()
    extractor = Extractor()
    try:
        assert extractor.prepare(root, config) == [plain]
        assert not extractor.extracted_roots
        archive = pack / "2_second.tar.gz"
        archive.write_bytes(_tar_bytes([("2_second.log", b"second")]))
        first, second = extractor.prepare(root, config)
        assert first == plain and second.read_bytes() == b"second"
        output, = extractor.extracted_roots
        assert output.parent == pack and second.parent == output
    finally:
        extractor.cleanup()
    assert output == pack / "解压日志"
    assert second.is_file() and archive.is_file()


@pytest.mark.parametrize("suffix", [".zip", ".tar.gz", ".tgz", ".7z"])
def test_mixed_archive_preserves_all_members_without_expanding_non_qnx(tmp_path, suffix):
    import zipfile
    from archive_samples import write_7z

    archive = tmp_path / ("车辆日志.01" + suffix)
    members = [
        ("AndroidLogs/main.log", b"android"),
        ("logcat/1.txt.gz", gzip.compress(b"android log")),
        ("MCU/qnxlogs/slog2/inside.log", b"keep only"),
        ("logcat_first_line_time", b"timestamp"),
        ("MCU/QNXRunInfo.tar.gz", b"keep compressed"),
        ("outer/mCuRunInfo.tar.gz", b"mcu"),
        ("logs/12_MCU.log", b"mcu"),
        ("logs/logcat_01.txt", b"logcat"),
        ("安卓日志/main.log", b"android"),
        ("MCU/pack/1_log.tar.gz", b"mcu"),
        ("1_drive.log", b"qnx"),
    ]
    if suffix == ".zip":
        with zipfile.ZipFile(archive, "w") as z:
            for name, data in members:
                z.writestr(name, data)
    elif suffix == ".7z":
        write_7z(archive, members)
    else:
        archive.write_bytes(_tar_bytes(members))
    extractor = Extractor()
    directory = tmp_path / "车辆日志.01"
    sources = extractor.prepare(archive, {})
    assert sources == [directory]
    assert not LogScanner().scan(sources).files
    extractor.cleanup()
    assert (directory / "1_drive.log").read_bytes() == b"qnx"
    for name, data in members:
        assert (directory / name).read_bytes() == data
    assert not (directory / "logcat/1.txt").exists()
    assert not (directory / "MCU/QNXRunInfo").exists()
    assert not list(tmp_path.glob("dla_unpack_*"))


def test_nested_extraction_is_persistent_and_reusable(tmp_path):
    import zipfile

    pack = _tar_bytes([("2_test.log", b"rotation"), ("MCU/other.log", b"skip")])
    package = _tar_bytes([
        ("/sysinfo/qnxlogs/1_test.log", b"first"),
        ("/sysinfo/qnxlogs/pack/2_test.tar.gz", pack),
        ("/sysinfo/qnxlogs/3_android.log", b"skip"),
        ("/sysinfo/qnxlogs/slog2info2.log", b"current two"),
        ("/sysinfo/qnxlogs/slog2info1.log", b"current one"),
        ("/sysinfo/MCU/data.log", b"skip"),
    ])
    inner = _tar_bytes([
        ("var/qnxruninfo/qnxlog/QNXLogPackage.tar.gz", package),
        ("var/Android/other.log", b"skip"),
    ])
    archive = tmp_path / "ALLLog.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("QNXRunInfo.tar.gz", inner)
        z.writestr("MCU/log.txt", b"skip")
    cfg = _production_8155_config()
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    outer = tmp_path / "ALLLog"
    package_root = outer / "QNXRunInfo/var/qnxruninfo/qnxlog/QNXLogPackage"
    logs = package_root / "sysinfo/qnxlogs"
    expected = [logs / "1_test.log", logs / "pack/解压日志/2_test.log"]
    expected.extend([logs / "slog2info1.log", logs / "slog2info2.log"])
    for source in (archive, archive, outer, logs):
        extractor = Extractor()
        result = LogScanner(policy).scan(extractor.prepare(source, cfg, policy))
        extractor.cleanup()
        assert result.files == expected
        assert not result.duplicates
        assert [path.read_bytes() for path in expected] == [
            b"first", b"rotation", b"current one", b"current two",
        ]
        assert (outer / "MCU/log.txt").read_bytes() == b"skip"
        assert (outer / "QNXRunInfo/var/Android/other.log").is_file()
        assert (logs / "3_android.log").is_file()
        assert (logs / "pack/解压日志/附加文件/2_test.tar.gz/MCU/other.log").is_file()
        assert (package_root / "sysinfo/MCU/data.log").is_file()


@pytest.mark.parametrize("conflict", ["unmanaged", "edited", "archive"])
def test_conflicts_never_overwrite_existing_data(tmp_path, conflict):
    import zipfile

    archive = tmp_path / "case.zip"
    directory = tmp_path / "case"
    log = directory / "1_test.log"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(log.name, b"original")
    if conflict == "unmanaged":
        directory.mkdir()
        log.write_bytes(b"user")
    else:
        Extractor().prepare(archive, {})
        if conflict == "edited":
            log.write_bytes(b"modified by user")
        else:
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr(log.name, b"new archive")
    before = log.read_bytes()
    with pytest.raises(ExtractionError, match="同名"):
        Extractor().prepare(archive, {})
    assert log.read_bytes() == before


def test_rar_preserves_all_members(tmp_path):
    import struct
    import zlib

    # 构造不压缩的 RAR 4 样例，通过真实的 7-Zip 验证文件和子目录。
    def block(kind, flags, data):
        header = struct.pack("<BHH", kind, flags, len(data) + 7) + data
        return struct.pack("<H", zlib.crc32(header) & 0xffff) + header

    raw = b"Rar!\x1a\x07\x00" + block(0x73, 0, b"\0" * 6)
    for name, data in [(b"1_test.log", b"ok"), (b"MCU\\other.bin", b"keep")]:
        header = struct.pack("<IIBIIBBHI", len(data), len(data), 2, zlib.crc32(data),
                             0, 20, 0x30, len(name), 32)
        raw += block(0x74, 0x8000, header + name) + data
    raw += block(0x7b, 0x4000, b"")
    archive = tmp_path / "vehicle.rar"
    archive.write_bytes(raw)
    Extractor().prepare(archive, {})
    assert archive.read_bytes() == raw
    assert (tmp_path / "vehicle/1_test.log").read_bytes() == b"ok"
    assert (tmp_path / "vehicle/MCU/other.bin").read_bytes() == b"keep"


def test_upgrade_previous_partial_directory_keeps_files_and_restores_only_missing(tmp_path):
    import zipfile
    archive = tmp_path / "logs.zip"
    directory = tmp_path / "logs"
    directory.mkdir()
    original = directory / "1_drive.log"
    original.write_bytes(b"qnx")
    before = original.stat().st_mtime_ns
    compressed = gzip.compress(b"android")
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(original.name, original.read_bytes())
        z.writestr("logcat/main.txt.gz", compressed)
        z.writestr("MCU/dump.zip", b"opaque")
    marker = directory / ".dla_extracted.json"
    marker.write_text(json.dumps({
        "archive": [archive.name, *Extractor._file_stamp(archive)],
        "files": Extractor._inventory(directory),
    }), encoding="utf-8")
    for _ in range(2):
        assert Extractor().prepare(archive, {}) == [directory]
        assert original.stat().st_mtime_ns == before
        assert (directory / "logcat/main.txt.gz").read_bytes() == compressed
        assert (directory / "MCU/dump.zip").read_bytes() == b"opaque"
        assert not (directory / "logcat/main.txt").exists()
        assert json.loads(marker.read_text("utf-8"))["complete"]


def test_pack_shared_output_incremental_and_conflict_protection(tmp_path):
    pack = tmp_path / "qnxlogs/pack"
    pack.mkdir(parents=True)
    cfg = _production_8155_config()
    paths = []
    for seq in (1, 2):
        path = pack / f"{seq}_sample.tar.gz"
        path.write_bytes(_tar_bytes([(f"{seq}_sample.log", bytes([seq]))]))
        paths.append(path)
    output = pack / "解压日志"
    first, = Extractor().prepare(paths[0], cfg)
    assert first == output / "1_sample.log"
    stamp = first.stat().st_mtime_ns
    (pack.parent / "slog2info1.log").write_bytes(b"current")
    expected = [first, output / "2_sample.log"]
    for source in (pack, paths[::-1], pack, output):
        assert Extractor().prepare(source, cfg) == expected
        assert first.stat().st_mtime_ns == stamp
        assert [f.read_bytes() for f in expected] == [b"\x01", b"\x02"]
    assert [p for p in pack.iterdir() if p.is_dir()] == [output]
    assert all(path.is_file() for path in paths)
    first.write_bytes(b"edited")
    with pytest.raises(ExtractionError, match="有变化"):
        Extractor().prepare(pack, cfg)
    assert first.read_bytes() == b"edited"


def test_shared_pack_rejects_unmanaged_output(tmp_path):
    pack = tmp_path / "pack"
    output = pack / "解压日志"
    output.mkdir(parents=True)
    user_file = output / "1_test.log"
    user_file.write_bytes(b"user data")
    (pack / "1_test.tar.gz").write_bytes(_tar_bytes([("1_test.log", b"new")]))
    with pytest.raises(ExtractionError, match="未覆盖"):
        Extractor().prepare(pack, _production_8155_config())
    assert user_file.read_bytes() == b"user data"


@pytest.mark.parametrize("second", ["KGSL.65573", "kgsl.65573"])
def test_qnxruninfo_skips_duplicate_targets_and_continues(tmp_path, second):
    archive = tmp_path / "QNXRunInfo.tar.gz"
    data = _tar_bytes([
        ("var/qnxruninfo/slogger2/KGSL.65573", b"first"),
        ("var/qnxruninfo/slogger2/" + second, b"second is larger"),
        ("var/qnxruninfo/qnxlog/QNXLogPackage.tar.gz", _tar_bytes([
            ("/sysinfo/qnxlogs/slog2info2.log", b"current"),
        ])),
    ])
    archive.write_bytes(data)
    cfg = _production_8155_config()
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])
    messages = []
    extractor = Extractor(status=messages.append)
    try:
        result = LogScanner(policy).scan(extractor.prepare(archive, cfg, policy))
        assert [p.read_bytes() for p in result.files] == [b"current"]
        first = tmp_path / "QNXRunInfo/var/qnxruninfo/slogger2/KGSL.65573"
        assert first.read_bytes() == b"first"
        assert any("跳过" in m and second in m for m in messages)
        assert archive.read_bytes() == data
    finally:
        extractor.cleanup()


def test_duplicate_targets_do_not_bypass_limits(tmp_path):
    archive = tmp_path / "logs.tar.gz"
    archive.write_bytes(_tar_bytes([("1.log", b"one"), ("1.log", b"two")]))
    with pytest.raises(ExtractionError, match="数量超过限制"):
        Extractor()._unpack(archive, max_members=1, max_total_bytes=100, max_member_bytes=100)
    assert not (tmp_path / "logs").exists()
