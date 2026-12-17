"""统一处理各主机的日志表示差异。"""
from typing import Any


class HostAdapter:
    adapter_id = "default"

    def normalize_raw_line(self, raw_line: bytes, protocol_id: str) -> bytes:
        return raw_line

    def match_auxiliary_event(self, raw_line: bytes, event: str) -> bool:
        return False

    def normalize_device(self, device: Any) -> str:
        return str(device or "")

    def device_role(self, device: Any) -> str:
        return "UNKNOWN"

    def product_event_naming(self, semantic_id: str, values) -> str | None:
        return None


class DefaultHostAdapter(HostAdapter):
    adapter_id = "default"


class CheryHostAdapter(HostAdapter):
    adapter_id = "chery"

    def normalize_device(self, device: Any) -> str:
        value = str(device or "")
        return "ivi_touch" if value == "中控" else value

    def device_role(self, device: Any) -> str:
        value = self.normalize_device(device).lower()
        if value == "ivi_touch":
            return "PRIMARY_TOUCH"
        if value == "cluster_touch":
            return "CLUSTER"
        return "UNKNOWN"

    def product_event_naming(self, semantic_id: str, values) -> str | None:
        if semantic_id != "boot_version":
            return None
        b = list(values or ())
        if len(b) < 4:
            return None
        return f"BOOT_CHERY_DDIS_{b[0]:02d}{b[1]:02d}_{b[2]:02d}_{b[3]:02d}"


class HostAdapterRegistry:
    _adapters = {
        DefaultHostAdapter.adapter_id: DefaultHostAdapter(),
        CheryHostAdapter.adapter_id: CheryHostAdapter(),
        "chery_icc2_8155": CheryHostAdapter(),
    }

    @classmethod
    def register(cls, adapter: HostAdapter):
        cls._adapters[adapter.adapter_id] = adapter

    @classmethod
    def get(cls, adapter_id: str | None):
        return cls._adapters.get(str(adapter_id or ""), cls._adapters[DefaultHostAdapter.adapter_id])

    @classmethod
    def for_profile(cls, profile):
        adapter_id = getattr(profile, "adapter_id", "") or getattr(profile, "host_id", "")
        return cls.get(adapter_id)
