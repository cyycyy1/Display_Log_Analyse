import gzip
import json
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from urllib.request import urlopen

import pytest

from config.profile_registry import ProfileRegistry
from core.host_adapter import HostAdapterRegistry
from services.touch_trace_generator import TouchTraceGenerator


ROOT = Path(__file__).resolve().parents[1]


def _report(points, millis="155"):
    return (
        f"2026-05-15 13:31:05.{millis} mtouch.123 slog2 0 "
        f"ads_ivi[INFO]: [display_process_tp_point,420] [{points}]\n"
    )


def _parse(text, protocol="desay8155", script=None):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required to execute the browser parser")
    runner = r"""
const fs = require('fs');
const vm = require('vm');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
global.window = global;
window.parseLogTimestamp = s => Date.parse(s.replace(' ', 'T') + '+08:00');
vm.runInThisContext(input.script);
const events = HOST_PARSERS[input.protocol].parse(input.text);
process.stdout.write(JSON.stringify({events, warnings: window._parserWarnings}));
"""
    result = subprocess.run(
        [node, "-e", runner],
        input=json.dumps({
            "text": text,
            "protocol": protocol,
            "script": script or (ROOT / "js/parsers.js").read_text(encoding="utf-8"),
        }),
        capture_output=True, text=True, encoding="utf-8", timeout=30, check=True,
    )
    return json.loads(result.stdout)


def test_8155_profile_routes_gui_and_legacy_launch_to_v16():
    from ui.main_window import MainWindow

    registry = ProfileRegistry.discover(ROOT / "config")
    profile = registry.get("chery_icc2_8155")
    target = SimpleNamespace(current_profile=profile)
    assert profile.touch_protocol_id == "desay8155"
    assert profile.touch_trace["web_parser_type_default"] == "desay8155"
    for device in ("中控", "仪表"):
        assert MainWindow._touch_protocol_id(target, device) == "desay8155"
        assert profile.touch_trace["web_parser_type"][device] == "desay8155"
    assert [p.host_id for p in registry.profiles] == ["chery_icc2_8155"]


def test_8155_extracts_raw_reports_in_source_order_including_unknown_states(tmp_path):
    first = _report("1:{781,835,0xc0} 2:{123,341,0xc0}").encode()
    second = _report("1:{782,836,0x94} 2:{123,341,0x20}", "171").encode()
    unknown = _report("1:{783,837,0xa0}", "187").encode()
    malformed = _report("unrecognized format", "203").encode()
    source = tmp_path / "first.log"
    source.write_bytes(
        b"unrelated\n" + first
        + first.replace(b"ads_ivi[INFO]", b"other[INFO]")
        + first.replace(b"display_process_tp_point", b"ads_process_messages")
    )
    compressed = tmp_path / "second.log.gz"
    with gzip.open(compressed, "wb") as stream:
        stream.write(second + unknown + malformed)
    profile = ProfileRegistry.discover(ROOT / "config").get("chery_icc2_8155")
    generator = TouchTraceGenerator(tmp_path / "out", HostAdapterRegistry.for_profile(profile))
    output, count = generator.extract_touch_lines([source, compressed], profile.touch_protocol_id)
    assert count == 4
    assert output.read_bytes() == first + second + unknown + malformed


def _ext_dump_report(hex_bytes, millis="155"):
    # 模拟同一次触摸报告额外打印的 333 号原始字节行。
    return (
        f"2026-05-15 13:31:05.{millis} mtouch.123 slog2 0 "
        f"ads_ivi[INFO]: [display_process_tp_point,333] ext:[{hex_bytes}]\n"
    )


def test_8155_excludes_the_ext_byte_dump_duplicate_of_a_bracketed_report(tmp_path):
    # 同一次上报的 ext 字节串不应再计为一组报点。
    bracketed = _report("1:{1117,1068,0x94} 2:{1209,520,0xc0} 3:{1292,672,0xc0}").encode()
    ext_dump = _ext_dump_report("0x2 0x3 0xc0 0x5 0xc 0x2 0xa0 0 0x79").encode()
    source = tmp_path / "first.log"
    source.write_bytes(ext_dump + bracketed)
    profile = ProfileRegistry.discover(ROOT / "config").get("chery_icc2_8155")
    generator = TouchTraceGenerator(tmp_path / "out", HostAdapterRegistry.for_profile(profile))
    output, count = generator.extract_touch_lines([source], profile.touch_protocol_id)
    assert count == 1
    assert output.read_bytes() == bracketed


def test_8155_matcher_is_case_insensitive_like_the_others_in_the_registry(tmp_path):
    # 不同构建的 QNX 日志级别可能大小写不同。
    mixed_case = _report("1:{781,835,0xc0}").replace("ads_ivi[INFO]", "ads_ivi[Info]").encode()
    source = tmp_path / "mixed_case.log"
    source.write_bytes(mixed_case)
    profile = ProfileRegistry.discover(ROOT / "config").get("chery_icc2_8155")
    generator = TouchTraceGenerator(tmp_path / "out", HostAdapterRegistry.for_profile(profile))
    output, count = generator.extract_touch_lines([source], profile.touch_protocol_id)
    assert count == 1
    assert output.read_bytes() == mixed_case


def test_v16_8155_multitouch_coordinates_statuses_and_timestamps():
    result = _parse(
        _report("1:{781,835,0xc0} 2:{123,341,0xc0}")
        + _report("1:{782,836,0x94} 2:{124,342,0x94}", "171")
        + _report("1:{782,836,0x20} 2:{124,342,0x20}", "187")
    )
    events = result["events"]
    assert [(e["fingerId"], e["eventType"], e["x"], e["y"]) for e in events] == [
        ("ID1", "press", 781, 835), ("ID2", "press", 123, 341),
        ("ID1", "move", 782, 836), ("ID2", "move", 124, 342),
        ("ID1", "release", 782, 836), ("ID2", "release", 124, 342),
    ]
    assert events[2]["timestamp"] - events[0]["timestamp"] == 16
    assert events[4]["timestamp"] - events[0]["timestamp"] == 32
    assert result["warnings"] == []


def _report_without_timestamp(points):
    return f"mtouch.123 slog2 0 ads_ivi[INFO]: [display_process_tp_point,420] [{points}]\n"


def test_v16_8155_untimed_line_continues_from_last_real_timestamp():
    # 带时间的报告后出现无时间行时，沿上一个时间顺延。
    result = _parse(
        _report("1:{781,835,0xc0}")
        + _report_without_timestamp("1:{782,836,0x94}")
    )
    events = result["events"]
    assert [(e["fingerId"], e["eventType"]) for e in events] == [
        ("ID1", "press"), ("ID1", "move"),
    ]
    assert events[1]["timestamp"] == events[0]["timestamp"] + 16
    assert any("缺失可识别时间戳" in w for w in result["warnings"])


def test_v16_8155_all_untimed_lines_still_fall_back_to_the_epoch_counter():
    # 粘贴片段完全没有时间时，使用从零开始的模拟时间。
    result = _parse(
        _report_without_timestamp("1:{781,835,0xc0}")
        + _report_without_timestamp("1:{782,836,0x94}")
    )
    events = result["events"]
    assert [(e["fingerId"], e["eventType"]) for e in events] == [
        ("ID1", "press"), ("ID1", "move"),
    ]
    assert events[1]["timestamp"] == events[0]["timestamp"] + 16
    assert result["warnings"] == []


def test_v16_8155_unknown_status_and_unrecognized_report_warn_without_guessing():
    result = _parse(_report("1:{1,2,0xa0} 2:{3,4,0xc0}") + _report("new format"))
    assert [(e["fingerId"], e["eventType"]) for e in result["events"]] == [("ID2", "press")]
    assert len(result["warnings"]) == 2
    assert "0xA0" in result["warnings"][0]


def test_8155_http_launch_serves_dedicated_player_and_raw_input(tmp_path, monkeypatch):
    source = tmp_path / "source.log"
    source.write_text(_report("1:{781,835,0xc0}"), encoding="utf-8")
    generator = TouchTraceGenerator(tmp_path / "out")
    monkeypatch.setattr(generator, "_find_web_exe", lambda configured: None)
    opened = []
    monkeypatch.setattr(generator, "_open_url", lambda url: opened.append(url) or True)
    try:
        result = generator.generate_sources([source], "desay8155")
        assert opened == [result["url"]]
        query = parse_qs(urlparse(result["url"]).query)
        assert query["type"] == ["desay8155"]
        assert query["tz"] == ["8"]
        base = result["url"].split("?")[0]
        with urlopen(result["url"], timeout=5) as response:
            html = response.read().decode("utf-8")
        assert "Chery 8155" in html
        assert 'id="hostType"' not in html
        assert 'id="touchCanvas"' in html
        assert 'id="playPauseBtn"' in html
        assert 'id="fingerStatsBody"' in html
        for asset in ("js/trajectory.js", "css/trajectory.css"):
            assert asset in html
            with urlopen(base + asset, timeout=5) as response:
                assert response.read() == (ROOT / asset).read_bytes()
        with urlopen(base + "js/parsers.js", timeout=5) as response:
            script = response.read().decode("utf-8")
        with urlopen(base.rstrip("/") + query["log"][0], timeout=5) as response:
            text = response.read().decode("utf-8")
        # 按源顺序保留所有匹配行，并将换行统一成 LF。
        assert text == source.read_text(encoding="utf-8").replace("\r\n", "\n")
        assert _parse(text, script=script)["events"][0]["eventType"] == "press"
    finally:
        server = generator._servers.pop(str(generator.output_dir.resolve()), None)
        if server:
            server.shutdown()
            server.server_close()
