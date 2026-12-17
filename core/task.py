from PyQt5.QtCore import QThread, pyqtSignal
import time
from .extractor import Extractor
from .scanner import LogScanner
from .log_source_policy import LogSourcePolicy
from .host_adapter import HostAdapterRegistry
from .analyzer import Analyzer
from config.project_profile import ProjectProfile

class AnalyzeTask(QThread):
    status=pyqtSignal(str); progress=pyqtSignal(int); scanned=pyqtSignal(object)
    result=pyqtSignal(object); error=pyqtSignal(str); finished_ok=pyqtSignal()

    def __init__(self, source, config, device=""):
        super().__init__()
        self.source=source
        self._profile_backed = isinstance(config, ProjectProfile)
        if isinstance(config, ProjectProfile):
            self.profile = config
            self.config = config.to_legacy_dict()
        else:
            # 旧调用方仍可修改传入字典，主机身份单独保存为只读快照。
            self.profile = ProjectProfile.from_config(config)
            self.config = config
        self.device = device
        self.log_source_policy = (
            LogSourcePolicy.from_log_sources(self.profile.log_sources)
            if self._profile_backed else LogSourcePolicy.legacy_default()
        )
        self.host_adapter = HostAdapterRegistry.for_profile(self.profile)
        self.stop_requested=False
        self.outcome = None
        self.scan_result = None
        self.source_lease = None
    def take_source_lease(self):
        lease, self.source_lease = self.source_lease, None
        return lease
    def stop(self):
        self.stop_requested=True
    def run(self):
        extractor = None
        try:
            cfg=dict(self.config)
            cfg["_product_event_naming"] = self.host_adapter.product_event_naming
            started = time.perf_counter()
            self.status.emit("准备输入...")
            extractor = Extractor(self.status.emit)
            sources = extractor.prepare(self.source, cfg, self.log_source_policy)
            scanner=LogScanner(policy=self.log_source_policy)
            scan=scanner.scan(sources,progress=lambda d,_: self.status.emit(f"扫描目录: {d}"),should_stop=lambda:self.stop_requested)
            self.scan_result = scan
            self.scanned.emit(scan)
            if self.stop_requested: return
            analyzer = Analyzer(
                cfg, status=self.status.emit, progress=self.progress.emit,
                should_stop=lambda: self.stop_requested,
            )
            result = analyzer.run(scan.files)
            if self.stop_requested:
                self.outcome = "cancelled"
                return
            stats = dict(getattr(result, "stats", {}) or {})
            # 统计输入准备、扫描和分析的总耗时。
            stats["elapsed_seconds"] = time.perf_counter() - started
            stats["elapsed_scope"] = "end_to_end"
            result.stats = stats
            self.outcome = "success"
            if extractor is not None:
                self.source_lease = extractor.take_source_lease()
            self.result.emit(result)
            self.finished_ok.emit()
        except Exception as e:
            self.outcome = "error"
            self.error.emit(str(e))
        finally:
            if self.outcome is None and self.stop_requested:
                self.outcome = "cancelled"
            if extractor is not None:
                extractor.cleanup()
