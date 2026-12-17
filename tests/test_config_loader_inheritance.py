import json
from pathlib import Path

import pytest

from config.config_loader import ConfigError, ConfigLoader
from config.profile_registry import ProfileRegistry


def write_profile(root, name, data):
    path = root / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_one_level_merge_contract_is_preserved(tmp_path):
    write_profile(tmp_path, "base.json", {
        "version": "base",
        "host": {"id": "base", "display_name": "base"},
        "nested": {"base": 1, "shared": "base"},
        "items": ["base"],
        "nullable": "base",
    })
    child = write_profile(tmp_path, "child.json", {
        "base_profile": "base.json",
        "host": {"id": "child"},
        "nested": {"child": 2, "shared": "child"},
        "items": ["child"],
        "nullable": None,
    })

    result = ConfigLoader().load_profile(child).to_legacy_dict()

    assert result["version"] == "base"
    assert result["host"] == {"id": "child", "display_name": "base"}
    assert result["nested"] == {"base": 1, "shared": "child", "child": 2}
    assert result["items"] == ["child"]
    assert result["nullable"] is None


def test_two_and_three_level_inheritance_preserve_ancestor_fields(tmp_path):
    write_profile(tmp_path, "c.json", {
        "host": {"id": "c"},
        "deep": {"c": True},
        "items": ["c"],
    })
    write_profile(tmp_path, "b.json", {
        "base_profile": "c.json",
        "host": {"display_name": "B"},
        "deep": {"b": True},
    })
    a = write_profile(tmp_path, "a.json", {
        "base_profile": "b.json",
        "host": {"id": "a"},
        "deep": {"a": True},
    })

    result = ConfigLoader().load_profile(a).to_legacy_dict()

    assert result["host"] == {"id": "a", "display_name": "B"}
    assert result["deep"] == {"c": True, "b": True, "a": True}
    assert result["items"] == ["c"]


@pytest.mark.parametrize("names", [("a.json", "b.json"), ("a.json", "b.json", "c.json")])
def test_inheritance_cycles_are_rejected(tmp_path, names):
    for index, name in enumerate(names):
        write_profile(tmp_path, name, {
            "base_profile": names[(index + 1) % len(names)],
            "host": {"id": name},
        })

    with pytest.raises(ConfigError, match="profile inheritance cycle"):
        ConfigLoader().load_profile(tmp_path / names[0])


def test_missing_base_profile_remains_an_explicit_error(tmp_path):
    child = write_profile(tmp_path, "child.json", {
        "base_profile": "missing.json",
        "host": {"id": "child"},
    })

    with pytest.raises(ConfigError, match="不存在"):
        ConfigLoader().load_profile(child)
