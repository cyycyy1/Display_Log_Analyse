"""统一用完整版 7-Zip 列出成员、解压归档和逐行读取压缩日志。"""

from dataclasses import dataclass
import io
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess


class ExtractionError(RuntimeError):
    """压缩包无效或解压失败。"""


class SevenZipUnavailable(ExtractionError):
    """找不到或无法启动完整的 7-Zip。"""


def executable():
    """优先使用系统安装目录，避免从日志所在的当前目录加载程序。"""
    folders = [Path(os.environ[key]) / "7-Zip" for key in
               ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")
               if os.environ.get(key)]
    folders.extend(Path(p.strip('"')) for p in os.get_exec_path())
    for folder in folders:
        if not folder.is_absolute():
            continue
        if os.name == "nt":
            if (folder / "7z.exe").is_file() and (folder / "7z.dll").is_file():
                return folder / "7z.exe"
        else:
            for name in ("7zz", "7z"):
                if (folder / name).is_file() and os.access(folder / name, os.X_OK):
                    return folder / name
    raise SevenZipUnavailable("未找到完整版 7-Zip。请安装 7-Zip，或将包含 7z.exe 和 7z.dll 的目录加入 PATH。")


def _start(path, command, *options, stderr=subprocess.PIPE):
    path = Path(path).absolute()
    args = [executable(), command, "-y", "-sccUTF-8", "-bsp0", "-bd", "-p-"]
    if path.suffix.lower() == ".zip":
        # 未标注 UTF-8 的车机 ZIP 使用中文代码页。
        args.extend(["-tzip", "-mcp=936"])
    elif path.suffix.lower() == ".7z":
        args.append("-t7z")
    elif path.suffix.lower() in (".gz", ".tgz"):
        args.append("-tgzip")
    elif path.suffix.lower() == ".bz2":
        args.append("-tbzip2")
    elif path.suffix.lower() == ".tar":
        args.append("-ttar")
    args.extend([*options, "--", path])
    try:
        return subprocess.Popen(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=stderr,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        raise SevenZipUnavailable(f"无法启动 7-Zip，请检查安装目录和权限。{exc}") from exc


def _check(path, code, error=b""):
    if code:
        detail = error.decode("utf-8", "replace").strip()[-600:]
        raise ExtractionError(f"7-Zip 处理 {path} 失败（退出码 {code}），请检查文件是否完整或加密。{detail}")


def _run(path, *args):
    with _start(path, *args) as process:
        data, error = process.communicate()
        _check(path, process.returncode, error)
        return data


class _Output(io.RawIOBase):
    """用管道读取二进制内容。读到末尾时核对退出码，提前关闭时回收进程。"""

    def __init__(self, path, *options):
        self.path = path
        self.process = _start(path, "x", "-so", *options, stderr=subprocess.DEVNULL)

    def readable(self):
        return True

    def readinto(self, buf):
        count = self.process.stdout.readinto(buf)
        if not count and buf:
            _check(self.path, self.process.wait())
        return count

    def close(self):
        if not self.closed and hasattr(self, "process"):
            self.process.stdout.close()
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait()
        super().close()


def open_binary(path, *options):
    return io.BufferedReader(_Output(path, *options), buffer_size=128 * 1024)


@dataclass(frozen=True)
class Member:
    name: str
    size: int
    directory: bool


def _member(fields, tar):
    name = fields.get("Path", "").replace("\\", "/")
    if fields.get("Encrypted") == "+":
        raise ExtractionError(f"不支持加密的压缩包成员 {name}")
    attrs = fields.get("Attributes", "")
    mode = fields.get("Mode", "")
    if (any(fields.get(k) for k in ("Symbolic Link", "Hard Link", "Reparse Point"))
            or re.search(r"(?:^|\s)[lbcps][rwx-]{3}", attrs)
            or mode and mode[0] not in "-d"):
        raise ExtractionError(f"压缩包包含不支持的成员类型: {name}")
    # QNX 的 TAR 包以 /sysinfo 开头，按相对路径处理，禁止盘符和网络路径。
    if tar and not name.startswith("//"):
        name = name.removeprefix("/")
    parts = [p for p in name.split("/") if p and p != "."]
    if tar and name == "." and fields.get("Folder") == "+":
        return Member(".", 0, True)
    if (not parts or name.startswith("/") or any(
            p.endswith((" ", ".")) or ":" in p or PureWindowsPath(p).is_reserved()
            for p in parts)):
        raise ExtractionError(f"压缩包内路径越界或无效: {name}")
    directory = fields.get("Folder") == "+" or attrs.startswith("D") or mode.startswith("d")
    try:
        size = int(fields.get("Size", ""))
    except ValueError as exc:
        raise ExtractionError(f"无法确认压缩包成员大小: {name}") from exc
    if size < 0:
        raise ExtractionError(f"压缩包成员大小无效: {name}")
    return Member("/".join(parts), size, directory)


def members(path, *, max_members=None, max_total_bytes=None, max_member_bytes=None,
            skip_duplicates=False, status=None):
    """解压到磁盘时允许跳过重名成员，单日志流仍拒绝重名以避免拼接内容。"""
    data = _run(path, "l", "-slt", "-ba").decode("utf-8-sig").replace("\r", "")
    entries = []
    seen = {}
    count = 0
    total = 0
    for block in data.strip("\n").split("\n\n"):
        if not block:
            continue
        fields = {}
        for line in block.split("\n"):
            key, sep, value = line.partition(" = ")
            if not sep or key in fields:
                raise ExtractionError(f"压缩包成员信息无效: {path}")
            fields[key] = value
        entry = _member(fields, Path(path).suffix.lower() == ".tar")
        # 重名成员同样参与校验和限额统计。
        count += 1
        total += entry.size
        if max_members is not None and count > max_members:
            raise ExtractionError(f"压缩包成员数量超过限制: {path}")
        if max_member_bytes is not None and entry.size > max_member_bytes:
            raise ExtractionError(f"压缩包成员大小超过限制: {path}: {entry.name}")
        if max_total_bytes is not None and total > max_total_bytes:
            raise ExtractionError(f"压缩包解压大小超过限制: {path}")
        key = entry.name.casefold()
        previous = seen.get(key)
        if previous is not None:
            if not skip_duplicates or previous.directory != entry.directory:
                raise ExtractionError(f"压缩包包含重复目标路径: {path}: {entry.name}")
            if status:
                status(f"跳过同名成员 {entry.name}，保留先出现的 {previous.name}")
            continue
        seen[key] = entry
        entries.append(entry)
    return entries


def extract(path, out, entries, status=None):
    """在独立工作目录中展开，核对文件完整性后由调用方发布。"""
    out = Path(out).absolute()
    out.mkdir(parents=True, exist_ok=True)
    # Windows 无法创建超过 255 个 UTF-16 码元的文件名，按原有规则单独保存。
    fallbacks = {}
    if Path(path).suffix.lower() == ".zip":
        for entry in entries:
            if not entry.directory and len(Path(entry.name).name.encode("utf-16-le")) > 510:
                suffix = Path(entry.name).suffix
                suffix = suffix if len(suffix) < 32 else ""
                fallbacks[entry.name] = out / f"_UNREADABLE_NAME_{len(fallbacks) + 1}{suffix}"
    exclude = ["-x!" + os.path.normpath(name) for name in fallbacks]
    # 与清单一致，已写入的同名文件由 7-Zip 直接跳过。
    _run(path, "x", "-aos", "-spd", f"-o{out}", *exclude)
    for name, target in fallbacks.items():
        with open_binary(path, "-spd", "-i!" + os.path.normpath(name)) as stream, target.open("xb") as dest:
            shutil.copyfileobj(stream, dest)
        if status:
            status(f"文件名过长，已另存为 {target.name}")
    root = out.resolve()
    for item in out.rglob("*"):
        if item.is_symlink() or item.is_junction() or not item.resolve().is_relative_to(root):
            raise ExtractionError(f"压缩包包含不安全的链接: {item}")
    for entry in entries:
        item = fallbacks.get(entry.name, out / entry.name)
        if entry.directory:
            valid = item.is_dir()
        else:
            valid = item.is_file() and item.stat().st_size == entry.size
        if not valid:
            raise ExtractionError(f"解压后文件缺失或大小不符: {entry.name}")
