"""显式列出可供用户手动选择的主机配置。"""

from pathlib import Path

from .config_loader import ConfigError, ConfigLoader


class ProfileRegistry:
    # 升级后目录中可能残留旧配置，只加载此处列出的项目。
    PROFILE_IDS = ("chery_icc2_8155",)

    def __init__(self, profiles):
        self.profiles = tuple(profiles)
        self._by_id = {p.host_id: p for p in self.profiles}

    @classmethod
    def discover(cls, config_directory):
        loader = ConfigLoader()
        profiles = []
        for host_id in cls.PROFILE_IDS:
            path = Path(config_directory) / f"{host_id}.json"
            profile = loader.load_profile(path)
            if profile.host_id != host_id:
                raise ConfigError(f"配置文件 {path.name} 的主机 ID 应为 {host_id}")
            profiles.append(profile)
        return cls(profiles)

    def get(self, host_id):
        return self._by_id.get(host_id)
