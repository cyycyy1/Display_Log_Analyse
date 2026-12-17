import json
from copy import deepcopy
from pathlib import Path

from .project_profile import ProjectProfile

class ConfigError(ValueError):
    pass

class ConfigLoader:
    def load(self, path):
        p = Path(path)
        if not p.exists():
            raise ConfigError(f"配置文件不存在: {p}")
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            raise ConfigError(f"配置文件解析失败: {e}") from e
        if not isinstance(data, dict):
            raise ConfigError("配置根节点必须是 JSON 对象")
        return data

    def validate(self, data):
        if "version" not in data:
            data["version"] = "2.0"
        if "extract" not in data:
            data["extract"] = {}
        # 允许旧配置缺省主机和协议字段，存在时检查类型。
        if "host" in data and not isinstance(data["host"], dict):
            raise ConfigError("host 必须是 JSON 对象")
        if "protocols" in data and not isinstance(data["protocols"], dict):
            raise ConfigError("protocols 必须是 JSON 对象")
        return data

    def load_profile(self, path):
        """校验后返回只读配置，保留 load() 原有的字典返回值。"""
        data = self._load_profile_data(Path(path), ())
        return ProjectProfile.from_config(self.validate(data))

    def _load_profile_data(self, path, stack):
        """递归读取父配置。字典只合并一层，列表、标量和显式空值由子配置整体覆盖。"""
        path = Path(path)
        try:
            identity = path.resolve()
        except OSError:
            identity = path.absolute()
        if identity in stack:
            chain = " -> ".join(str(item) for item in (*stack, identity))
            raise ConfigError(f"profile inheritance cycle: {chain}")

        data = self.load(path)
        base_name = data.pop("base_profile", None)
        if not base_name:
            return data

        base_path = path.parent / str(base_name)
        base = self._load_profile_data(base_path, (*stack, identity))
        merged = deepcopy(base)
        for key, value in data.items():
            if isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key] = {**merged[key], **value}
            else:
                merged[key] = value
        return merged
