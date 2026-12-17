from pathlib import Path

import utils.paths as paths


def test_source_roots_are_the_project_root():
    expected = Path(__file__).resolve().parents[1]
    assert paths.frozen() is False
    assert paths.resource_root() == expected
    assert paths.app_root() == expected
    assert paths.resource_path("templates", "touch_trace.html") == expected / "templates" / "touch_trace.html"
    assert paths.app_path("output") == expected / "output"


def test_frozen_roots_separate_resources_from_writable_app_data(monkeypatch, tmp_path):
    bundle = tmp_path / "bundle"
    portable = tmp_path / "portable"
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    monkeypatch.setattr(paths.sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(paths.sys, "executable", str(portable / "Display_Log_Analyzer.exe"))

    assert paths.frozen() is True
    assert paths.resource_root() == bundle.resolve()
    assert paths.app_root() == portable.resolve()
    assert paths.resource_path("js", "trajectory.js") == bundle.resolve() / "js" / "trajectory.js"
    assert paths.app_path("config") == portable.resolve() / "config"
    assert paths.app_path("output") == portable.resolve() / "output"
    assert paths.app_path("logs") == portable.resolve() / "logs"


def test_frozen_detection_requires_meipass(monkeypatch):
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    monkeypatch.delattr(paths.sys, "_MEIPASS", raising=False)
    assert paths.frozen() is False
