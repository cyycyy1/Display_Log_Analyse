"""验证分析时输出的原始报点与单独提取的结果逐字节一致。"""
import bz2
import gzip
from pathlib import Path

from core.analyzer import Analyzer
from core.host_adapter import HostAdapterRegistry
from services.touch_trace_generator import TouchTraceGenerator


REPORT_A = "  2026-09-04 09:30:38.113 mtouch.123 ads_ivi[INFO]: [display_process_tp_point,420] [1:{10,20,0xc0}]  \n"
REPORT_B = "2026-09-04 09:31:00.000 mtouch.123 ads_ivi[INFO]: [display_process_tp_point,420] [1:{11,20,0x94}]\n"
LEAVE = "2026-09-04 09:31:30.000 mtouch.123 ads_ivi[INFO]: [display_process_tp_point,420] [1:{11,20,0x20}]\r\n"
NOISE = "2026-09-04 09:29:00.000 unrelated system line\n"


def _build_sources(tmp_path):
    plain = tmp_path / "slog2_latest.txt"
    plain.write_text(NOISE + REPORT_A, encoding="utf-8")
    gz = tmp_path / "slog2_000001.txt.gz"
    gz.write_bytes(gzip.compress((NOISE + REPORT_B).encode("utf-8")))
    bz = tmp_path / "slog2_000002.txt.bz2"
    bz.write_bytes(bz2.compress((NOISE + LEAVE).encode("utf-8")))
    return [plain, gz, bz]


def test_analyzer_side_output_matches_extract_touch_lines_byte_for_byte(tmp_path):
    files = _build_sources(tmp_path)

    cfg = {
        "device_mapping": {},
        "log_filters": {},
        "buttons": [],
        "host": {"adapter_id": "chery"},
        "touch_trace": {"web_parser_type_default": "desay8155"},
    }
    result = Analyzer(cfg).run(files)
    trace_files = result.stats.get("touch_trace_files") or {}
    assert "desay8155" in trace_files
    assert trace_files["desay8155"]["matched"] == 3
    analyzer_bytes = Path(trace_files["desay8155"]["path"]).read_bytes()

    generator = TouchTraceGenerator(output_dir=tmp_path / "out", adapter=HostAdapterRegistry.get("chery"))
    extracted_path, matched = generator.extract_touch_lines(files, "desay8155")
    assert matched == 3
    assert analyzer_bytes == extracted_path.read_bytes()


def test_analyzer_side_output_is_skipped_without_touch_trace_config(tmp_path):
    # 未配置触摸轨迹时不应写入共享输出目录。
    files = _build_sources(tmp_path)
    cfg = {"device_mapping": {}, "log_filters": {}, "buttons": []}
    result = Analyzer(cfg).run(files)
    assert "touch_trace_files" not in result.stats


def test_analyzer_side_output_skips_a_protocol_id_the_registry_does_not_know(tmp_path):
    files = _build_sources(tmp_path)
    cfg = {
        "device_mapping": {},
        "log_filters": {},
        "buttons": [],
        "touch_trace": {"web_parser_type_default": "no_such_protocol"},
    }
    result = Analyzer(cfg).run(files)
    # 未知协议没有可用提取器，与缺少轨迹配置时一样跳过。
    assert "touch_trace_files" not in result.stats
    assert result.errors == []
