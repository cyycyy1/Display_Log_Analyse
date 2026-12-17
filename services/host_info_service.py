"""按日志出现顺序提取奇瑞 8155 主机的零件号与屏参。"""

import re


_PART = re.compile(
    r"\bMDSS_DrvConfig_GetEolcfg_Date\b.*?\bOffset:\s*128\s*\*\s*128\s*,"
    r"\s*GetEolcfg_Date:\s*([A-Za-z0-9][A-Za-z0-9_-]*)\.?\s*$"
)
_CONFIG = re.compile(
    r"""\bMDSS_DrvConfig_GetConfigFilePath\b.*?\bpParserCtx->pConfigFilePath\s*=\s*"""
    r"""(['"])([^'"]+\.xml)\1""", re.IGNORECASE
)


class HostInfoService:
    """每次分析使用独立实例，跨文件延续同一主机的两个字段。"""

    def __init__(self):
        self.info = {}
        self.changes = []
        self._evidence = {}

    def consume(self, line, seq, dt):
        match = _PART.search(line)
        if match:
            field, label = "part_number", "零件号"
            value = match.group(1)
            if not value.strip("0"):
                return
        else:
            match = _CONFIG.search(line)
            if not match:
                return
            field, label = "display_config", "屏参"
            value = match.group(2).replace("\\", "/").rsplit("/", 1)[-1]
            if value.lower() == ".xml":
                return

        timestamp = dt.isoformat(" ", timespec="milliseconds") if dt else "未知时间"
        previous = self.info.get(field)
        if previous is not None and previous != value:
            old_time, old_line = self._evidence[field]
            evidence = [old_line, line]
            self.changes.append({
                "device": "host", "device_label": "主机",
                "severity": "host", "severity_text": "主机信息变化",
                "sequence_index": seq, "timestamp": timestamp,
                "line": line, "evidence": evidence,
                "items": [{
                    "field": field, "label": label, "old": previous, "new": value,
                    "old_timestamp": old_time, "new_timestamp": timestamp,
                    "old_line": old_line, "new_line": line, "evidence": evidence,
                }],
            })
        # 相同值再次上报时也更新证据，保留变化前最近一条有效记录。
        self.info[field] = value
        self._evidence[field] = timestamp, line
