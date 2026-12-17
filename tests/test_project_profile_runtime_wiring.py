from pathlib import Path
from types import SimpleNamespace

from config.config_loader import ConfigLoader
from config.project_profile import ProjectProfile
from core.task import AnalyzeTask
from ui.main_window import MainWindow


ROOT = Path(__file__).resolve().parents[1]
CHERY_CONFIG = ROOT / "config" / "chery_icc2_8155.json"


def test_analyze_task_accepts_project_profile_and_exposes_legacy_config():
    profile = ConfigLoader().load_profile(CHERY_CONFIG)
    task = AnalyzeTask("unused", profile)

    assert task.profile is profile
    assert task.config == profile.to_legacy_dict()
    assert isinstance(task.config, dict)


def test_analyze_task_keeps_legacy_dict_callers_compatible():
    legacy = ConfigLoader().validate(ConfigLoader().load(CHERY_CONFIG))
    task = AnalyzeTask("unused", legacy)

    assert task.config is legacy
    assert task.profile.host_id == "chery_icc2_8155"


def test_analyze_task_profile_isolated_from_legacy_source_mutation():
    legacy = ConfigLoader().validate(ConfigLoader().load(CHERY_CONFIG))
    task = AnalyzeTask("unused", legacy)
    legacy["host"]["id"] = "changed_after_task_creation"

    assert task.profile.host_id == "chery_icc2_8155"


def test_main_window_profile_application_and_switch_are_atomic():
    target = SimpleNamespace(current_profile=None, config=None)
    profile_a = ProjectProfile.from_config(
        {"host": {"id": "host_a"}, "protocols": {"touch": "touch_a"}}
    )
    profile_b = ProjectProfile.from_config(
        {"host": {"id": "host_b"}, "protocols": {"touch": "touch_b"}}
    )

    MainWindow._apply_profile(target, profile_a)
    assert target.current_profile is profile_a
    assert target.config == profile_a.to_legacy_dict()

    MainWindow._apply_profile(target, profile_b)
    assert target.current_profile is profile_b
    assert target.config == profile_b.to_legacy_dict()
    assert target.config["host"]["id"] == "host_b"


def test_touch_protocol_prefers_profile_protocol_not_host_identity():
    target = SimpleNamespace(
        current_profile=ProjectProfile.from_config(
            {"host": {"id": "chery_icc2_8155"}, "protocols": {"touch": "desay8155"}}
        ),
        config={"protocols": {"touch": "wrong_legacy_value"}},
    )

    assert MainWindow._touch_protocol_id(target, "中控") == "desay8155"
    assert MainWindow._touch_protocol_id(target, "中控") != target.current_profile.host_id


def test_task_config_does_not_mutate_profile():
    profile = ConfigLoader().load_profile(CHERY_CONFIG)
    task = AnalyzeTask("unused", profile)
    task.config["_time_filtered"] = True
    assert "_time_filtered" not in profile.to_legacy_dict()


def test_project_profile_dependency_does_not_leak_into_forbidden_core():
    forbidden = [
        ROOT / "core" / "analyzer.py",
        ROOT / "core" / "extractor.py",
        ROOT / "core" / "scanner.py",
        ROOT / "services" / "touch_event_extractor.py",
    ]

    for path in forbidden:
        source = path.read_text(encoding="utf-8")
        assert "ProjectProfile" not in source, path
        assert "config.project_profile" not in source, path
