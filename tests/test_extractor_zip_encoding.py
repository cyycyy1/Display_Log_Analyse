"""验证真实 ZIP 的中文文件名和路径安全检查。"""
import zipfile

import pytest

from core.extractor import Extractor, ExtractionError


@pytest.mark.parametrize("encoding", ["gbk", "utf-8"])
def test_extract_zip_chinese_name(tmp_path, encoding):
    archive = tmp_path / "中文 日志.zip"
    name = "config/中文设备配置.json"
    encoded = name.encode(encoding)
    placeholder = "a" * len(encoded)
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(name if encoding == "utf-8" else placeholder, b"ok")
    if encoding == "gbk":
        # 将本地文件头和中央目录中的等长占位符替换成没有 UTF-8 标志的 GBK 字节。
        archive.write_bytes(archive.read_bytes().replace(placeholder.encode(), encoded))
    Extractor()._unpack(archive)
    assert (archive.with_suffix("") / name).read_bytes() == b"ok"


@pytest.mark.parametrize("name", ["../../evil.json", "D:/evil", "sub/../evil", "file:stream"])
def test_reject_unsafe_zip_paths(tmp_path, name):
    archive = tmp_path / "logs.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(name, b"bad")
    with pytest.raises(ExtractionError):
        Extractor()._unpack(archive)
    assert not archive.with_suffix("").exists()
    assert not (tmp_path / "evil").exists()


def test_overlong_zip_name_keeps_both_files(tmp_path):
    archive = tmp_path / "logs.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("config/" + "长" * 300 + ".json", b"payload")
        z.writestr("config/a.json", b"other")
    warnings = []
    out = Extractor(status=warnings.append)._unpack(archive)
    assert (out / "_UNREADABLE_NAME_1.json").read_bytes() == b"payload"
    assert (out / "config/a.json").read_bytes() == b"other"
    assert any("文件名过长" in message for message in warnings)
