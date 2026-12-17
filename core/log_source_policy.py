"""独立于具体项目的日志文件选择规则。"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import fnmatch
import os
import re
from pathlib import Path
from typing import Any

from .generated_paths import is_extraction_directory, prune_analyzer_directories


def is_non_qnx_log(path):
    """仅用于选择分析输入和递归解包，保留压缩包内的全部普通文件。"""
    return bool(re.search(r"android|安卓|(?<![a-z])mcu|mcu(?:log|runinfo)|logcat", str(path), re.I))


def _extension(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip().lower()
    if not text:
        return ""
    return text if text.startswith(".") else "." + text


def _components(value: Any) -> tuple[str, ...]:
    """将 POSIX 和 Windows 路径拆分成可比较的组成部分。"""
    text = str(value).replace("\\", "/")
    parts = []
    for part in text.split("/"):
        if not part or part == ".":
            continue
        # 匹配路径末尾时忽略盘符和 UNC 根路径。
        if len(part) == 2 and part[1] == ":":
            continue
        parts.append(part.casefold())
    return tuple(parts)


@dataclass(frozen=True)
class DirectoryRule:
    extension: str
    directory: tuple[str, ...]


@dataclass(frozen=True)
class LogSourcePolicy:
    """供 LogScanner 使用的只读文件准入规则。"""

    directory_rules: tuple[DirectoryRule, ...]
    ignored_extensions: frozenset[str] = frozenset()
    archive_paths: tuple[tuple[str, ...], ...] = ()
    file_patterns: tuple[str, ...] = ()
    # 按路径末尾匹配日志目录，允许外层包装目录的名称和深度变化。
    recursive_archive_paths: tuple[tuple[str, ...], ...] = ()

    # 文件名没有数字序号时，可按配置提供的正则表达式提取排序键。
    file_sort_timestamp_pattern: str = ""

    @classmethod
    def legacy_default(cls) -> "LogSourcePolicy":
        return cls(
            directory_rules=(
                DirectoryRule(".log", ("slog2",)),
                DirectoryRule(".gz", ("slog2", "pack")),
                DirectoryRule("", ("slog2", "pack")),
            ),
            ignored_extensions=frozenset({".txt"}),
            archive_paths=tuple(_components(path) for path in (
                "qnxlog/QNXLogPackage_extract/slog2", "qnxlog/QNXLogPackage_extract/slog2/pack",
                "var/qnxlogs/slog2", "var/qnxlogs/slog2/pack",
                "qnxlogs/slog2", "qnxlogs/slog2/pack", "slog2", "slog2/pack",
            )),
            file_patterns=(),
        )

    @classmethod
    def from_log_sources(cls, log_sources: Mapping[str, Any] | None) -> "LogSourcePolicy":
        if not isinstance(log_sources, Mapping):
            return cls.legacy_default()
        defaults = cls.legacy_default()
        rules = []
        raw_rules = log_sources["directory_rules"] if "directory_rules" in log_sources else None
        if raw_rules is None:
            rules = list(defaults.directory_rules)
        if isinstance(raw_rules, Sequence) and not isinstance(raw_rules, (str, bytes)):
            for raw in raw_rules:
                if not isinstance(raw, Mapping):
                    continue
                directory = _components(raw.get("directory", ""))
                if directory:
                    rules.append(DirectoryRule(_extension(raw.get("extension", "")), directory))
        ignored = log_sources["ignored_extensions"] if "ignored_extensions" in log_sources else None
        if ignored is None:
            ignored_set = defaults.ignored_extensions
            ignored = ()
        elif not isinstance(ignored, Sequence) or isinstance(ignored, (str, bytes)):
            ignored = ()
        if "ignored_extensions" in log_sources:
            ignored_set = frozenset(_extension(item) for item in ignored)
        raw_paths = log_sources["archive_paths"] if "archive_paths" in log_sources else None
        paths = list(defaults.archive_paths) if raw_paths is None else []
        if isinstance(raw_paths, Sequence) and not isinstance(raw_paths, (str, bytes)):
            for raw in raw_paths:
                value = raw.get("path") if isinstance(raw, Mapping) else raw
                if value is None:
                    continue
                text = str(value).replace("\\", "/").lower()
                if isinstance(raw, Mapping) and text.endswith((".tar.gz", ".tgz", ".tar", ".zip", ".rar", ".7z")):
                    continue
                candidate = _components(value)
                if candidate:
                    paths.append(candidate)
        if not paths and raw_paths:
            paths = list(cls.legacy_default().archive_paths)
        raw_patterns = log_sources.get("file_patterns", ())
        patterns = ()
        if isinstance(raw_patterns, Sequence) and not isinstance(raw_patterns, (str, bytes)):
            patterns = tuple(str(item).strip() for item in raw_patterns if str(item).strip())
        raw_recursive = log_sources.get("recursive_archive_paths", ())
        recursive_paths = []
        if isinstance(raw_recursive, Sequence) and not isinstance(raw_recursive, (str, bytes)):
            for value in raw_recursive:
                candidate = _components(value)
                if candidate:
                    recursive_paths.append(candidate)
        sort_pattern = str(log_sources.get("file_sort_timestamp_pattern") or "")
        return cls(
            tuple(rules), ignored_set, tuple(paths), patterns,
            tuple(recursive_paths), sort_pattern,
        )

    def resolve_log_roots(
        self, base_root: Any, *, allow_immediate_wrappers: bool = False
    ) -> tuple[Path, ...]:
        """在指定根目录下查找配置声明的日志路径，兼容外层压缩包的包装目录。"""
        base = Path(base_root)
        try:
            base_resolved = base.resolve()
        except OSError:
            base_resolved = base.absolute()
        result, seen = [], set()
        for components in self.archive_paths:
            candidates = [base.joinpath(*components)]
            exact_exists = candidates[0].is_dir()
            if allow_immediate_wrappers and not exact_exists and ".." not in components:
                try:
                    wrappers = sorted(
                        (child for child in base.iterdir() if child.is_dir() and not is_non_qnx_log(child.name) and not is_extraction_directory(child)),
                        key=lambda path: (path.name.casefold(), path.name),
                    )
                except OSError:
                    wrappers = []
                candidates.extend(wrapper.joinpath(*components) for wrapper in wrappers)

            for candidate in candidates:
                try:
                    resolved = candidate.resolve()
                except OSError:
                    resolved = candidate.absolute()
                if resolved != base_resolved and base_resolved not in resolved.parents:
                    continue
                if not resolved.is_dir():
                    continue
                key = str(resolved).casefold()
                if key not in seen:
                    seen.add(key)
                    result.append(resolved)

        if self.recursive_archive_paths and base_resolved.is_dir():
            for dirpath, dirnames, _filenames in os.walk(base_resolved):
                prune_analyzer_directories(dirpath, dirnames)
                dirnames[:] = [name for name in dirnames if not is_non_qnx_log(name)]
                current = Path(dirpath)
                try:
                    rel_components = _components(str(current.relative_to(base_resolved)))
                except ValueError:
                    continue
                if not rel_components:
                    continue
                matched = False
                for target in self.recursive_archive_paths:
                    if len(rel_components) >= len(target) and rel_components[-len(target):] == target:
                        matched = True
                        break
                if matched:
                    key = str(current).casefold()
                    if key not in seen:
                        seen.add(key)
                        result.append(current)
                    # 匹配后将该目录作为日志根目录，停止向下搜索同一规则。
                    dirnames[:] = []
        return tuple(result)

    @staticmethod
    def _file_extension(path: Any) -> str:
        name = Path(str(path).replace("\\", "/")).name
        suffix = Path(name).suffix
        return suffix.casefold()

    def _ignored(self, path: Any) -> bool:
        return self._file_extension(path) in self.ignored_extensions

    def accept_directory_file(self, path: Any, *, explicit_root: bool = False) -> bool:
        if self._ignored(path):
            return False
        if self.file_patterns and not any(
            fnmatch.fnmatch(Path(path).name.casefold(), pattern.casefold())
            for pattern in self.file_patterns
        ):
            return False
        extension = self._file_extension(path)
        parent = _components(str(path).replace("\\", "/").rsplit("/", 1)[0])
        if explicit_root and parent and parent[-1] == "pack":
            # 保留显式选择 pack 目录的入口，并遵守忽略扩展名规则。
            return extension in {rule.extension for rule in self.directory_rules} or extension in {".log", ".gz", ""}
        return any(
            extension == rule.extension and len(parent) >= len(rule.directory)
            and parent[-len(rule.directory):] == rule.directory
            for rule in self.directory_rules
        )

    def accept_direct_file(self, path: Any) -> bool:
        """判断直接选中的文件能否读取，直接选择和目录扫描的准入规则有所不同。"""
        if self._ignored(path):
            return False
        extension = self._file_extension(path)
        return any(rule.extension == extension for rule in self.directory_rules)
