"""识别工具生成的解压目录，防止扫描上级目录时重复读取。"""

from pathlib import Path
import re

EXTRACTION_MARKER = ".dla_extracted.json"
EXTRACTION_PREFIX = "dla_unpack_"
_EXTRACTION_NAME = re.compile(rf"{EXTRACTION_PREFIX}[a-z0-9_]{{8}}", re.IGNORECASE)


def is_extraction_directory(path):
    path = Path(path)
    return _EXTRACTION_NAME.fullmatch(path.name) is not None or (path / EXTRACTION_MARKER).is_file()


LEGACY_ANALYZER_DIRECTORY_NAMES = frozenset({
    "temp_unzip",
    "temp_unzip_qnxruninfo_extract",
})


def is_legacy_analyzer_directory(path_or_name):
    name = getattr(path_or_name, "name", path_or_name)
    return str(name).casefold() in LEGACY_ANALYZER_DIRECTORY_NAMES


def prune_analyzer_directories(parent, dirnames):
    """就地过滤 os.walk 的目录列表，跳过新旧版本的解压目录。"""
    dirnames[:] = [
        name for name in dirnames
        if not is_legacy_analyzer_directory(name) and not is_extraction_directory(Path(parent) / name)
    ]
