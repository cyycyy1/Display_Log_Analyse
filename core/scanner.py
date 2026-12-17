from dataclasses import dataclass, field
from pathlib import Path
import os
import re
import hashlib
from datetime import datetime
from .log_source_policy import LogSourcePolicy, is_non_qnx_log
from .generated_paths import (
    is_legacy_analyzer_directory,
    prune_analyzer_directories,
)
from utils.log_streams import open_log_binary
from utils.seven_zip import ExtractionError


@dataclass
class ScanResult:
    root: Path
    folders: list = field(default_factory=list)
    files: list = field(default_factory=list)
    size: int = 0
    types: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    duplicates: list = field(default_factory=list)


class LogScanner:
    EXTENSIONS = {".gz", ".log"}
    # 按文件名开头的序号排列日志，忽略文件名中的时间。
    _SEQUENCE_RE = re.compile(r"^(\d+)(?:_|-|\s)")

    def __init__(self, policy=None):
        self.policy = policy if policy is not None else LogSourcePolicy.legacy_default()

    def _file_sort_key(self, path):
        """按数值比较日志序号，例如 9 排在 10 之前。无序号文件使用备用排序规则。"""
        name = Path(path).name
        match = self._SEQUENCE_RE.match(name)
        if match:
            return (0, int(match.group(1)), name.lower(), str(Path(path)).lower())
        pattern = self.policy.file_sort_timestamp_pattern
        if pattern:
            ts_match = re.search(pattern, name)
            if ts_match:
                key = ts_match.group(1) if ts_match.groups() else ts_match.group(0)
                return (1, key, name.lower(), str(Path(path)).lower())
        return (2, name.lower(), name.lower(), str(Path(path)).lower())

    def scan(self, roots, progress=None, should_stop=None):
        roots = [Path(r) for r in roots]
        result = ScanResult(roots[0] if roots else Path("."))
        folder_seen = set()
        file_seen = set()

        def add_file(p):
            try:
                key = str(p.resolve())
            except OSError:
                key = str(p.absolute())
            if key in file_seen:
                return
            file_seen.add(key)
            try:
                result.files.append(p)
                result.size += p.stat().st_size
                ext = p.suffix.lower().lstrip(".")
                result.types[ext] = result.types.get(ext, 0) + 1
            except OSError as e:
                result.errors.append(f"{p}: {e}")

        for base in roots:
            if should_stop and should_stop():
                return result
            if not base.exists():
                continue

            # 单个文件也可作为扫描入口。
            if base.is_file():
                # “选择日志文件”支持无扩展名日志，但仍过滤明显不是日志的扩展名。
                # 目录扫描与单文件选择保持一致。
                if self.policy.accept_direct_file(base):
                    add_file(base)
                if progress:
                    progress(str(base), None)
                continue

            if is_legacy_analyzer_directory(base):
                continue

            # 先收集目录树中的全部文件，再按确定的序号顺序处理。
            candidates = []
            for root, dirnames, names in os.walk(base):
                if should_stop and should_stop():
                    return result
                root_path = Path(root)
                # 从父目录扫描时跳过工具的解压目录，解压结果由分析任务单独传入。
                prune_analyzer_directories(root_path, dirnames)
                dirnames[:] = [name for name in dirnames if not is_non_qnx_log(name)]
                folder_seen.add(str(root_path))
                for name in names:
                    if is_non_qnx_log(name):
                        continue
                    p = root_path / name
                    # 目录作为输入时，日志可能直接放在所选目录根部，
                    # 且部分 显示屏 日志没有扩展名。与“选择日志文件”保持一致：
                    # 根目录下的无扩展名文件也应作为日志识别；
                    # 子目录仍只扫描已知日志扩展名，避免把目录中的普通文件误当日志。
                    is_root_file = root_path == base
                    # 扫描规则由日志来源策略决定。显式选择 pack 时，即使外层目录布局不同也按日志根目录处理。
                    if not self.policy.accept_directory_file(
                        p, explicit_root=(root_path == base and root_path.name.casefold() == "pack")
                    ):
                        continue
                    candidates.append(p)
                if progress:
                    progress(str(root_path), None)

            candidates.sort(key=self._file_sort_key)
            for p in candidates:
                if should_stop and should_stop():
                    return result
                add_file(p)

        # 按内容去重，避免重复处理压缩包内外的同一份日志。
        unique_files = []
        unique_size = 0
        unique_types = {}
        hash_seen = {}
        file_sizes = {}
        size_counts = {}
        for p in result.files:
            if should_stop and should_stop():
                return result
            try:
                size = p.stat().st_size
            except OSError:
                continue
            file_sizes[p] = size
            size_counts[size] = size_counts.get(size, 0) + 1

        def retain_file(p, size):
            nonlocal unique_size
            unique_files.append(p)
            unique_size += size
            ext = p.suffix.lower().lstrip(".")
            unique_types[ext] = unique_types.get(ext, 0) + 1

        for p in result.files:
            if should_stop and should_stop():
                return result
            size_known = p in file_sizes
            size = file_sizes.get(p)
            if size_known and size_counts[size] == 1:
                retain_file(p, size)
                continue
            try:
                sha256 = hashlib.sha256()
                with open(p, "rb") as fp:
                    while True:
                        chunk = fp.read(1024 * 1024)
                        if not chunk:
                            break
                        sha256.update(chunk)
                digest = sha256.hexdigest()
            except OSError as e:
                result.errors.append(f"{p}: {e}")
                continue

            first = hash_seen.get(digest)
            if first is not None:
                duplicate_size = size
                if not size_known:
                    duplicate_size = p.stat().st_size if p.exists() else 0
                result.duplicates.append({
                    "path": p,
                    "duplicate_of": first,
                    "sha256": digest,
                    "size": duplicate_size,
                })
                continue

            hash_seen[digest] = p
            if not size_known:
                try:
                    size = p.stat().st_size
                except OSError:
                    size = 0
            retain_file(p, size)

        # 仅对同目录同名的压缩日志与解压副本比较解压后内容，避免遍历所有文件组合。
        by_name = {(p.parent, p.name.casefold()): p for p in unique_files}
        order = {p: i for i, p in enumerate(unique_files)}
        dropped = set()

        def decompressed_sha256(path):
            sha256 = hashlib.sha256()
            with open_log_binary(path) as fp:
                while True:
                    chunk = fp.read(1024 * 1024)
                    if not chunk:
                        break
                    sha256.update(chunk)
            return sha256.hexdigest()

        for p in unique_files:
            if should_stop and should_stop():
                return result
            if p in dropped or p.suffix.lower() not in (".gz", ".bz2"):
                continue
            twin = by_name.get((p.parent, p.stem.casefold()))
            if twin is None or twin is p or twin in dropped:
                continue
            try:
                if decompressed_sha256(p) != decompressed_sha256(twin):
                    continue
            except (OSError, ExtractionError) as e:
                result.errors.append(f"{p}: {e}")
                continue
            keep, drop = (p, twin) if order[p] < order[twin] else (twin, p)
            dropped.add(drop)
            result.duplicates.append({
                "path": drop,
                "duplicate_of": keep,
                "sha256": None,
                "size": file_sizes.get(drop, 0),
                "reason": "decompressed-content-match",
            })

        if dropped:
            unique_files = [p for p in unique_files if p not in dropped]
            unique_size = sum(file_sizes.get(p, 0) for p in unique_files)
            unique_types = {}
            for p in unique_files:
                ext = p.suffix.lower().lstrip(".")
                unique_types[ext] = unique_types.get(ext, 0) + 1

        result.files = unique_files
        result.size = unique_size
        result.types = unique_types
        result.folders = sorted(folder_seen)
        return result
