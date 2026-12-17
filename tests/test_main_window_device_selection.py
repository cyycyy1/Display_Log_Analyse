from types import SimpleNamespace
from pathlib import Path

import pytest

from config.config_loader import ConfigLoader
from config.project_profile import ProjectProfile
from core.task import AnalyzeTask
from ui.main_window import MainWindow


class Combo:
    def __init__(self):
        self.items = []
        self.index = -1

    def blockSignals(self, _blocked):
        pass

    def clear(self):
        self.items.clear()
        self.index = -1

    def addItems(self, items):
        self.items.extend(items)

    def setCurrentIndex(self, index):
        self.index = index

    def currentText(self):
        return self.items[self.index] if 0 <= self.index < len(self.items) else ""


def profile(mapping, selectable=None, host="test"):
    data = {
        "host": {"id": host, "display_name": host},
        "device_mapping": mapping,
    }
    if selectable is not None:
        data["selectable_devices"] = selectable
    return ProjectProfile.from_config(data)


def window(config=None, profile_obj=None):
    target = SimpleNamespace(
        config=config or {},
        current_profile=profile_obj,
        device_combo=Combo(),
        _pending_device_canonical=None,
    )
    return target


def apply_and_rebuild(target, profile_obj):
    MainWindow._apply_profile(target, profile_obj)
    MainWindow.rebuild_devices(target)


# 默认第零项为全部设备，后续依次列出真实设备。选择只影响展示。


def test_initial_profile_defaults_to_all_devices():
    p = profile({"中控": "ivi_touch", "仪表": "cluster_touch"}, ["中控", "仪表"])
    target = window()
    apply_and_rebuild(target, p)
    assert target.device_combo.items == ["全部设备", "中控", "仪表"]
    assert target.device_combo.currentText() == "全部设备"


def test_same_profile_reapplication_preserves_canonical_selection():
    p = profile({"中控": "ivi_touch", "仪表": "cluster_touch"}, ["中控", "仪表"])
    target = window()
    apply_and_rebuild(target, p)
    target.device_combo.setCurrentIndex(2)
    apply_and_rebuild(target, p)
    assert target.device_combo.currentText() == "仪表"
    assert p.device_mapping[target.device_combo.currentText()] == "cluster_touch"


def test_analyze_task_receives_preserved_canonical_device():
    p = profile({"中控": "ivi_touch", "仪表": "cluster_touch"}, ["中控", "仪表"])
    target = window()
    apply_and_rebuild(target, p)
    target.device_combo.setCurrentIndex(2)
    apply_and_rebuild(target, p)
    task = AnalyzeTask("unused", p, device=target.device_combo.currentText())
    assert task.device == "仪表"
    assert p.device_mapping[task.device] == "cluster_touch"


def test_compatible_profile_label_change_preserves_canonical_identity():
    old = profile({"中控": "ivi_touch", "仪表": "cluster_touch"}, ["中控", "仪表"], "old")
    new = profile({"主仪表": "cluster_touch", "中控": "ivi_touch"}, ["主仪表", "中控"], "new")
    target = window()
    apply_and_rebuild(target, old)
    target.device_combo.setCurrentIndex(2)
    apply_and_rebuild(target, new)
    assert target.device_combo.currentText() == "主仪表"


def test_invalid_previous_canonical_falls_back_to_all_devices():
    # 原设备在新配置中不存在时，回到全部设备。
    old = profile({"中控": "ivi_touch", "仪表": "cluster_touch"}, ["中控", "仪表"], "old")
    new = profile({"中控": "ivi_touch"}, ["中控"], "new")
    target = window()
    apply_and_rebuild(target, old)
    target.device_combo.setCurrentIndex(2)
    apply_and_rebuild(target, new)
    assert target.device_combo.items == ["全部设备", "中控"]
    assert target.device_combo.currentText() == "全部设备"


def test_preservation_uses_canonical_not_matching_combo_index():
    old = profile({"中控": "ivi_touch", "仪表": "cluster_touch"}, ["中控", "仪表"], "old")
    new = profile({"中控": "cluster_touch", "仪表": "ivi_touch"}, ["中控", "仪表"], "new")
    target = window()
    apply_and_rebuild(target, old)
    target.device_combo.setCurrentIndex(2)
    apply_and_rebuild(target, new)
    assert target.device_combo.currentText() == "中控"
    assert new.device_mapping[target.device_combo.currentText()] == "cluster_touch"


def test_real_profiles_preserve_second_device_across_reapplication():
    filename = "chery_icc2_8155.json"
    profile_path = Path(__file__).parents[1] / "config" / filename
    profile_obj = ConfigLoader().load_profile(profile_path)
    target = window()
    apply_and_rebuild(target, profile_obj)
    assert target.device_combo.items[:3] == ["全部设备", "中控", "仪表"]
    target.device_combo.setCurrentIndex(2)
    apply_and_rebuild(target, profile_obj)
    assert target.device_combo.currentText() == "仪表"
    assert profile_obj.device_mapping[target.device_combo.currentText()] == "cluster_touch"


def test_repeated_same_profile_reapplication_is_stable():
    p = profile({"中控": "ivi_touch", "仪表": "cluster_touch"}, ["中控", "仪表"])
    target = window()
    apply_and_rebuild(target, p)
    target.device_combo.setCurrentIndex(2)
    for _ in range(3):
        apply_and_rebuild(target, p)
        assert target.device_combo.currentText() == "仪表"
