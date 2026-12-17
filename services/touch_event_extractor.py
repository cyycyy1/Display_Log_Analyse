import re
from datetime import datetime


_FRAME_IDENTITY_RE = re.compile(
    r"(standard\s+frame|extended\s+frame)\s*:\s*\[([^\]]*)\]",
    re.I,
)


class TouchEventExtractor:
    """解析 QNX 触摸标准帧与扩展帧。手指编号、动作和坐标以六字节触点数据为准，忽略附带文字中的同名字段。"""

    ACTIONS = {0xC0: "down", 0x90: "move", 0xA0: "up"}

    @classmethod
    def frame_identity(cls, line, source_identity=""):
        """生成用于比较相邻报点的标识，包含来源、时间、设备和完整帧数据。"""
        if not line:
            return None
        # 没有帧标记时跳过正则匹配及后续计算。
        folded = line.casefold()
        if "standard" not in folded and "extended" not in folded:
            return None
        # 去重时保留日志原始时间精度，公开事件时间只显示到毫秒。
        timestamp = cls._timestamp_identity(line)
        if not timestamp:
            return None
        frames = []
        for match in _FRAME_IDENTITY_RE.finditer(line):
            data = tuple(cls._hex_array(match.group(2)))
            if data:
                frames.append((match.group(1).lower().split()[0], data))
        if not frames:
            return None
        stream = re.search(
            r"(?P<device>[A-Za-z0-9_.-]+)\[(?P<function>[^,\]]+),",
            line,
        )
        process = re.search(r"\s([A-Za-z0-9_.-]+)\s+slog2\s", line)
        device = stream.group("device") if stream else ""
        function = stream.group("function") if stream else ""
        module = process.group(1) if process else ""
        return (
            str(source_identity),
            timestamp,
            module,
            device,
            function,
            tuple(frames),
        )

    def extract(self, lines):
        events = []
        for line in lines or []:
            if not line:
                continue

            timestamp_str = self._timestamp_str(line)
            if re.search(r"all\s+finger\s+leave\s*!", line, re.I):
                events.append({
                    "fingerId": "*",
                    "eventType": "all_finger_leave",
                    "x": None,
                    "y": None,
                    "timestamp": self._timestamp_ms(timestamp_str) if timestamp_str else 0,
                    "timestampStr": timestamp_str,
                    "rawTimestamp": timestamp_str,
                    "source": line,
                })
                # 全部手指离开本身就是完整事件，无需继续解帧。
                continue

            # 只处理含有标准帧或扩展帧的触摸日志。
            if not re.search(r"(?:standard\s+frame|extended\s+frame)\s*:\s*\[", line, re.I):
                continue
            if not timestamp_str:
                continue

            frames = re.findall(
                r"(?:standard\s+frame|extended\s+frame)\s*:\s*\[([^\]]*)\]",
                line,
                re.I,
            )
            if not frames:
                continue

            for frame_text in frames:
                data = self._hex_array(frame_text)
                if len(data) < 3:
                    continue

                if data[0] == 0x01:
                    # 标准帧依次为命令、点数和每组六字节的触点。
                    touch_count = data[1]
                    available = max(0, (len(data) - 2) // 6)
                    for idx in range(min(touch_count, available)):
                        event = self._decode_point(
                            data, 2 + idx * 6, timestamp_str, line
                        )
                        if event:
                            events.append(event)

                elif data[0] == 0x02:
                    # 扩展帧的命令后直接跟随每组六字节的触点。
                    available = max(0, (len(data) - 1) // 6)
                    for idx in range(available):
                        event = self._decode_point(
                            data, 1 + idx * 6, timestamp_str, line
                        )
                        if event:
                            events.append(event)

        return events

    @staticmethod
    def _hex_array(text):
        values = []
        for token in re.split(r"\s+", text.strip()):
            if not token:
                continue
            try:
                values.append(int(token, 16))
            except ValueError:
                continue
        return values

    @staticmethod
    def _timestamp_str(line):
        match = re.search(
            r"(\d{4}[-/]\d{2}[-/]\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{1,6})",
            line,
        )
        if not match:
            return None
        value = match.group(1).replace("/", "-")
        dot = value.rfind(".")
        fraction = value[dot + 1 :]
        fraction = (fraction[:3] if len(fraction) > 3 else fraction.ljust(3, "0"))
        return value[: dot + 1] + fraction

    @staticmethod
    def _timestamp_identity(line):
        """统一源时间戳的分隔符，保留原始小数位数供精确去重。"""
        match = re.search(
            r"(\d{4}[-/]\d{2}[-/]\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{1,6})",
            line or "",
        )
        if not match:
            return None
        return match.group(1).replace("/", "-")

    @staticmethod
    def _timestamp_ms(timestamp_str):
        try:
            return int(datetime.strptime(timestamp_str, "%Y-%m-%d %H:%M:%S.%f").timestamp() * 1000)
        except Exception:
            return 0

    def _decode_point(self, data, start, timestamp_str, source):
        if start + 5 >= len(data):
            return None

        finger_id = data[start]
        action_code = data[start + 1]
        event_type = self.ACTIONS.get(action_code)
        if event_type is None:
            return None

        x = (data[start + 2] << 8) | data[start + 3]
        y = (data[start + 4] << 8) | data[start + 5]
        timestamp = self._timestamp_ms(timestamp_str)

        return {
            "fingerId": f"ID{finger_id}",
            "eventType": event_type,
            "x": x,
            "y": y,
            "timestamp": timestamp,
            "timestampStr": timestamp_str,
            "rawTimestamp": timestamp,
            "source": source,
        }
