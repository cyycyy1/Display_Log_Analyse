from __future__ import annotations

import sys
from pathlib import Path


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def resource_root() -> Path:
    """返回应用程序只读资源所在的根目录。"""
    if frozen():
        return Path(sys._MEIPASS).resolve()
    return Path(__file__).resolve().parents[1]


def app_root() -> Path:
    """返回源码目录或可执行文件所在的可写目录。"""
    if frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def resource_path(*parts) -> Path:
    return resource_root().joinpath(*parts)


def app_path(*parts) -> Path:
    return app_root().joinpath(*parts)
