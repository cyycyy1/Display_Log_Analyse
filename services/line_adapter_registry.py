"""按用户选定的项目选择日志适配器。"""

from .host8155_adapter import Host8155LineAdapter


class LineAdapterRegistry:
    _by_profile = {"chery_icc2_8155": Host8155LineAdapter}

    @classmethod
    def for_config(cls, config):
        if hasattr(config, "host_id"):
            return cls._by_profile.get(config.host_id)
        host = config.get("host") or {}
        return cls._by_profile.get(host.get("id"))
