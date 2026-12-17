"""以只读视图访问项目配置，避免分析过程改写原始数据。"""

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any


def _freeze(value):
    """递归冻结可用 JSON 表示的配置数据。"""
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_freeze(item) for item in value)
    return deepcopy(value)


def _thaw(value):
    """从只读快照生成独立的可变容器。"""
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    if isinstance(value, frozenset):
        return {_thaw(item) for item in value}
    return deepcopy(value)


@dataclass(frozen=True)
class ProjectProfile:
    """保存项目配置的只读快照。"""

    _snapshot: Mapping[str, Any]

    def __init__(self, config):
        if not isinstance(config, Mapping):
            raise TypeError("ProjectProfile 配置必须是映射")
        object.__setattr__(self, "_snapshot", _freeze(config))

    @classmethod
    def from_config(cls, config):
        return cls(config)

    def _mapping(self, key):
        value = self._snapshot.get(key)
        return value if isinstance(value, Mapping) else MappingProxyType({})

    @property
    def version(self):
        return self._snapshot.get("version", "")

    @property
    def host_id(self):
        return self._mapping("host").get("id", "") or ""

    @property
    def display_name(self):
        host = self._mapping("host")
        return host.get("display_name") or host.get("id") or ""

    @property
    def protocols(self):
        return self._mapping("protocols")

    @property
    def touch_protocol_id(self):
        value = self.protocols.get("touch", "")
        return value if isinstance(value, str) else ""

    @property
    def adapter_id(self):
        value = self._mapping("host").get("adapter_id", "")
        return value if isinstance(value, str) else ""

    @property
    def extract(self):
        return self._mapping("extract")

    @property
    def device_mapping(self):
        return self._mapping("device_mapping")

    @property
    def log_filters(self):
        return self._mapping("log_filters")

    @property
    def buttons(self):
        value = self._snapshot.get("buttons")
        return value if isinstance(value, tuple) else ()

    @property
    def touch_trace(self):
        return self._mapping("touch_trace")

    @property
    def hosts(self):
        return self._mapping("hosts")

    @property
    def log_sources(self):
        return self._mapping("log_sources")

    @property
    def time_regex(self):
        return self._snapshot.get("time_regex", "")

    def to_legacy_dict(self):
        """返回与原始配置完全隔离的可变副本。"""
        return _thaw(self._snapshot)
