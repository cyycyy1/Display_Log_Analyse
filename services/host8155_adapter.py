"""把 8155 仪表和中控日志转换为统一的 log_buf 格式。"""

from dataclasses import dataclass
import re
from typing import Optional


_TIMESTAMP_RE = re.compile(r"^(?P<value>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3,6})(?:\s|$)")
_HEX_RE = re.compile(r"^(?:0x)?[0-9a-fA-F]{1,2}$")
_CLUSTER_RE = re.compile(
    r"(?<![A-Za-z0-9_])ads_cluster\.(?P<pid>\d+)(?![A-Za-z0-9_]).*?"
    r"(?<![A-Za-z0-9_])DESAY_SV_\[ads_process_messages,[^\]]*\]-\[(?P<frame>[^\]]+)\]",
    re.IGNORECASE,
)
_IVI_RE = re.compile(
    r"(?<![A-Za-z0-9_])mtouch\.(?P<pid>\d+)(?![A-Za-z0-9_]).*?"
    r"(?<![A-Za-z0-9_])ads_ivi\[[^\]]*\].*?"
    r"\[ads_process_messages,[^\]]*\].*?\[(?P<frame>[^\]]+)\]",
    re.IGNORECASE,
)
_TOUCH_RE = re.compile(
    r"(?<![A-Za-z0-9_])mtouch\.(?P<pid>\d+)(?![A-Za-z0-9_]).*?"
    r"(?<![A-Za-z0-9_])ads_ivi\[[^\]]*\].*?"
    r"\[display_process_tp_point,[^\]]*\]\s*(?P<points>.*)$",
    re.IGNORECASE,
)
_POINT_RE = re.compile(
    r"(?P<slot>\d+)\s*:\s*\{\s*"
    r"(?P<x>\d+)\s*,\s*(?P<y>\d+)\s*,\s*"
    r"(?P<status>0x[0-9a-fA-F]+)\s*\}",
    re.IGNORECASE,
)


def parse_frame(value: str) -> Optional[tuple[int, ...]]:
    """按 V18 校验标准帧和序列号扩展帧，求和范围包含扩展长度字节。"""
    tokens = value.split()
    if not 4 <= len(tokens) <= 255 or any(not _HEX_RE.fullmatch(token) for token in tokens):
        return None
    frame = tuple(int(token, 16) for token in tokens)
    if frame[0] == 0x32:
        if frame[-2] != 0:
            return None
    elif len(frame) != 16:
        return None
    if (sum(frame[:-1]) + 1) & 0xFF != frame[-1]:
        return None
    return frame


def frame_device(line: str) -> Optional[str]:
    """即使报文损坏，也要中止对应设备等待中的序列号拼接。"""
    if _CLUSTER_RE.search(line):
        return "cluster_touch"
    if _IVI_RE.search(line):
        return "ivi_touch"
    return None


@dataclass(frozen=True)
class Host8155ProtocolRecord:
    timestamp: str
    device: str
    command: int
    raw_bytes: tuple[int, ...]
    source: str = ""
    raw_line: str = ""
    diagnostic_suffix: str = ""

    @property
    def canonical_device(self) -> str:
        return self.device

    @property
    def function(self) -> str:
        return "ads_process_messages"

    @property
    def module(self) -> str:
        return "ads_cluster" if self.device == "cluster_touch" else "ads_ivi"

    def log_buf_line(self) -> str:
        values = " ".join(f"0x{value:x}" for value in self.raw_bytes[1:])
        return (
            f"{self.timestamp} [INFO]: {self.device}"
            f"[ads_process_messages,C:{self.command:02X}] "
            f"log_buf[0x{self.command:x} {values}]"
        )


@dataclass(frozen=True)
class Host8155TouchRecord:
    timestamp: str
    raw_points: tuple[tuple[int, int, int, int], ...]
    source: str = ""
    raw_line: str = ""

    @property
    def canonical_device(self) -> str:
        return "ivi_touch"

    @property
    def function(self) -> str:
        return "display_process_tp_point"

    def touch_line(self) -> str:
        actions = {0xC0: 0xC0, 0x94: 0x90, 0x20: 0xA0}
        values = [0x01, len(self.raw_points)]
        for slot, x, y, status in self.raw_points:
            values.extend((slot, actions[status], x >> 8, x & 0xFF, y >> 8, y & 0xFF))
        frame = " ".join(f"0x{value:x}" for value in values)
        return (
            f"{self.timestamp} [INFO]: ivi_touch"
            f"[display_process_tp_point,C:01] standard frame:[{frame}]"
        )


class Host8155LineAdapter:
    """仅接收格式完整的 8155 仪表和中控报文。"""

    @classmethod
    def parse_touch(cls, line: str, *, source: str = "") -> Optional[Host8155TouchRecord]:
        if not line:
            return None
        timestamp = _TIMESTAMP_RE.match(line)
        match = _TOUCH_RE.search(line)
        if not timestamp or not match or "ads_process_messages" in line.casefold():
            return None

        payload = match.group("points").strip()
        if len(payload) < 2 or payload[0] != "[" or payload[-1] != "]":
            return None
        payload = payload[1:-1]
        points = []
        cursor = 0
        for point in _POINT_RE.finditer(payload):
            separator = payload[cursor:point.start()]
            if separator.strip(" ,\t"):
                return None
            slot = int(point.group("slot"), 10)
            x = int(point.group("x"), 10)
            y = int(point.group("y"), 10)
            status = int(point.group("status"), 16)
            if slot > 0xFF or x > 0xFFFF or y > 0xFFFF or status not in {0xC0, 0x94, 0x20}:
                return None
            points.append((slot, x, y, status))
            cursor = point.end()
        if not points or payload[cursor:].strip(" ,\t"):
            return None
        return Host8155TouchRecord(
            timestamp=timestamp.group("value"),
            raw_points=tuple(points),
            source=source,
            raw_line=line,
        )

    @classmethod
    def parse(cls, line: str, *, source: str = "") -> Optional[Host8155ProtocolRecord]:
        if not line:
            return None
        timestamp = _TIMESTAMP_RE.match(line)
        if not timestamp:
            return None
        match = _CLUSTER_RE.search(line)
        device = "cluster_touch"
        if not match:
            match = _IVI_RE.search(line)
            device = "ivi_touch"
        if not match:
            return None
        if re.search(r"\[\s*(?:0x)?[0-9a-fA-F]{1,2}(?:\s|\])", line[match.end():]):
            return None
        frame = parse_frame(match.group("frame"))
        if frame is None:
            return None
        return Host8155ProtocolRecord(
            timestamp=timestamp.group("value"),
            device=device,
            command=frame[0],
            raw_bytes=frame,
            source=source,
            raw_line=line,
        )
