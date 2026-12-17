"""按触摸协议选择原始日志筛选规则，触点解码由网页完成。"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Sequence


@dataclass(frozen=True)
class TouchProtocolAdapter:
    protocol_id: str
    needles: Sequence[bytes]
    matcher: Optional[Callable[[bytes], bool]] = None

    def matches(self, raw_line: bytes) -> bool:
        # 每条日志都经过这里，直接循环可避免反复创建生成器。
        found_needle = False
        for needle in self.needles:
            if needle in raw_line:
                found_needle = True
                break
        if not found_needle:
            return False
        return self.matcher(raw_line) if self.matcher else True


_DESAY8155_POINTS_RE = re.compile(
    rb"display_process_tp_point\s*,[^\]]*\]\s*(?P<rest>.*)$",
    re.IGNORECASE,
)


def _desay8155_matcher(raw_line: bytes) -> bool:
    """保留 ads_ivi 的触点列表。兼容日志级别的大小写，跳过同次上报重复打印的 ext 字节串。"""
    if b"ads_ivi[info]" not in raw_line.lower():
        return False
    match = _DESAY8155_POINTS_RE.search(raw_line)
    if not match:
        return False
    return match.group("rest").lstrip().startswith(b"[")


class TouchProtocolRegistry:
    """注册和查找触摸原始报点的过滤规则。"""

    _adapters: Dict[str, TouchProtocolAdapter] = {
        "desay8155": TouchProtocolAdapter(
            "desay8155",
            (b"display_process_tp_point",),
            _desay8155_matcher,
        ),
    }

    @classmethod
    def register(cls, adapter: TouchProtocolAdapter) -> None:
        if not adapter.protocol_id:
            raise ValueError("触摸协议 ID 不能为空")
        cls._adapters[adapter.protocol_id] = adapter

    @classmethod
    def get(cls, protocol_id: str) -> TouchProtocolAdapter:
        adapter = cls._adapters.get(str(protocol_id))
        if adapter is None:
            raise ValueError(f"没有配置触摸协议 {protocol_id} 的原始报点提取规则")
        return adapter

    @classmethod
    def ids(cls):
        return tuple(cls._adapters.keys())
