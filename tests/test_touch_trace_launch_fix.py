from pathlib import Path

from services.touch_trace_generator import TouchTraceGenerator


def test_open_url_is_defined_and_can_be_called_without_browser(monkeypatch):
    gen = TouchTraceGenerator(output_dir=Path("."))
    monkeypatch.setattr("services.touch_trace_generator.webbrowser.open_new_tab", lambda url: True)
    assert gen._open_url("http://127.0.0.1:1/") is True


def test_http_launch_failure_does_not_lose_already_extracted_data(tmp_path, monkeypatch):
    # 浏览器打开失败时仍应返回已生成的轨迹文件信息。
    src = tmp_path / "touch_input_desay8155.txt"
    src.write_text("2026-09-04 09:30:00.000 report\n", encoding="utf-8")
    gen = TouchTraceGenerator(output_dir=tmp_path / "out")
    monkeypatch.setattr(gen, "_find_web_exe", lambda configured: None)
    monkeypatch.setattr(gen, "_open_url", lambda url: False)

    result = gen.generate_sources([], "desay8155", prebuilt_input=(src, 1))

    assert result["opened"] is False
    assert "无法自动打开网页" in result["launch_error"]
    assert result["matched"] == 1
    assert Path(result["path"]).read_text(encoding="utf-8") == src.read_text(encoding="utf-8")


def test_exe_launch_failure_does_not_lose_already_extracted_data(tmp_path, monkeypatch):
    src = tmp_path / "touch_input_desay8155.txt"
    src.write_text("2026-09-04 09:30:00.000 report\n", encoding="utf-8")
    gen = TouchTraceGenerator(output_dir=tmp_path / "out")
    monkeypatch.setattr(gen, "_find_web_exe", lambda configured: Path("fake_tool.exe"))

    def failing_launch(exe, input_file, host_type, tz):
        raise RuntimeError("无法启动触摸轨迹工具.exe\n路径：fake_tool.exe\n错误：boom")

    monkeypatch.setattr(gen, "_launch_web_exe", failing_launch)

    result = gen.generate_sources([], "desay8155", prebuilt_input=(src, 1))

    assert result["mode"] == "exe"
    assert result["opened"] is False
    assert "boom" in result["launch_error"]
    assert result["matched"] == 1
    assert result["path"] == src
