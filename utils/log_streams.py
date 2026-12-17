"""通过 7-Zip 透明读取只含一份日志的压缩包。"""

import io
from pathlib import Path

from utils import seven_zip


def open_log_binary(path):
    """压缩数据从管道逐行读取，普通文件直接打开。"""
    suffix = Path(path).suffix.lower()
    if suffix in (".zip", ".7z"):
        files = [m for m in seven_zip.members(path) if not m.directory]
        if len(files) != 1:
            raise ValueError(f"{path}: expected exactly one {suffix[1:]} member, found {len(files)}")
        if suffix == ".7z" and files[0].size >= 1024 ** 3:
            raise ValueError(f"{path} 的单份日志大小达到 1 GiB 限制")
    elif suffix not in (".gz", ".bz2"):
        return open(path, "rb")
    return seven_zip.open_binary(path)


def open_log_text(path, *, encoding="utf-8", errors="ignore"):
    return io.TextIOWrapper(open_log_binary(path), encoding=encoding, errors=errors)
