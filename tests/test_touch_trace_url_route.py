from pathlib import Path
from services.touch_trace_generator import TouchTraceGenerator


def test_fallback_uses_root_entry_and_aliases_old_touch_trace_url(tmp_path):
    g = TouchTraceGenerator(output_dir=tmp_path / "out")
    g._copy_assets()
    (g.output_dir / "触摸轨迹.html").write_text("ok", encoding="utf-8")
    srv = g._ensure_server()
    import urllib.request
    root = urllib.request.urlopen(f"http://127.0.0.1:{srv.server_port}/", timeout=2)
    assert root.status == 200
    assert root.read() == b"ok"
    old = urllib.request.urlopen(f"http://127.0.0.1:{srv.server_port}/touch_trace.html", timeout=2)
    assert old.status == 200
    assert old.read() == b"ok"
    srv.shutdown()
