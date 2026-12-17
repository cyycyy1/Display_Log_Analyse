import gc
import zipfile

from archive_samples import write_7z
import pytest

from utils.log_streams import open_log_text
from utils.seven_zip import ExtractionError


def _write_zip(path, members):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, payload in members:
            archive.writestr(name, payload)
    return path


def test_reads_the_single_member_as_text(tmp_path):
    path = _write_zip(tmp_path / "one.zip", [("one.txt", "line1\nline2\n")])
    with open_log_text(path) as stream:
        assert stream.read() == "line1\nline2\n"


def test_supports_line_iteration_like_the_other_log_openers(tmp_path):
    path = _write_zip(tmp_path / "one.zip", [("one.txt", "a\nb\nc\n")])
    with open_log_text(path) as stream:
        assert [line.rstrip("\n") for line in stream] == ["a", "b", "c"]


def test_a_multi_member_zip_is_an_archive_not_a_compressed_log(tmp_path):
    # 压缩包有多个成员时不能只读取首个成员，否则会漏掉日志。
    path = _write_zip(tmp_path / "two.zip", [("a.txt", "a"), ("b.txt", "b")])
    with pytest.raises(ValueError, match="exactly one zip member"):
        open_log_text(path)


def test_directory_entries_do_not_count_as_members(tmp_path):
    path = tmp_path / "dir.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("logs/", "")
        archive.writestr("logs/only.txt", "payload")
    with open_log_text(path) as stream:
        assert stream.read() == "payload"


def test_an_empty_zip_is_rejected(tmp_path):
    path = tmp_path / "empty.zip"
    with zipfile.ZipFile(path, "w"):
        pass
    with pytest.raises(ValueError, match="exactly one zip member"):
        open_log_text(path)


def test_a_corrupt_zip_raises_rather_than_returning_garbage(tmp_path):
    path = tmp_path / "broken.zip"
    path.write_bytes(b"this is not a zip file at all")
    with pytest.raises(ExtractionError):
        open_log_text(path)


def test_undecodable_bytes_follow_the_requested_error_policy(tmp_path):
    path = tmp_path / "binary.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("one.txt", b"ok\xff\xfebad")
    with open_log_text(path, errors="ignore") as stream:
        assert "ok" in stream.read()


def test_closing_releases_the_archive_handle(tmp_path):
    # 只关闭文本包装器会遗漏 ZIP 压缩包句柄，在 Windows 上会阻止文件删除。
    path = _write_zip(tmp_path / "one.zip", [("one.txt", "payload")])
    stream = open_log_text(path)
    stream.read()
    stream.close()
    gc.collect()
    path.unlink()  # 若文件仍被占用，Windows 会抛出 PermissionError。
    assert not path.exists()


def test_a_rejected_zip_does_not_leak_its_handle(tmp_path):
    path = _write_zip(tmp_path / "two.zip", [("a.txt", "a"), ("b.txt", "b")])
    with pytest.raises(ValueError):
        open_log_text(path)
    gc.collect()
    path.unlink()
    assert not path.exists()


def test_reads_the_single_member_as_text_7z(tmp_path):
    path = write_7z(tmp_path / "one.7z", [("one.txt", "line1\nline2\n")])
    with open_log_text(path) as stream:
        assert stream.read() == "line1\nline2\n"


def test_supports_line_iteration_like_the_other_log_openers_7z(tmp_path):
    path = write_7z(tmp_path / "one.7z", [("one.txt", "a\nb\nc\n")])
    with open_log_text(path) as stream:
        assert [line.rstrip("\n") for line in stream] == ["a", "b", "c"]


def test_a_multi_member_7z_is_an_archive_not_a_compressed_log(tmp_path):
    # 不能只读取第一个成员，否则会静默漏掉其他日志。
    path = write_7z(tmp_path / "two.7z", [("a.txt", "a"), ("b.txt", "b")])
    with pytest.raises(ValueError, match="exactly one 7z member"):
        open_log_text(path)


def test_directory_entries_do_not_count_as_members_7z(tmp_path):
    path = write_7z(tmp_path / "dir.7z", [("logs", None), ("logs_real/only.txt", "payload")])
    with open_log_text(path) as stream:
        assert stream.read() == "payload"


def test_an_empty_7z_is_rejected(tmp_path):
    path = tmp_path / "empty.7z"
    write_7z(path, [])
    with pytest.raises(ValueError, match="exactly one 7z member"):
        open_log_text(path)


def test_a_corrupt_7z_raises_rather_than_returning_garbage(tmp_path):
    path = tmp_path / "broken.7z"
    path.write_bytes(b"this is not a 7z file at all")
    with pytest.raises(ExtractionError):
        open_log_text(path)


def test_undecodable_bytes_follow_the_requested_error_policy_7z(tmp_path):
    path = tmp_path / "binary.7z"
    write_7z(path, [("one.txt", b"ok\xff\xfebad")])
    with open_log_text(path, errors="ignore") as stream:
        assert "ok" in stream.read()


def test_closing_releases_the_archive_handle_7z(tmp_path):
    # 提前关闭文本流时也必须回收 7-Zip 进程。
    path = write_7z(tmp_path / "one.7z", [("one.txt", "payload")])
    stream = open_log_text(path)
    stream.read()
    stream.close()
    gc.collect()
    path.unlink()  # 如果句柄仍然打开，Windows 会拒绝删除文件。
    assert not path.exists()


def test_a_rejected_7z_does_not_leak_its_handle(tmp_path):
    path = write_7z(tmp_path / "two.7z", [("a.txt", "a"), ("b.txt", "b")])
    with pytest.raises(ValueError):
        open_log_text(path)
    gc.collect()
    path.unlink()
    assert not path.exists()
    assert not path.exists()


@pytest.mark.parametrize("suffix", [".gz", ".bz2"])
def test_stream_compressed_log_and_report_crc_error(tmp_path, suffix):
    import bz2
    import gzip

    compressor = gzip if suffix == ".gz" else bz2
    path = tmp_path / ("轮转 日志" + suffix)
    data = compressor.compress(b"one\ntwo\n")
    path.write_bytes(data)
    with open_log_text(path) as stream:
        assert list(stream) == ["one\n", "two\n"]
    path.write_bytes(data[:-5])
    with pytest.raises(ExtractionError, match="7-Zip"):
        with open_log_text(path) as stream:
            stream.read()
    path.unlink()
