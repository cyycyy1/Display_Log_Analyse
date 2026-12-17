from pathlib import Path
from core.extractor import Extractor, ExtractionError
from core.log_source_policy import LogSourcePolicy
from config.project_profile import ProjectProfile
from config.config_loader import ConfigLoader
import zipfile


def write(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(path.name, encoding="utf-8")


def test_custom_profile_does_not_discover_chery_roots(tmp_path):
    for rel in ("vendor/runtime", "vendor/history", "slog2", "qnxlogs/slog2"):
        write(tmp_path / rel / "x.log")
    cfg = {"log_sources": {"archive_paths": ["vendor/runtime", "vendor/history"], "directory_rules": [{"extension": ".log", "directory": "vendor"}], "ignored_extensions": []}}
    policy = LogSourcePolicy.from_log_sources(ProjectProfile.from_config(cfg).log_sources)
    roots = Extractor().prepare(tmp_path, cfg, policy)
    assert [p.relative_to(tmp_path).as_posix() for p in roots] == ["vendor/runtime", "vendor/history"]


def test_explicit_empty_and_missing_archive_paths(tmp_path):
    write(tmp_path / "slog2" / "x.log")
    assert LogSourcePolicy.from_log_sources({"directory_rules": []}).resolve_log_roots(tmp_path)
    with __import__("pytest").raises(ExtractionError):
        Extractor().prepare(tmp_path, {}, LogSourcePolicy.from_log_sources({"archive_paths": [], "directory_rules": []}))
    assert LogSourcePolicy.from_log_sources({}).resolve_log_roots(tmp_path)


def test_policy_rejects_escape_and_deduplicates(tmp_path):
    policy = LogSourcePolicy.from_log_sources({"archive_paths": ["a/../slog2", "slog2", "../../outside"]})
    write(tmp_path / "slog2" / "x.log")
    roots = policy.resolve_log_roots(tmp_path)
    assert [p.name for p in roots] == ["slog2"]
    assert all(tmp_path.resolve() in p.parents for p in roots)


def test_outer_archive_uses_one_wrapper_but_directory_input_stays_exact(tmp_path):
    package = tmp_path / "payload" / "arbitrary-wrapper"
    write(package / "vendor" / "runtime" / "app.log")
    archive = tmp_path / "package.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for path in package.rglob("*"):
            if path.is_file():
                z.write(path, path.relative_to(tmp_path / "payload"))
    cfg = {
        "extract": {"temp_root_name": "outer"},
        "log_sources": {
            "archive_paths": ["vendor/runtime"],
            "directory_rules": [{"extension": ".log", "directory": "vendor/runtime"}],
        },
    }
    policy = LogSourcePolicy.from_log_sources(cfg["log_sources"])

    extractor = Extractor()
    roots = extractor.prepare(archive, cfg, policy)
    assert len(roots) == 1
    assert roots[0].as_posix().endswith("/arbitrary-wrapper/vendor/runtime")
    assert roots[0].parent.parent.parent == extractor.extracted_roots[0]
    assert extractor.extracted_roots[0].parent == archive.parent
    extractor.cleanup()
    with __import__("pytest").raises(ExtractionError):
        Extractor().prepare(tmp_path / "payload", cfg, policy)
