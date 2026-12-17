from copy import deepcopy
import json
from pathlib import Path

import pytest

from config.config_loader import ConfigLoader
from config.project_profile import ProjectProfile


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CHERY_CONFIG_PATH = PROJECT_ROOT / "config" / "chery_icc2_8155.json"


def test_load_current_chery_project_profile():
    loader = ConfigLoader()
    legacy = loader.load(CHERY_CONFIG_PATH)
    profile = loader.load_profile(CHERY_CONFIG_PATH)

    assert profile.version == "2.4"
    assert profile.host_id == "chery_icc2_8155"
    assert profile.display_name == "Chery 8155"
    assert profile.touch_protocol_id == "desay8155"
    assert dict(profile.device_mapping) == legacy["device_mapping"]
    assert dict(profile.extract) == legacy["extract"]
    assert profile.to_legacy_dict()["log_filters"] == legacy["log_filters"]


def test_profile_legacy_dict_is_exactly_equivalent_to_current_loader():
    loader = ConfigLoader()
    legacy = loader.load(CHERY_CONFIG_PATH)
    profile = loader.load_profile(CHERY_CONFIG_PATH)

    assert profile.to_legacy_dict() == legacy


def test_profile_preserves_unknown_future_fields():
    raw = {
        "version": "future",
        "host": {"id": "future_host"},
        "some_future_field": {"abc": [1, 2, {"three": 3}]},
    }

    profile = ProjectProfile.from_config(raw)

    assert profile.to_legacy_dict()["some_future_field"] == raw["some_future_field"]


def test_profile_snapshot_is_isolated_from_source_mutation():
    raw = {
        "host": {"id": "chery_icc2_8155"},
        "device_mapping": {"中控": "ivi_touch"},
        "buttons": [{"name": "触摸信息"}],
    }
    profile = ProjectProfile.from_config(raw)

    raw["host"]["id"] = "modified"
    raw["device_mapping"]["中控"] = "modified"
    raw["buttons"][0]["name"] = "modified"

    assert profile.host_id == "chery_icc2_8155"
    assert profile.device_mapping["中控"] == "ivi_touch"
    assert profile.buttons[0]["name"] == "触摸信息"


def test_profile_nested_mapping_is_read_only():
    profile = ConfigLoader().load_profile(CHERY_CONFIG_PATH)

    with pytest.raises(TypeError):
        profile.device_mapping["中控"] = "changed"
    with pytest.raises(TypeError):
        profile.protocols["touch"] = "changed"


def test_profile_nested_sequence_is_read_only():
    profile = ConfigLoader().load_profile(CHERY_CONFIG_PATH)

    functions = profile.log_filters["functions"]
    assert isinstance(functions, tuple)
    with pytest.raises(AttributeError):
        functions.append("changed")
    with pytest.raises(TypeError):
        functions[0] = "changed"


def test_to_legacy_dict_is_a_mutable_isolated_deep_copy():
    profile = ConfigLoader().load_profile(CHERY_CONFIG_PATH)
    legacy = profile.to_legacy_dict()

    legacy["device_mapping"]["中控"] = "changed"
    legacy["log_filters"]["functions"][0] = "changed"
    legacy["future_runtime_value"] = True

    assert profile.device_mapping["中控"] == "ivi_touch"
    assert profile.log_filters["functions"][0] == "ads_process_messages"
    assert "future_runtime_value" not in profile.to_legacy_dict()


def test_existing_config_loader_load_still_returns_mutable_dict(tmp_path):
    path = tmp_path / "minimal.json"
    path.write_text(json.dumps({"host": {"id": "sample"}}), encoding="utf-8")

    loaded = ConfigLoader().load(path)

    assert type(loaded) is dict
    loaded["host"]["id"] = "changed"
    assert loaded["host"]["id"] == "changed"
    assert "version" not in loaded


def test_declaration_only_fields_are_exposed_without_runtime_semantics():
    # 检查只读配置对外提供的字段，不在这里测试扫描和解析流程。
    legacy = ConfigLoader().load(CHERY_CONFIG_PATH)
    profile = ConfigLoader().load_profile(CHERY_CONFIG_PATH)

    restored = profile.to_legacy_dict()
    assert restored["host"] == legacy["host"]
    assert restored["log_sources"] == legacy["log_sources"]
    assert profile.time_regex == legacy["time_regex"]
    assert "critical_events" not in restored


def test_profile_uses_safe_empty_fallbacks_without_inventing_identity():
    profile = ProjectProfile.from_config({})

    assert profile.host_id == ""
    assert profile.display_name == ""
    assert profile.touch_protocol_id == ""
    assert profile.version == ""
    assert profile.buttons == ()
    assert profile.to_legacy_dict() == {}


def test_profile_display_name_falls_back_only_to_existing_host_id():
    profile = ProjectProfile.from_config({"host": {"id": "known_host"}})

    assert profile.display_name == "known_host"


def test_profile_constructor_copies_input_before_external_change():
    raw = json.loads(CHERY_CONFIG_PATH.read_text(encoding="utf-8"))
    source_copy = deepcopy(raw)
    profile = ProjectProfile.from_config(raw)

    raw.clear()

    assert profile.to_legacy_dict() == source_copy
