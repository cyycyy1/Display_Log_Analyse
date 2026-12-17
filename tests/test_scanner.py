import bz2
import gzip
from pathlib import Path

import core.scanner as scanner_module
from core.scanner import LogScanner
from core.log_source_policy import LogSourcePolicy


def _bz2_txt_policy(directory="logs"):
    # 构造允许 .bz2 和 .txt 两种扩展名的日志来源配置。
    return LogSourcePolicy.from_log_sources({
        "directory_rules": [
            {"extension": ".bz2", "directory": directory},
            {"extension": ".txt", "directory": directory},
        ],
        "ignored_extensions": [],
    })


def test_scanner(tmp_path):
    slog2 = tmp_path / "slog2"
    slog2.mkdir()
    (slog2 / "a.log").write_text("x", encoding="utf-8")
    r = LogScanner().scan([tmp_path])
    assert len(r.files) == 1


def test_scanner_excludes_legacy_qnxruninfo_temp_tree(tmp_path):
    good = tmp_path / "qnxlogs" / "slog2" / "good.log"
    stale = tmp_path / "temp_unzip_QNXRunInfo_extract" / "var" / "qnxlogs" / "slog2" / "stale.log"
    good.parent.mkdir(parents=True)
    stale.parent.mkdir(parents=True)
    good.write_text("good", encoding="utf-8")
    stale.write_text("stale", encoding="utf-8")

    result = LogScanner().scan([tmp_path])

    assert result.files == [good]


def test_scanner_accepts_single_log_file(tmp_path):
    log = tmp_path / "a.log"
    log.write_text("x", encoding="utf-8")
    r = LogScanner().scan([log])
    assert r.files == [log]


def test_scanner_deduplicates_overlapping_roots(tmp_path):
    log = tmp_path / "slog2" / "a.log"
    log.parent.mkdir()
    log.write_text("x", encoding="utf-8")

    r = LogScanner().scan([tmp_path, log.parent])

    assert len(r.files) == 1
    assert r.types["log"] == 1


def test_scanner_accepts_only_supported_direct_files(tmp_path):
    # 各文件使用不同内容，避免去重干扰文件类型筛选的验证。
    (tmp_path / "a.log").write_text("log payload", encoding="utf-8")
    (tmp_path / "b.txt").write_text("txt payload", encoding="utf-8")
    (tmp_path / "c.gz").write_text("gz payload", encoding="utf-8")
    (tmp_path / "d.bz2").write_text("bz2 payload", encoding="utf-8")

    r = LogScanner().scan([tmp_path / "a.log", tmp_path / "b.txt", tmp_path / "c.gz", tmp_path / "d.bz2"])
    # 默认规则接受直接选择的 .log、.gz 和无扩展名日志，排除 .txt 和 .bz2。
    assert {p.name for p in r.files} == {"a.log", "c.gz"}


def test_scanner_sorts_files_by_sequence_number_not_timestamp(tmp_path):
    root = tmp_path / "slog2"
    pack = root / "pack"
    pack.mkdir(parents=True)
    names = [
        "52_2026-07-20-10-42-08.gz",
        "9_2026-07-22-16-25-17.gz",
        "20_9999-99-99-99-99-99.log",
        "no_sequence.txt",
    ]
    for name in names:
        target = pack if name.endswith(".gz") else root
        (target / name).write_text(name, encoding="utf-8")

    result = LogScanner().scan([root])

    # 目录扫描会排除 .txt，只验证符合筛选条件的文件顺序。
    assert [p.name for p in result.files] == [
        "9_2026-07-22-16-25-17.gz",
        "20_9999-99-99-99-99-99.log",
        "52_2026-07-20-10-42-08.gz",
    ]


def test_scanner_sequence_number_handles_large_numbers(tmp_path):
    root = tmp_path / "slog2"
    pack = root / "pack"
    pack.mkdir(parents=True)
    for name in (
        "100_2026-01-01-00-00-00.gz",
        "2_9999-12-31-23-59-59.gz",
        "11_invalid-time.log",
    ):
        target = pack if name.endswith(".gz") else root
        (target / name).write_text(name, encoding="utf-8")

    result = LogScanner().scan([root])
    assert [p.name for p in result.files] == [
        "2_9999-12-31-23-59-59.gz",
        "11_invalid-time.log",
        "100_2026-01-01-00-00-00.gz",
    ]



def test_scanner_same_sequence_uses_filename_as_tiebreaker(tmp_path):
    root = tmp_path / "slog2"
    pack = root / "pack"
    pack.mkdir(parents=True)
    for name in (
        "52_b.gz",
        "52_a.gz",
    ):
        (pack / name).write_text(name, encoding="utf-8")

    result = LogScanner().scan([root])
    assert [p.name for p in result.files] == sorted([
        "52_b.gz",
        "52_a.gz",
    ])


def test_scanner_falls_back_to_embedded_timestamp_when_no_sequence_number(tmp_path):
    # 轮转文件名开头的数字可能重复，配置允许按文件名中的时间排序。
    from core.log_source_policy import LogSourcePolicy

    root = tmp_path / "kernel"
    root.mkdir(parents=True)
    names = [
        "kernel_15_62107792_VIN_2026-06-05-10-14-57.zip",
        "kernel_9_4586243_VIN_2026-06-04-09-53-30.zip",
        "kernel_12_7890752_VIN_2026-06-04-13-20-16.zip",
        "kernel_12_84829_VIN_2026-06-04-11-10-10.zip",
    ]
    for name in names:
        (root / name).write_text(name, encoding="utf-8")

    policy = LogSourcePolicy.from_log_sources({
        "directory_rules": [{"extension": ".zip", "directory": "kernel"}],
        "file_sort_timestamp_pattern": r"(\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2})",
    })
    result = LogScanner(policy).scan([root])
    assert [p.name for p in result.files] == [
        "kernel_9_4586243_VIN_2026-06-04-09-53-30.zip",
        "kernel_12_84829_VIN_2026-06-04-11-10-10.zip",
        "kernel_12_7890752_VIN_2026-06-04-13-20-16.zip",
        "kernel_15_62107792_VIN_2026-06-05-10-14-57.zip",
    ]


def test_scanner_leading_sequence_number_still_wins_over_timestamp_pattern(tmp_path):
    # 配置时间排序规则后，带有数字序号的文件仍优先按序号排列。
    from core.log_source_policy import LogSourcePolicy

    root = tmp_path / "slog2"
    pack = root / "pack"
    pack.mkdir(parents=True)
    names = [
        "52_2026-01-01-00-00-00.gz",
        "9_2026-12-31-00-00-00.gz",
    ]
    for name in names:
        (pack / name).write_text(name, encoding="utf-8")

    policy = LogSourcePolicy.from_log_sources({
        "file_sort_timestamp_pattern": r"(\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2})",
    })
    result = LogScanner(policy).scan([root])
    assert [p.name for p in result.files] == [
        "9_2026-12-31-00-00-00.gz",
        "52_2026-01-01-00-00-00.gz",
    ]


def test_scanner_no_sequence_and_no_timestamp_match_falls_back_to_filename(tmp_path):
    # 没有序号且无法匹配时间格式的文件应使用备用排序规则。
    from core.log_source_policy import LogSourcePolicy

    root = tmp_path / "kernel"
    root.mkdir(parents=True)
    names = ["cache.log", "kernel_9_1_VIN_2026-06-04-09-53-30.zip"]
    for name in names:
        (root / name).write_text(name, encoding="utf-8")

    policy = LogSourcePolicy.from_log_sources({
        "directory_rules": [
            {"extension": ".log", "directory": "kernel"},
            {"extension": ".zip", "directory": "kernel"},
        ],
        "file_sort_timestamp_pattern": r"(\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2})",
    })
    result = LogScanner(policy).scan([root])
    # cache.log 缺少序号和时间，应排在可确定顺序的文件后面。
    assert [p.name for p in result.files] == [
        "kernel_9_1_VIN_2026-06-04-09-53-30.zip",
        "cache.log",
    ]


def test_scanner_rejects_extensionless_files_under_arbitrary_directory_scan(tmp_path):
    # 目录扫描时只有符合命名规则的无扩展名日志才会被接收。
    log = tmp_path / "52_2026-07-20-10-42-08"
    log.write_text("root extensionless", encoding="utf-8")
    (tmp_path / "README.md").write_text("not a log", encoding="utf-8")
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "inner_no_ext").write_text("not scanned as log", encoding="utf-8")
    (nested / "inner.log").write_text("not in slog2", encoding="utf-8")

    result = LogScanner().scan([tmp_path])

    assert result.files == []


def test_scanner_directory_gz_only_from_slog2_pack(tmp_path):
    slog2 = tmp_path / "slog2"
    pack = slog2 / "pack"
    other = tmp_path / "other"
    pack.mkdir(parents=True)
    other.mkdir()
    (pack / "1_a.gz").write_text("x", encoding="utf-8")
    (slog2 / "2_b.gz").write_text("x", encoding="utf-8")
    (other / "3_c.gz").write_text("x", encoding="utf-8")

    result = LogScanner().scan([tmp_path])
    assert {p.name for p in result.files} == {"1_a.gz"}


def test_scanner_directory_log_only_from_slog2(tmp_path):
    slog2 = tmp_path / "slog2"
    pack = slog2 / "pack"
    other = tmp_path / "other"
    pack.mkdir(parents=True)
    other.mkdir()
    (slog2 / "1_a.log").write_text("x", encoding="utf-8")
    (pack / "2_b.log").write_text("x", encoding="utf-8")
    (other / "3_c.log").write_text("x", encoding="utf-8")

    result = LogScanner().scan([tmp_path])
    assert {p.name for p in result.files} == {"1_a.log"}


def test_scanner_direct_file_selection_deduplicates_identical_gz_and_log(tmp_path):
    # 用户可能同时提供压缩日志和对应的解压副本。
    gz = tmp_path / "anywhere.gz"
    log = tmp_path / "anywhere.log"
    gz.write_text("same payload", encoding="utf-8")
    log.write_text("same payload", encoding="utf-8")
    result = LogScanner().scan([gz, log])
    assert result.files == [gz]
    assert len(result.duplicates) == 1
    assert result.duplicates[0]["path"] == log
    assert result.duplicates[0]["duplicate_of"] == gz


def test_scanner_deduplicates_identical_file_content_by_sha256(tmp_path):
    a = tmp_path / "a.log"
    b = tmp_path / "b.log"
    a.write_bytes(b"same log content\n")
    b.write_bytes(b"same log content\n")
    result = LogScanner().scan([a, b])
    assert result.files == [a]
    assert len(result.duplicates) == 1
    assert result.duplicates[0]["path"] == b
    assert result.duplicates[0]["duplicate_of"] == a
    assert len(result.duplicates[0]["sha256"]) == 64


def test_scanner_keeps_different_content_even_with_same_name(tmp_path):
    d1 = tmp_path / "one"
    d2 = tmp_path / "two"
    d1.mkdir(); d2.mkdir()
    a = d1 / "1.log"
    b = d2 / "1.log"
    a.write_bytes(b"content-a\n")
    b.write_bytes(b"content-b\n")
    result = LogScanner().scan([a, b])
    assert len(result.files) == 2
    assert result.duplicates == []


def test_scanner_skips_sha_for_unique_file_sizes(tmp_path, monkeypatch):
    files = [tmp_path / f"{index}.log" for index in range(3)]
    for index, path in enumerate(files, start=1):
        path.write_bytes(bytes([index]) * index)

    sha_calls = 0
    real_sha256 = scanner_module.hashlib.sha256

    def counting_sha256(*args, **kwargs):
        nonlocal sha_calls
        sha_calls += 1
        return real_sha256(*args, **kwargs)

    monkeypatch.setattr(scanner_module.hashlib, "sha256", counting_sha256)
    result = LogScanner().scan(files)

    assert result.files == files
    assert result.duplicates == []
    assert sha_calls == 0


def test_scanner_same_size_different_content_keeps_all_files(tmp_path):
    first = tmp_path / "1.log"
    second = tmp_path / "2.log"
    first.write_bytes(b"first")
    second.write_bytes(b"other")

    result = LogScanner().scan([first, second])

    assert result.files == [first, second]
    assert result.duplicates == []


def test_scanner_mixed_size_groups_keep_original_order(tmp_path):
    unique = tmp_path / "1.log"
    duplicate = tmp_path / "2.log"
    duplicate_copy = tmp_path / "3.log"
    same_size_different = tmp_path / "4.log"
    unique.write_bytes(b"unique-size")
    duplicate.write_bytes(b"same")
    duplicate_copy.write_bytes(b"same")
    same_size_different.write_bytes(b"diff")

    result = LogScanner().scan([unique, duplicate, duplicate_copy, same_size_different])

    assert result.files == [unique, duplicate, same_size_different]
    assert [item["path"] for item in result.duplicates] == [duplicate_copy]
    assert result.duplicates[0]["duplicate_of"] == duplicate


def test_scanner_deduplicates_identical_content_across_roots(tmp_path):
    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    first_root.mkdir()
    second_root.mkdir()
    first = first_root / "1.log"
    second = second_root / "2.log"
    first.write_bytes(b"same across roots")
    second.write_bytes(b"same across roots")

    result = LogScanner().scan([first, second])

    assert result.files == [first]
    assert result.duplicates[0]["path"] == second
    assert result.duplicates[0]["duplicate_of"] == first


def test_scanner_gz_dedup_uses_raw_compressed_bytes(tmp_path):
    first = tmp_path / "1.gz"
    second = tmp_path / "2.gz"
    first.write_bytes(gzip.compress(b"same text", mtime=0))
    second.write_bytes(gzip.compress(b"same text", mtime=1))

    result = LogScanner().scan([first, second])

    assert result.files == [first, second]
    assert result.duplicates == []


def test_scanner_deduplicates_a_manually_decompressed_bz2_twin(tmp_path):
    # 模拟同一目录同时存在 .txt.bz2 轮转日志及手动解压后的文本。
    logs = tmp_path / "logs"
    logs.mkdir()
    payload = b"same touch report content\n"
    compressed = logs / "slog2_000005_x.txt.bz2"
    plain = logs / "slog2_000005_x.txt"
    compressed.write_bytes(bz2.compress(payload))
    plain.write_bytes(payload)

    result = LogScanner(policy=_bz2_txt_policy()).scan([tmp_path])

    assert len(result.files) == 1
    assert len(result.duplicates) == 1
    assert result.duplicates[0]["reason"] == "decompressed-content-match"
    pair = {result.duplicates[0]["path"], result.duplicates[0]["duplicate_of"]}
    assert pair == {compressed, plain}


def test_scanner_deduplicates_a_manually_decompressed_gz_twin_without_extension(tmp_path):
    # 奇瑞日志在 pack 目录原地解压 .gz 后会留下无扩展名文件。
    pack = tmp_path / "slog2" / "pack"
    pack.mkdir(parents=True)
    payload = b"same rotation content\n"
    compressed = pack / "9_2026-07-20-16-25-17.gz"
    plain = pack / "9_2026-07-20-16-25-17"
    compressed.write_bytes(gzip.compress(payload, mtime=0))
    plain.write_bytes(payload)

    result = LogScanner().scan([tmp_path])

    assert len(result.files) == 1
    assert len(result.duplicates) == 1
    assert result.duplicates[0]["reason"] == "decompressed-content-match"
    pair = {result.duplicates[0]["path"], result.duplicates[0]["duplicate_of"]}
    assert pair == {compressed, plain}


def test_scanner_keeps_compressed_and_plain_files_with_different_content(tmp_path):
    # 同名压缩文件和普通文件的内容可能不同，不能只按名称去重。
    logs = tmp_path / "logs"
    logs.mkdir()
    compressed = logs / "a.txt.bz2"
    plain = logs / "a.txt"
    compressed.write_bytes(bz2.compress(b"new content\n"))
    plain.write_bytes(b"old content\n")

    result = LogScanner(policy=_bz2_txt_policy()).scan([tmp_path])

    assert len(result.files) == 2
    assert result.duplicates == []


def test_scanner_does_not_cross_directories_for_decompressed_dedup(tmp_path):
    # 保留同名但实际内容不同的压缩文件及普通文件。
    dir1 = tmp_path / "one" / "logs"
    dir2 = tmp_path / "two" / "logs"
    dir1.mkdir(parents=True)
    dir2.mkdir(parents=True)
    payload = b"same content across directories\n"
    (dir1 / "a.txt.bz2").write_bytes(bz2.compress(payload))
    (dir2 / "a.txt").write_bytes(payload)

    result = LogScanner(policy=_bz2_txt_policy()).scan([tmp_path])

    assert len(result.files) == 2
    assert result.duplicates == []


def test_scanner_skips_decompression_when_no_plain_twin_exists(tmp_path, monkeypatch):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "a.txt.bz2").write_bytes(bz2.compress(b"payload\n"))
    (logs / "b.txt.bz2").write_bytes(bz2.compress(b"different\n"))

    calls = []
    real_open = scanner_module.open_log_binary

    def counting_open(path):
        calls.append(path)
        return real_open(path)

    monkeypatch.setattr(scanner_module, "open_log_binary", counting_open)
    result = LogScanner(policy=_bz2_txt_policy()).scan([tmp_path])

    assert len(result.files) == 2
    assert result.duplicates == []
    assert calls == []


def test_scanner_stat_failure_falls_back_to_sha_dedup(tmp_path, monkeypatch):
    target = tmp_path / "slog2" / "1.log"
    target.parent.mkdir()
    target.write_bytes(b"stat failure fallback")
    real_stat = Path.stat
    target_stat_calls = 0

    def fail_target_prepass_stat(path, *args, **kwargs):
        nonlocal target_stat_calls
        if path == target:
            target_stat_calls += 1
            if target_stat_calls == 3:
                raise OSError("simulated pre-pass stat failure")
        return real_stat(path, *args, **kwargs)

    sha_calls = 0
    real_sha256 = scanner_module.hashlib.sha256

    def counting_sha256(*args, **kwargs):
        nonlocal sha_calls
        sha_calls += 1
        return real_sha256(*args, **kwargs)

    monkeypatch.setattr(Path, "stat", fail_target_prepass_stat)
    monkeypatch.setattr(scanner_module.hashlib, "sha256", counting_sha256)

    result = LogScanner().scan([tmp_path])

    assert result.files == [target]
    assert result.duplicates == []
    assert result.errors == []
    assert sha_calls == 1

