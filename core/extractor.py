from pathlib import Path
from collections.abc import Mapping
from contextlib import contextmanager
import filecmp
import fnmatch
import json
import os
import re
import shutil
import tempfile
from utils import seven_zip
from utils.seven_zip import ExtractionError, SevenZipUnavailable
from .log_source_policy import LogSourcePolicy, is_non_qnx_log
from .source_lease import ManagedSourceLease
from .generated_paths import (
    EXTRACTION_MARKER,
    EXTRACTION_PREFIX,
    is_extraction_directory,
    is_legacy_analyzer_directory,
    prune_analyzer_directories,
)


class OutputConflict(ExtractionError):
    """同名目录不可安全复用时，保留原目录并提示用户。"""


class Extractor:
    """将输入统一转换为日志文件或目录列表，保留外层目录和 QNXRunInfo 压缩包内的日志。"""

    PACK_OUTPUT = "解压日志"
    LOG_EXTENSIONS = {".gz", ".log", ".txt", ".bz2", ".7z"}
    STRONG_LOG_DIR_NAMES = {"slog2", "pack"}
    _SEQUENCE_RE = re.compile(r"^(\d+)(?:_|-|\s)")
    _MAX_LOGICAL_ARCHIVE_MEMBERS = 4096
    _MAX_LOGICAL_ARCHIVE_BYTES = 4 * 1024 * 1024 * 1024
    _MAX_LOGICAL_ARCHIVE_MEMBER_BYTES = 1024 * 1024 * 1024
    _MAX_PACK_ARCHIVE_MEMBERS = 32
    _MAX_PACK_LOG_BYTES = 256 * 1024 * 1024

    def __init__(self, status=None):
        self.status = status or (lambda _: None)
        self._source_lease = ManagedSourceLease(self.status)
        self.extracted_roots = []

    def _find_main_archives(self, root, archive_name):
        """查找压缩包时跳过工具生成的目录。"""
        if is_legacy_analyzer_directory(root):
            return []
        matches = []
        archive_name = archive_name or "QNXRunInfo.tar.gz"
        basename = Path(archive_name).name.casefold()
        for current, dirnames, filenames in os.walk(root):
            prune_analyzer_directories(current, dirnames)
            dirnames[:] = [name for name in dirnames if not is_non_qnx_log(name)]
            for name in filenames:
                candidate = Path(current) / name
                if name.casefold() == basename and candidate.relative_to(root).match(archive_name):
                    matches.append(candidate)
        return matches

    @staticmethod
    def _file_stamp(path):
        stat = path.stat()
        return [stat.st_size, stat.st_mtime_ns]

    @classmethod
    def _inventory(cls, root):
        """记录本层文件，后续单独解压的嵌套包有自己的记录。"""
        files = {}
        for current, dirs, names in os.walk(root):
            prune_analyzer_directories(current, dirs)
            for name in names:
                path = Path(current) / name
                if path != root / EXTRACTION_MARKER:
                    files[path.relative_to(root).as_posix()] = cls._file_stamp(path)
        return files

    @staticmethod
    def _restore_missing(root, work, previous):
        """核对旧版解压结果，只补齐缺少的文件，不覆盖用户文件。"""
        missing = []
        directories = []
        for item in work.rglob("*"):
            relative = item.relative_to(work)
            target = root / relative
            if item.is_symlink() or item.is_junction() or target.is_symlink() or target.is_junction():
                raise OutputConflict(f"无法安全补齐链接路径 {relative}")
            if item.is_dir():
                if target.exists() and not target.is_dir():
                    raise OutputConflict(f"同名文件阻止创建目录 {target}")
                directories.append(target)
            elif not target.exists():
                missing.append((item, target))
            elif relative.as_posix() not in previous or not filecmp.cmp(item, target, shallow=False):
                raise OutputConflict(f"同名文件内容不一致，未覆盖 {target}")
        for directory in directories:
            directory.mkdir(parents=True, exist_ok=True)
        for item, target in missing:
            with item.open("rb") as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            shutil.copystat(item, target)
        return len(missing)

    @contextmanager
    def _output(self, archive):
        """新建同名目录，或在旧版目录中补齐原先跳过的成员。"""
        archive = Path(archive).absolute()
        stem = archive.name[:-7] if archive.name.lower().endswith(".tar.gz") else archive.stem
        if not stem.strip(" .") or stem != stem.rstrip(" ."):
            raise ExtractionError(f"无法使用压缩包名称创建目录 {archive.name}")
        root = archive.with_name(stem)
        marker = root / EXTRACTION_MARKER
        signature = [archive.name, *self._file_stamp(archive)]
        existing = root.exists() or root.is_symlink()
        if existing:
            try:
                record = json.loads(marker.read_text(encoding="utf-8"))
                valid = (
                    not root.is_symlink() and not root.is_junction() and not marker.is_symlink()
                    and isinstance(record, dict) and record.get("archive") == signature
                    and record.get("files") == self._inventory(root)
                )
            except (OSError, ValueError):
                valid = False
            if not valid:
                raise OutputConflict(f"同名目录或文件已存在，无法确认解压内容一致。请先移走或重命名 {root}")
            if record.get("complete") is True:
                self.status(f"复用已解压目录 {root}")
                yield root, None
                self.extracted_roots.append(root)
                return

        try:
            staging = tempfile.TemporaryDirectory(prefix=EXTRACTION_PREFIX, dir=archive.parent)
        except OSError as exc:
            raise ExtractionError(f"无法在 {archive.parent} 创建解压目录，请检查写入权限和可用空间（{exc}）") from exc
        with staging as directory:
            work = Path(directory)
            yield root, work
            if signature[1:] != self._file_stamp(archive):
                raise ExtractionError(f"解压期间压缩包发生变化，请重新分析 {archive}")
            if existing:
                count = self._restore_missing(root, work, record["files"])
                self.status(f"已在 {root} 补齐 {count} 个文件")
            info = {"archive": signature, "files": self._inventory(root if existing else work), "complete": True}
            with (work / EXTRACTION_MARKER).open("x", encoding="utf-8") as fp:
                json.dump(info, fp, ensure_ascii=False)
            if existing:
                (work / EXTRACTION_MARKER).replace(marker)
            else:
                if root.exists() or root.is_symlink():
                    raise OutputConflict(f"解压目录已存在，未覆盖 {root}")
                work.rename(root)
        self.extracted_roots.append(root)

    def _unpack(self, archive, **limits):
        with self._output(archive) as (root, out):
            if out is not None:
                self._extract_archive(archive, out, **limits)
        return root

    def take_source_lease(self):
        """转交会话资源，持久保存的解压目录不加入清理列表。"""
        lease, self._source_lease = self._source_lease, None
        return lease

    def cleanup(self):
        """释放会话资源，保留已解压的文件。"""
        lease, self._source_lease = self._source_lease, None
        if lease is not None:
            lease.release()

    def _detect_type(self, path, configured):
        p = Path(path)
        if p.is_dir():
            return "extracted"
        name = p.name.lower()
        if name.endswith(".tar.gz") or name.endswith(".tgz"):
            return "tar"
        if name.endswith(".rar"):
            return "rar"
        if name.endswith(".zip"):
            return "zip"
        if name.endswith(".7z"):
            return "7z"
        return configured

    @staticmethod
    def _is_unextracted_multi_file_archive(path: Path) -> bool:
        """判断多选文件是否包含需要单独解包的整包文件。单日志压缩文件可直接读取。"""
        name = path.name.lower()
        if name.endswith((".tar.gz", ".tgz", ".rar")):
            return True
        if name.endswith((".zip", ".7z")):
            return sum(not item.directory for item in seven_zip.members(path)) != 1
        return False

    @contextmanager
    def _contents(self, archive, **limits):
        """解开外层 GZIP 时限制中间文件大小，完成后仅清理本次工作目录。"""
        archive = Path(archive)
        limits.update(skip_duplicates=True, status=self.status)
        if not archive.name.lower().endswith((".tar.gz", ".tgz")):
            yield archive, seven_zip.members(archive, **limits)
            return
        with tempfile.TemporaryDirectory(prefix=EXTRACTION_PREFIX, dir=archive.parent) as work:
            tar = Path(work) / "payload.tar"
            limit = limits.get("max_total_bytes")
            if limit is not None:
                # 为 TAR 头、补齐块和扩展属性预留空间。
                limit += 1024 * 1024 + limits["max_members"] * 4096
            with seven_zip.open_binary(archive) as stream, tar.open("xb") as dest:
                while chunk := stream.read(1024 * 1024):
                    if limit is not None and dest.tell() + len(chunk) > limit:
                        raise ExtractionError(f"压缩包解压大小超过限制: {archive}")
                    dest.write(chunk)
            try:
                entries = seven_zip.members(tar, **limits)
            except SevenZipUnavailable:
                raise
            except ExtractionError as exc:
                raise ExtractionError(f"{archive}: {exc}") from exc
            yield tar, entries

    def _extract_archive(self, path, out, **limits):
        with self._contents(path, **limits) as (source, entries):
            seven_zip.extract(source, out, entries, self.status)

    @staticmethod
    def _positive_limit(value, default, maximum):
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            parsed = default
        if parsed <= 0:
            parsed = default
        return min(parsed, maximum)

    @staticmethod
    def _path_components(value):
        return tuple(
            part.casefold()
            for part in str(value or "").replace("\\", "/").split("/")
            if part and part != "."
        )

    def _find_declared_archive(self, roots, relative_path):
        expected = self._path_components(relative_path)
        if not expected or ".." in expected:
            raise ExtractionError(f"logical archive path 无效: {relative_path}")
        archive_name = expected[-1]
        for root in roots:
            root = Path(root)
            if not root.exists() or not root.is_dir():
                continue
            matches = []
            for current, dirnames, filenames in os.walk(root):
                prune_analyzer_directories(current, dirnames)
                dirnames[:] = [name for name in dirnames if not is_non_qnx_log(name)]
                for filename in filenames:
                    if filename.casefold() != archive_name:
                        continue
                    candidate = Path(current) / filename
                    try:
                        relative = candidate.relative_to(root)
                    except ValueError:
                        continue
                    parts = tuple(part.casefold() for part in relative.parts)
                    if len(parts) >= len(expected) and parts[-len(expected):] == expected:
                        matches.append(candidate)
            if matches:
                matches.sort(key=lambda path: str(path).casefold())
                return matches[0]
        return None

    def _resolve_extracted_directory(self, root, relative_path):
        expected = self._path_components(relative_path)
        exact = Path(root).joinpath(*expected)
        if exact.is_dir():
            return exact
        matches = []
        for current, dirnames, _filenames in os.walk(root):
            prune_analyzer_directories(current, dirnames)
            candidate = Path(current)
            try:
                relative = candidate.relative_to(root)
            except ValueError:
                continue
            parts = tuple(part.casefold() for part in relative.parts)
            if len(parts) >= len(expected) and parts[-len(expected):] == expected:
                matches.append(candidate)
        if len(matches) != 1:
            raise ExtractionError(
                f"logical log root 未找到或不唯一: {relative_path}"
            )
        return matches[0]

    @staticmethod
    def _matches_any(name, patterns):
        folded = str(name).casefold()
        return any(fnmatch.fnmatch(folded, str(pattern).casefold()) for pattern in patterns)

    @contextmanager
    def _pack_output(self, archive, member_name, rule):
        """同一 pack 目录共用一个输出目录，每个压缩包单独记录来源和文件清单。"""
        parent = archive.absolute().parent
        if parent.name.casefold() != str(rule.get("pack_directory", "pack")).casefold():
            with self._output(archive) as output:
                yield output
            return

        root = parent / self.PACK_OUTPUT
        marker = root / EXTRACTION_MARKER
        signature = self._file_stamp(archive)
        try:
            if root.is_symlink() or root.is_junction() or marker.is_symlink():
                raise OutputConflict(f"解压目录包含链接，未写入 {root}")
            existing = root.exists()
            if existing:
                info = json.loads(marker.read_text(encoding="utf-8"))
                if not isinstance(info, dict) or not isinstance(info.get("pack"), dict):
                    raise OutputConflict(f"同名目录并非轮转日志目录，未覆盖 {root}")
            else:
                info = {"pack": {}}
        except (OSError, ValueError) as exc:
            raise OutputConflict(f"无法核对已有目录，未覆盖 {root}") from exc

        record = info["pack"].get(archive.name)
        if record is not None:
            files = record.get("files") if isinstance(record, dict) else None
            if (not isinstance(files, dict) or record.get("stamp") != signature or member_name not in files
                    or not all(self._matches_pack_file(root, name, stamp) for name, stamp in files.items())):
                raise OutputConflict(f"压缩包或已解压日志有变化，请核对 {archive} 和 {root}")
            yield root, None
        else:
            with tempfile.TemporaryDirectory(prefix=EXTRACTION_PREFIX, dir=parent) as folder:
                work = Path(folder)
                yield root, work
                if self._file_stamp(archive) != signature:
                    raise OutputConflict(f"解压期间压缩包发生变化，请重新分析 {archive}")
                files = self._inventory(work)
                info["pack"][archive.name] = {"stamp": signature, "files": files}
                if existing:
                    self._restore_missing(root, work, {})
                with (work / EXTRACTION_MARKER).open("x", encoding="utf-8") as fp:
                    json.dump(info, fp, ensure_ascii=False)
                if existing:
                    (work / EXTRACTION_MARKER).replace(marker)
                else:
                    work.rename(root)
        if root not in self.extracted_roots:
            self.extracted_roots.append(root)

    @classmethod
    def _matches_pack_file(cls, root, name, stamp):
        path = root / name
        return (
            path.resolve().is_relative_to(root.resolve())
            and path.is_file() and cls._file_stamp(path) == stamp
        )

    def _extract_single_pack_log(self, archive_path, rule):
        archive_path = Path(archive_path)
        if is_non_qnx_log(archive_path.name):
            return None
        if archive_path.stat().st_size == 0:
            self.status(f"警告: 忽略空 pack archive: {archive_path}")
            return None
        max_members = self._positive_limit(
            rule.get("max_pack_members"), 8, self._MAX_PACK_ARCHIVE_MEMBERS
        )
        max_bytes = self._positive_limit(
            rule.get("max_pack_member_bytes"),
            128 * 1024 * 1024,
            self._MAX_PACK_LOG_BYTES,
        )
        member_pattern = rule.get("pack_member_pattern", "*.log")
        try:
            if not archive_path.name.lower().endswith((".tar.gz", ".tgz")):
                raise ExtractionError("轮转包必须是 TAR.GZ 或 TGZ")
            with self._contents(
                archive_path, max_members=max_members,
                max_total_bytes=max_bytes, max_member_bytes=max_bytes,
            ) as (tar, members):
                files = [m for m in members if not m.directory and not is_non_qnx_log(m.name)]
                if len(files) != 1:
                    raise ExtractionError(
                        f"pack archive 必须恰好包含 1 个日志成员，实际 {len(files)}"
                    )
                member = files[0]
                member_name = Path(member.name).name
                if not self._matches_any(member_name, (member_pattern,)):
                    raise ExtractionError(f"成员名不匹配日志规则: {member.name}")
                archive_sequence = self._SEQUENCE_RE.match(archive_path.name)
                member_sequence = self._SEQUENCE_RE.match(member_name)
                if (
                    archive_sequence is None
                    or member_sequence is None
                    or archive_sequence.group(1) != member_sequence.group(1)
                ):
                    raise ExtractionError("pack archive 与日志成员 sequence 不一致")
                with self._pack_output(archive_path, member_name, rule) as (root, destination):
                    if destination is not None:
                        # 只将匹配序号的日志放到公共目录，附加文件按原相对路径保留。
                        expanded = tar.parent / "expanded"
                        seven_zip.extract(tar, expanded, members)
                        (expanded / member.name).rename(destination / member_name)
                        if any(not m.directory and m != member for m in members):
                            if root.name == self.PACK_OUTPUT:
                                extras = destination / "附加文件" / archive_path.name
                                extras.parent.mkdir(parents=True, exist_ok=True)
                                expanded.rename(extras)
                            else:
                                for item in expanded.iterdir():
                                    item.rename(destination / item.name)
                return root / member_name
        except (OutputConflict, SevenZipUnavailable):
            raise
        except (OSError, EOFError, ExtractionError) as exc:
            self.status(f"警告: 忽略无效 pack archive {archive_path}: {exc}")
            return None

    def _materialize_log_root_sources(self, log_root, rule, *, pack_only=False):
        """按同一套规则读取已展开或压缩包内的 qnxlogs 目录，并提取 pack 中的日志。"""
        log_root = Path(log_root)
        root_patterns = tuple(rule.get("root_patterns", ("[0-9]*.log",)))
        current_patterns = tuple(rule.get("current_patterns", ()))
        by_sequence = {}
        current = []
        candidates = () if pack_only else sorted(log_root.iterdir(), key=lambda item: item.name.casefold())
        for path in candidates:
            if not path.is_file() or is_non_qnx_log(path.name) or path.stat().st_size == 0:
                continue
            sequence = self._SEQUENCE_RE.match(path.name)
            if sequence and self._matches_any(path.name, root_patterns):
                by_sequence.setdefault(int(sequence.group(1)), path)
            elif current_patterns and self._matches_any(path.name, current_patterns):
                current.append(path)

        pack_directory = log_root / str(rule.get("pack_directory", "pack"))
        pack_pattern = str(rule.get("pack_pattern", "*.tar.gz"))
        if pack_directory.is_dir():
            archives = sorted(
                (path for path in pack_directory.iterdir()
                 if path.is_file() and fnmatch.fnmatch(path.name.casefold(), pack_pattern.casefold())),
                key=lambda path: (
                    int(self._SEQUENCE_RE.match(path.name).group(1))
                    if self._SEQUENCE_RE.match(path.name) else float("inf"),
                    path.name.casefold(),
                ),
            )
            for packed in archives:
                sequence_match = self._SEQUENCE_RE.match(packed.name)
                if sequence_match is None:
                    self.status(f"警告: 忽略无 sequence 的 pack archive: {packed}")
                    continue
                sequence = int(sequence_match.group(1))
                # 同一轮转日志同时存在于根目录和 pack 时，优先使用根目录文件。
                if sequence in by_sequence:
                    continue
                logical = self._extract_single_pack_log(packed, rule)
                if logical is not None:
                    by_sequence[sequence] = logical

        return [by_sequence[key] for key in sorted(by_sequence)] + sorted(
            current, key=lambda path: path.name.casefold()
        )

    def _materialize_logical_archives(self, roots, config):
        log_sources = config.get("log_sources", {}) or {}
        rules = log_sources.get("logical_archives", ())
        if not isinstance(rules, (list, tuple)):
            return []
        result = []
        for rule in rules:
            if not isinstance(rule, Mapping):
                continue
            archive_path = self._find_declared_archive(roots, rule.get("path", ""))
            if archive_path is None:
                continue
            max_members = self._positive_limit(
                rule.get("max_members"), 1024, self._MAX_LOGICAL_ARCHIVE_MEMBERS
            )
            max_total_bytes = self._positive_limit(
                rule.get("max_total_bytes"),
                2 * 1024 * 1024 * 1024,
                self._MAX_LOGICAL_ARCHIVE_BYTES,
            )
            max_member_bytes = self._positive_limit(
                rule.get("max_member_bytes"),
                512 * 1024 * 1024,
                self._MAX_LOGICAL_ARCHIVE_MEMBER_BYTES,
            )
            self.status(f"解压 logical log archive: {archive_path.name}...")
            package_root = self._unpack(
                archive_path,
                max_members=max_members,
                max_total_bytes=max_total_bytes,
                max_member_bytes=max_member_bytes,
            )
            log_root = self._resolve_extracted_directory(
                package_root, rule.get("log_root", "")
            )

            result.extend(self._materialize_log_root_sources(log_root, rule))
        return result

    def _materialize_expanded_log_sources(self, source, config):
        """按配置处理已展开的 qnxlogs 目录。"""
        log_sources = config.get("log_sources", {}) or {}
        rules = log_sources.get("expanded_log_sources", ())
        if not isinstance(rules, (list, tuple)):
            return None

        source = Path(source)
        source_parts = self._path_components(source)
        result = []
        matched = False
        for rule in rules:
            if not isinstance(rule, Mapping):
                continue
            # 显式选择已解压目录时，只读取直属日志，避免重复扫描附加文件。
            if (source.name == self.PACK_OUTPUT
                    and source.parent.name.casefold() == str(rule.get("pack_directory", "pack")).casefold()
                    and (source / EXTRACTION_MARKER).is_file()):
                return sorted(
                    (p for p in source.glob("*.log") if p.is_file() and self._SEQUENCE_RE.match(p.name)),
                    key=lambda p: (int(self._SEQUENCE_RE.match(p.name).group(1)), p.name.casefold()),
                )
            # 直接选择 pack 时不引入上一级的当前日志。
            if source.name.casefold() == str(rule.get("pack_directory", "pack")).casefold():
                if any(source.glob(str(rule.get("pack_pattern", "*.tar.gz")))):
                    return self._materialize_log_root_sources(source.parent, rule, pack_only=True)
            expected = self._path_components(rule.get("path_suffix", ""))
            if not expected or len(source_parts) < len(expected):
                continue
            if source_parts[-len(expected):] != expected:
                continue
            matched = True
            result.extend(self._materialize_log_root_sources(source, rule))
        return result if matched else None

    def _prepare_single_pack_log_archive(self, source, config):
        """对单独选中的日志压缩包应用 pack 规则。"""
        rules = (config.get("log_sources", {}) or {}).get("expanded_log_sources", ())
        if not isinstance(rules, (list, tuple)):
            return None
        source = Path(source)
        for rule in rules:
            if not isinstance(rule, Mapping):
                continue
            pattern = str(rule.get("pack_pattern", "*.tar.gz"))
            if not fnmatch.fnmatch(source.name.casefold(), pattern.casefold()):
                continue
            if self._SEQUENCE_RE.match(source.name) is None:
                continue
            log = self._extract_single_pack_log(source, rule)
            if log is None:
                raise ExtractionError(f"压缩包中没有有效的单个日志文件: {source}")
            return [log]
        return None

    def _collect_log_sources(self, roots, config, policy, *, wrapper_roots=()):
        combined = self._materialize_logical_archives(roots, config)
        try:
            ordinary = self._find_log_sources(
                roots, config, policy, wrapper_roots=wrapper_roots
            )
        except ExtractionError:
            if not combined:
                raise
            ordinary = []
        return combined + [path for path in ordinary if path not in combined]

    def prepare(self, source, config, log_source_policy=None):
        policy = log_source_policy or LogSourcePolicy.legacy_default()
        # 支持多选日志文件。对配置中声明的 pack 压缩包逐个应用单日志
        # 解压规则，其余输入交给 Scanner 去重。
        if isinstance(source, (list, tuple)):
            paths = [Path(p) for p in source if str(p)]
            if not paths:
                raise ExtractionError("未选择任何日志文件")
            invalid = [p for p in paths if not p.exists() or not p.is_file()]
            if invalid:
                raise ExtractionError("输入日志文件不存在: " + ", ".join(str(p) for p in invalid))
            # 用户多选时，文件对话框返回顺序不一定等于日志实际顺序。
            # 与目录扫描保持一致：优先按文件名开头的序号排序。
            seq_re = re.compile(r"^(\d+)(?:_|-|\s)")
            def _key(p):
                m = seq_re.match(p.name)
                if m:
                    return (0, int(m.group(1)), p.name.lower(), str(p).lower())
                return (1, float("inf"), p.name.lower(), str(p).lower())
            prepared = []
            unextracted = []
            for path in sorted(paths, key=_key):
                selected_pack = self._prepare_single_pack_log_archive(path, config)
                if selected_pack is not None:
                    prepared.extend(selected_pack)
                elif self._is_unextracted_multi_file_archive(path):
                    unextracted.append(path)
                else:
                    prepared.append(path)
            if unextracted:
                raise ExtractionError(
                    "以下文件是未解压的压缩包，当前配置不支持直接读取：\n"
                    + "\n".join(str(path) for path in unextracted)
                )
            return prepared

        source = Path(source)
        if not source.exists():
            raise ExtractionError(f"输入不存在: {source}")

        # 单个日志可以直接读取，QNXRunInfo.tar.gz 仍按整包处理。
        if source.is_file():
            lower_name = source.name.lower()
            selected_pack = self._prepare_single_pack_log_archive(source, config)
            if selected_pack is not None:
                return selected_pack
            if not lower_name.endswith((".tar.gz", ".tgz", ".zip", ".rar", ".7z")):
                # 单文件输入允许无扩展名日志，例如：
                # 1_2026-07-20-11-34-50 / 2026-07-20-11-34-50
                # 目录扫描仍按 LOG_EXTENSIONS 过滤，只有用户明确选择的单文件
                # 才走这里，从而不会扩大目录扫描范围。
                return [source]

        extract_cfg = config.get("extract", {})
        input_type = self._detect_type(source, extract_cfg.get("input_type", "zip"))

        if input_type == "extracted":
            expanded = self._materialize_expanded_log_sources(source, config)
            if expanded is not None:
                return expanded
            out = source
        else:
            out = self._unpack(source)

        # 内层日志仍排在外层日志之前，重复分析时跳过已经生成的子目录。
        main_archive = extract_cfg.get("main_archive", "QNXRunInfo.tar.gz")
        source_roots = [self._unpack(path) for path in self._find_main_archives(out, main_archive)]
        source_roots.append(out)
        if input_type == "extracted":
            return self._collect_log_sources(source_roots, config, policy)

        # 在所有已知目录中查找配置额外指定的 tar.gz 包。
        for item in config.get("extract_archives", []):
            rel = item.get("path", "")
            for root in list(source_roots):
                archive = root / rel
                if not archive.exists() or not archive.is_file():
                    continue
                if not is_non_qnx_log(rel):
                    source_roots.append(self._unpack(archive))

        return self._collect_log_sources(
            source_roots, config, policy, wrapper_roots=(out,)
        )

    def _add_unique(self, items, seen, path):
        path = Path(path)
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path.absolute())
        if key not in seen:
            seen.add(key)
            items.append(path)

    def _find_log_sources(self, roots, config, policy=None, wrapper_roots=()):
        """遍历所有输入目录，收集可用的日志目录和文件，保持顺序并去重。"""
        sources = []
        seen = set()
        policy = policy or LogSourcePolicy.legacy_default()
        wrapper_root_keys = set()
        for wrapper_root in wrapper_roots:
            try:
                wrapper_root_keys.add(str(Path(wrapper_root).resolve()).casefold())
            except OSError:
                wrapper_root_keys.add(str(Path(wrapper_root).absolute()).casefold())

        for raw_root in roots:
            root = Path(raw_root)
            if root.is_file():
                if root.suffix.lower() in self.LOG_EXTENSIONS:
                    self._add_unique(sources, seen, root)
                continue
            if not root.exists() or not root.is_dir():
                continue
            if is_legacy_analyzer_directory(root):
                continue

            # 普通目录里偶然出现日志文件时，不自动把该目录当成日志根目录。
            root_name = root.name.lower()
            if root_name in self.STRONG_LOG_DIR_NAMES:
                self._add_unique(sources, seen, root)
            # 允许用户直接选择独立的 pack 目录。
            elif root_name == "pack":
                self._add_unique(sources, seen, root)
            else:
                # 显式选择的目录下直接包含日志时，按该目录本身扫描。
                direct_log_files = []
                try:
                    for child in root.iterdir():
                        if not child.is_file() or is_non_qnx_log(child.name):
                            continue
                        suffix = child.suffix.lower()
                        if suffix in self.LOG_EXTENSIONS or suffix == "":
                            direct_log_files.append(child)
                except OSError:
                    direct_log_files = []
                if direct_log_files:
                    self._add_unique(sources, seen, root)

            # 合并配置中明确指定的路径。
            for rel in config.get("extra_dirs", []):
                p = root / rel
                if p.is_dir():
                    self._add_unique(sources, seen, p)

            for rel in config.get("extract", {}).get("fallback_log_dirs", []):
                p = root / rel
                if p.is_dir():
                    self._add_unique(sources, seen, p)

            try:
                root_key = str(root.resolve()).casefold()
            except OSError:
                root_key = str(root.absolute()).casefold()
            for p in policy.resolve_log_roots(
                root,
                allow_immediate_wrappers=root_key in wrapper_root_keys,
            ):
                self._add_unique(sources, seen, p)

            # 兼容旧版 search_pattern，只接受末级目录符合要求的路径。
            pattern = config.get("extract", {}).get("search_pattern")
            if pattern:
                for p in root.glob(pattern):
                    if is_non_qnx_log(p.relative_to(root)):
                        continue
                    if any(is_extraction_directory(parent) for parent in (p, *p.parents) if root in parent.parents):
                        continue
                    if not p.is_dir():
                        continue
                    if p.name.lower() == "slog2" or (p.name.lower() == "pack" and p.parent.name.lower() == "slog2"):
                        self._add_unique(sources, seen, p)

        if not sources:
            root_text = ", ".join(str(Path(r)) for r in roots)
            raise ExtractionError(f"未找到任何日志目录或日志文件，扫描路径: {root_text}")
        return sources

    # 兼容直接调用 _find_root 的旧代码。
    def _find_root(self, root, config):
        return self._find_log_sources([root], config)
