import bz2
import gzip
from pathlib import Path
from datetime import datetime
from services.raw_log_dataset import CurrentRawLogDataset


def test_time_filter_uses_source_order_across_timestamp_rollback(tmp_path):
    log = tmp_path / "1.log"
    log.write_text(
        "2026-07-20 19:05:00.000 a\n"
        "2026-07-20 19:46:00.000 b\n"
        "2026-07-20 19:06:00.000 c\n"
        "2026-07-20 19:07:00.000 d\n",
        encoding="utf-8",
    )
    ds = CurrentRawLogDataset(tmp_path)
    ds.set_source([log])
    files = ds.apply_time_range(datetime(2026,7,20,19,5), datetime(2026,7,20,19,6))
    text = files[0].read_text(encoding="utf-8")
    assert "19:05:00" in text
    assert "19:46:00" in text
    # 19:46 是原始顺序中第一个达到结束时间的记录，因此筛选在这里停止；
    # 后面的时间回退到 19:06 不会被重新排序或“捞回来”。
    assert "19:06:00" not in text


def test_time_filter_reads_compressed_sources(tmp_path):
    # 筛选时必须解压 .bz2 日志，直接读取压缩字节会丢失时间信息。
    body = (
        "2026-09-04 09:30:00.000 before window\n"
        "2026-09-04 09:31:00.000 inside window\n"
        "2026-09-04 09:33:00.000 at end\n"
    ).encode("utf-8")
    plain = tmp_path / "slog2_latest.txt"
    plain.write_bytes(body)
    gz = tmp_path / "slog2_000001.txt.gz"
    gz.write_bytes(gzip.compress(body))
    bz = tmp_path / "slog2_000002.txt.bz2"
    bz.write_bytes(bz2.compress(body))

    for source in (plain, gz, bz):
        ds = CurrentRawLogDataset(tmp_path / f"work_{source.suffix.lstrip('.')}")
        ds.set_source([source])
        files = ds.apply_time_range(
            datetime(2026, 9, 4, 9, 31), datetime(2026, 9, 4, 9, 33)
        )
        assert files, f"{source.name} produced no time-filtered output"
        text = files[0].read_text(encoding="utf-8")
        assert "inside window" in text, source.name
        assert "at end" in text, source.name
        assert "before window" not in text, source.name
