"""分析过程与按需提取共用报点筛选规则。协议适配器筛选原始行，主机适配器统一表示，网页负责解码。"""

import re
from datetime import datetime

from parsers.touch.protocol_registry import TouchProtocolRegistry


_TS_RE = re.compile(r"^(\d{4}[-/]\d{2}[-/]\d{2}) (\d{2}:\d{2}:\d{2})(?:\.(\d{1,6}))?")


def trace_line(raw_line, protocol_id, host_adapter):
    """返回统一换行后的原始报点字节串，未匹配时返回 None。"""
    return emit_trace_line(raw_line, TouchProtocolRegistry.get(protocol_id), host_adapter)


def emit_trace_line(raw_line, protocol_adapter, host_adapter):
    """使用已查好的协议适配器，避免每行重复查询注册表。"""
    if not protocol_adapter.matches(raw_line):
        return None
    # 先整理行尾，再交给主机适配器转换。
    return host_adapter.normalize_raw_line(
        raw_line.strip() + b"\n", protocol_adapter.protocol_id
    )


def line_datetime(raw_line):
    """只解析行首时间。缺少时间的行无法确定边界，但可以处于已开启的筛选区间内。"""
    if isinstance(raw_line, bytes):
        raw_line = raw_line.decode("utf-8", errors="ignore")
    m = _TS_RE.match(raw_line)
    if not m:
        return None
    try:
        date_part = m.group(1).replace("/", "-")
        micro = (m.group(3) or "0").ljust(6, "0")[:6]
        return datetime.strptime(
            f"{date_part} {m.group(2)}.{micro}", "%Y-%m-%d %H:%M:%S.%f"
        )
    except ValueError:
        return None
