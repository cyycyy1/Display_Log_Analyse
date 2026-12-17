from pathlib import Path

from core.log_source_policy import LogSourcePolicy
from core.scanner import LogScanner
from config.project_profile import ProjectProfile
from core.task import AnalyzeTask


def test_legacy_and_chery_policy_select_same_files(tmp_path):
    cfg = {"directory_rules": [
        {"extension": ".log", "directory": "slog2"},
        {"extension": ".gz", "directory": "slog2/pack"},
        {"extension": "", "directory": "slog2/pack"},
    ], "ignored_extensions": [".txt"]}
    paths = ["slog2/a.log", "slog2/a.gz", "slog2/pack/b.log", "slog2/pack/b.gz", "slog2/pack/noext", "other/x.txt"]
    for rel in paths:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(rel, encoding="utf-8")
    assert [p.relative_to(tmp_path).as_posix() for p in LogScanner(LogSourcePolicy.legacy_default()).scan([tmp_path]).files] == ["slog2/a.log", "slog2/pack/b.gz", "slog2/pack/noext"]
    assert [p.relative_to(tmp_path).as_posix() for p in LogScanner(LogSourcePolicy.from_log_sources(cfg)).scan([tmp_path]).files] == ["slog2/a.log", "slog2/pack/b.gz", "slog2/pack/noext"]


def test_custom_policy_and_ignored_precedence(tmp_path):
    policy = LogSourcePolicy.from_log_sources({"directory_rules": [
        {"extension": ".txt", "directory": "runtime/touch"},
        {"extension": ".bin", "directory": "archive/raw"},
        {"extension": "", "directory": "archive/raw"},
    ], "ignored_extensions": [".log", ".txt"]})
    for rel in ("runtime/touch/a.txt", "runtime/touch/a.log", "archive/raw/b.bin", "archive/raw/no_extension", "slog2/chery.log", "random/x.txt"):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(rel, encoding="utf-8")
    assert {p.relative_to(tmp_path).as_posix() for p in LogScanner(policy).scan([tmp_path]).files} == {"archive/raw/b.bin", "archive/raw/no_extension"}
    assert not policy.accept_direct_file(tmp_path / "runtime/touch/a.txt")


def test_policy_normalizes_windows_paths_and_direct_files():
    policy = LogSourcePolicy.from_log_sources({"directory_rules": [{"extension": ".LOG", "directory": "slog2/pack"}, {"extension": "", "directory": "slog2/pack"}]})
    assert policy.accept_directory_file(r"C:\tmp\slog2\pack\a.LOG")
    assert policy.accept_directory_file("/tmp/slog2/pack/no_extension")
    assert policy.accept_direct_file(Path("a.LOG"))
    assert policy.accept_direct_file(Path("no_extension"))


def test_profile_direct_file_accepts_arbitrary_supported_basename():
    profile = ProjectProfile.from_config({
        "host": {"id": "bitech"},
        "log_sources": {
            "directory_rules": [{"extension": ".log", "directory": "logs"}],
            "file_patterns": ["app.log", "app-*.log.gz"],
            "ignored_extensions": [".txt"],
        },
    })
    policy = LogSourcePolicy.from_log_sources(profile.log_sources)

    assert policy.accept_direct_file("bitech_raw_single.log")
    assert policy.accept_direct_file("customer_capture_20260823.log")
    assert policy.accept_direct_file("app.log")
    assert not policy.accept_direct_file("capture.txt")
    assert not policy.accept_direct_file("capture.bin")


def test_profile_directory_discovery_keeps_package_filename_patterns(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    for name in ("app.log", "unrelated.log", "app-2026-08-23.log.gz"):
        path = logs / name
        if path.suffix == ".gz":
            import gzip
            with gzip.open(path, "wt", encoding="utf-8") as fp:
                fp.write(name)
        else:
            path.write_text(name, encoding="utf-8")

    policy = LogSourcePolicy.from_log_sources({
        "directory_rules": [{"extension": ".log", "directory": "logs"},
                             {"extension": ".gz", "directory": "logs"}],
        "file_patterns": ["app.log", "app-*.log.gz"],
        "ignored_extensions": [".txt"],
    })
    result = LogScanner(policy).scan([tmp_path])

    assert [path.name for path in result.files] == [
        "app-2026-08-23.log.gz", "app.log"
    ]


def test_wrapper_resolution_is_opt_in_exact_first_and_component_safe(tmp_path):
    policy = LogSourcePolicy.from_log_sources({
        "archive_paths": ["vendor/runtime"],
        "directory_rules": [{"extension": ".log", "directory": "vendor/runtime"}],
    })
    wrapped = tmp_path / "arbitrary-package" / "vendor" / "runtime"
    wrapped.mkdir(parents=True)
    (tmp_path / "other" / "random" / "logs").mkdir(parents=True)
    (tmp_path / "other" / "notvendor" / "runtime").mkdir(parents=True)

    assert policy.resolve_log_roots(tmp_path) == ()
    assert policy.resolve_log_roots(tmp_path, allow_immediate_wrappers=True) == (
        wrapped.resolve(),
    )

    exact = tmp_path / "vendor" / "runtime"
    exact.mkdir(parents=True)
    assert policy.resolve_log_roots(tmp_path, allow_immediate_wrappers=True) == (
        exact.resolve(),
    )


def test_multiple_valid_wrappers_are_returned_deterministically(tmp_path):
    policy = LogSourcePolicy.from_log_sources({"archive_paths": ["vendor/runtime"]})
    second = tmp_path / "z-package" / "vendor" / "runtime"
    first = tmp_path / "A-package" / "vendor" / "runtime"
    second.mkdir(parents=True)
    first.mkdir(parents=True)

    assert policy.resolve_log_roots(tmp_path, allow_immediate_wrappers=True) == (
        first.resolve(), second.resolve()
    )


def test_wrapper_resolution_requires_directory_and_rejects_parent_components(tmp_path):
    wrapper = tmp_path / "package"
    wrapper.mkdir()
    (wrapper / "vendor").write_text("not a directory", encoding="utf-8")
    unsafe = LogSourcePolicy.from_log_sources({"archive_paths": ["../outside"]})
    file_policy = LogSourcePolicy.from_log_sources({"archive_paths": ["vendor"]})

    assert unsafe.resolve_log_roots(tmp_path, allow_immediate_wrappers=True) == ()
    assert file_policy.resolve_log_roots(tmp_path, allow_immediate_wrappers=True) == ()


def test_recursive_archive_paths_finds_target_at_unpredictable_depth(tmp_path):
    # 相同日志目录外层可能包含层数和名称均不固定的包装目录。
    policy = LogSourcePolicy.from_log_sources({
        "recursive_archive_paths": ["qlog/dltlogs"],
    })
    shallow = tmp_path / "ALLLog_x" / "qlog" / "dltlogs"
    shallow.mkdir(parents=True)

    assert policy.resolve_log_roots(tmp_path) == (shallow.resolve(),)


def test_recursive_archive_paths_ignores_unrelated_sibling_trees(tmp_path):
    policy = LogSourcePolicy.from_log_sources({
        "recursive_archive_paths": ["qlog/dltlogs"],
    })
    deep = tmp_path / "QNXLog_x" / "SERIAL123" / "qlog" / "dltlogs"
    deep.mkdir(parents=True)
    (tmp_path / "ANDROIDLog_x" / "somewhere").mkdir(parents=True)
    (tmp_path / "ICLog_x" / "qlog_other" / "not_dltlogs").mkdir(parents=True)

    assert policy.resolve_log_roots(tmp_path) == (deep.resolve(),)


def test_recursive_archive_paths_does_not_descend_into_a_matched_directory(tmp_path):
    # 命中目标目录后停止向下搜索，避免遍历其全部子目录。
    outer = tmp_path / "qlog" / "dltlogs"
    (outer / "qlog" / "dltlogs").mkdir(parents=True)
    policy = LogSourcePolicy.from_log_sources({
        "recursive_archive_paths": ["qlog/dltlogs"],
    })

    assert policy.resolve_log_roots(tmp_path) == (outer.resolve(),)


def test_exact_and_recursive_archive_paths_combine_without_duplicates(tmp_path):
    policy = LogSourcePolicy.from_log_sources({
        "archive_paths": ["qlog/dltlogs"],
        "recursive_archive_paths": ["qlog/dltlogs"],
    })
    exact = tmp_path / "qlog" / "dltlogs"
    exact.mkdir(parents=True)

    # 两项规则命中同一目录时只保留一份。
    assert policy.resolve_log_roots(tmp_path) == (exact.resolve(),)


def test_recursive_archive_paths_is_a_no_op_when_not_configured(tmp_path):
    # 配置中没有指定路径后缀时，保持原有目录查找行为。
    policy = LogSourcePolicy.from_log_sources({"archive_paths": ["slog2"]})
    (tmp_path / "slog2").mkdir()
    (tmp_path / "unrelated" / "qlog" / "dltlogs").mkdir(parents=True)

    assert policy.resolve_log_roots(tmp_path) == ((tmp_path / "slog2").resolve(),)


def test_profile_and_legacy_task_policy_sources():
    custom = {"host": {"id": "oem"}, "log_sources": {"directory_rules": [{"extension": ".bin", "directory": "raw"}]}}
    profile_task = AnalyzeTask("unused", ProjectProfile.from_config(custom))
    legacy_task = AnalyzeTask("unused", custom)
    assert profile_task.log_source_policy.accept_directory_file("/root/raw/a.bin")
    assert not legacy_task.log_source_policy.accept_directory_file("/root/raw/a.bin")
