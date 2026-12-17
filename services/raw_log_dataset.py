from pathlib import Path
import shutil

from utils.log_streams import open_log_binary
from services.touch_trace_lines import line_datetime


class CurrentRawLogDataset:
    """管理时间筛选和轨迹共用的原始日志数据，保留原始读取顺序。"""

    # 筛选与轨迹使用同一个时间解析函数，保持边界一致。
    line_datetime = staticmethod(line_datetime)

    def __init__(self, base_dir):
        self.base_dir = Path(base_dir)
        self.work_dir = self.base_dir / "output" / "current_raw_dataset"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.files = []
        self.source_files = []
        self.time_start = None
        self.time_end = None
        self.enabled = False
        self._source_lease = None

    @staticmethod
    def _open(path):
        # 复用轨迹提取的压缩流读取方式，确保筛选前后可读取的格式一致。
        return open_log_binary(Path(path))

    def clear(self, keep_source=True):
        source_files = list(self.source_files) if keep_source else []
        if not keep_source:
            self.release_sources()
        self.files = []
        self.source_files = source_files
        self.time_start = None
        self.time_end = None
        self.enabled = False
        if self.work_dir.exists():
            shutil.rmtree(self.work_dir, ignore_errors=True)
        self.work_dir.mkdir(parents=True, exist_ok=True)

    def set_source(self, files, lease=None):
        old_lease = self._source_lease
        self._source_lease = lease
        self.source_files = [Path(f) for f in files if Path(f).is_file()]
        self.files = list(self.source_files)
        self.enabled = False
        self.time_start = None
        self.time_end = None
        if old_lease is not None and old_lease is not lease:
            old_lease.release()

    def acquire_source_lease(self):
        return self._source_lease.acquire() if self._source_lease is not None else None

    def release_sources(self):
        lease, self._source_lease = self._source_lease, None
        self.source_files = []
        self.files = []
        if lease is not None:
            lease.release()

    def apply_time_range(self, start_dt, end_dt):
        self.clear()
        self.source_files = [Path(f) for f in getattr(self, "source_files", []) if Path(f).is_file()]
        if not self.source_files:
            return []
        self.enabled = True
        self.time_start = start_dt
        self.time_end = end_dt
        started = False
        ended = False
        out_files = []
        for file_index, source in enumerate(self.source_files):
            if ended:
                break
            out_path = self.work_dir / f"{file_index:05d}_{source.stem}.log"
            wrote = False
            try:
                with self._open(source) as fp, out_path.open("wb") as out:
                    for raw_line in fp:
                        dt = self.line_datetime(raw_line)
                        if not started:
                            if dt is None or dt < start_dt:
                                continue
                            started = True
                        if started:
                            out.write(raw_line)
                            wrote = True
                        if started and dt is not None and dt >= end_dt:
                            ended = True
                            break
            except Exception:
                if out_path.exists():
                    out_path.unlink(missing_ok=True)
                raise
            if wrote:
                out_files.append(out_path)
            elif out_path.exists():
                out_path.unlink(missing_ok=True)
        self.files = out_files
        return list(self.files)

    def use_all(self):
        self.enabled = False
        self.time_start = None
        self.time_end = None
        self.files = list(self.source_files)
        if self.work_dir.exists():
            shutil.rmtree(self.work_dir, ignore_errors=True)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        return list(self.files)
