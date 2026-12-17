import logging
import os
import re
import sys
import traceback
from datetime import datetime, timedelta
from pathlib import Path
from PyQt5.QtWidgets import *
from PyQt5.QtCore import Qt, QThread, pyqtSignal, QDateTime
from PyQt5.QtGui import QColor
from ui.style import WINDOW_STYLE
from config.config_loader import ConfigError
from config.profile_registry import ProfileRegistry
from core.extractor import ExtractionError
from core.host_adapter import HostAdapterRegistry
from core.task import AnalyzeTask
from core.analyzer import Analyzer
from services.touch_trace_generator import TouchTraceGenerator
from services.product_service import ProductService
from services.raw_log_dataset import CurrentRawLogDataset
from utils.paths import app_root


class MenuComboBox(QComboBox):
    """沿用组合框的选择和键盘操作，按“选择路径”按钮的样式绘制。"""

    def __init__(self):
        super().__init__()
        self.setView(QListView())
        self.setItemDelegate(QStyledItemDelegate(self))

    def paintEvent(self, event):
        super().paintEvent(event)
        option = QStyleOption()
        option.initFrom(self)
        option.rect.setRect(self.width() - 18, (self.height() - 12) // 2, 12, 12)
        painter = QStylePainter(self)
        painter.drawPrimitive(QStyle.PE_IndicatorArrowDown, option)


def _install_gui_exception_hook():
    """记录界面槽函数未捕获的异常，避免 Qt 静默退出。"""
    def excepthook(exc_type, exc_value, exc_tb):
        text = ''.join(traceback.format_exception(exc_type, exc_value, exc_tb))
        try:
            base = app_root()
            log_dir = base / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / "gui_exception.log").write_text(text, encoding="utf-8")
        except Exception:
            pass
        try:
            QMessageBox.critical(None, "程序异常",
                                 "界面处理发生异常，详细错误已保存到 logs\\gui_exception.log。\n\n" + text[-6000:])
        except Exception:
            pass
    sys.excepthook = excepthook


class ProductInfoWidget(QWidget):
    """主机与全部屏幕的基本信息常驻，设备选择只筛选屏幕变更。"""
    FIELDS=(
        ('vendor','供应商'),
        ('size','尺寸'),
        ('type','类型'),
        ('hardware','硬件'),
        ('hardware_version','硬件版本'),
        ('software_version','软件版本'),
        ('tp_version','TP版本'),
        ('vendor_code','供应商代码'),
        ('software_internal_version','软件内部版本'),
        ('boot_version','BOOT版本'),
        ('upgrade_date','最近一次升级日期'),
        ('upgrade_method','升级方式'),
        ('instrument_tk_version','仪表屏 TK 版本'),
        ('ivi_tk_version','中控屏 TK 版本'),
        ('tcon_version','TCON Version'),
        ('osd_version','OSD Version'),
        ('serial_number','Serial Number'),
        ('part_number','零件号'),
        ('software_part_number','软件零件号'),
    )


    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        host_panel = QFrame()
        host_panel.setObjectName("panel")
        host_panel.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        host_layout = QVBoxLayout(host_panel)
        host_layout.setContentsMargins(14, 10, 14, 12)
        host_layout.setSpacing(8)
        title = QLabel("主机基本信息")
        title.setObjectName("heading")
        host_layout.addWidget(title)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.host_values = {}
        for key, label, stretch in (("part_number", "零件号", 2), ("display_config", "屏参", 3)):
            caption = QLabel(label)
            caption.setObjectName("hostCaption")
            value = QLabel()
            value.setTextFormat(Qt.PlainText)
            value.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
            value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            value.setAccessibleName(label)
            self.host_values[key] = value
            row.addWidget(caption)
            row.addWidget(value, stretch)
        host_layout.addLayout(row)
        layout.addWidget(host_panel)
        splitter = QSplitter(Qt.Vertical)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(10)
        layout.addWidget(splitter, 1)
        self.table, self.alert_label = self._section(splitter, "屏幕基本信息")
        self.change_table, self.change_count = self._section(splitter, "信息变更记录")
        self.change_table.setColumnCount(4)
        self.change_table.setHorizontalHeaderLabels(["时间", "设备", "状态", "变化内容"])
        self.change_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.change_table.horizontalHeader().setStretchLastSection(True)
        self.change_table.setWordWrap(True)
        self.change_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.update_info()
        splitter.setSizes([410, 184])

    @staticmethod
    def _section(splitter, title):
        panel = QFrame()
        panel.setObjectName("panel")
        splitter.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 10, 14, 10)
        heading = QHBoxLayout()
        label = QLabel(title)
        label.setObjectName("heading")
        heading.addWidget(label)
        note = QLabel()
        note.setObjectName("secondary")
        heading.addStretch()
        heading.addWidget(note)
        layout.addLayout(heading)
        table = QTableWidget()
        table.setMinimumHeight(68)
        table.verticalHeader().hide()
        table.verticalHeader().setMinimumSectionSize(26)
        table.verticalHeader().setDefaultSectionSize(27)
        table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        table.horizontalHeader().setMinimumSectionSize(105)
        table.setShowGrid(False)
        table.setAlternatingRowColors(True)
        table.setWordWrap(False)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        layout.addWidget(table)
        return table, note

    @staticmethod
    def _item(value):
        text = str(value) if value not in (None, "") else "—"
        item = QTableWidgetItem(text)
        item.setToolTip(text)
        return item

    def update_info(self, records=None, changes=None, host_info=None):
        for key, label in self.host_values.items():
            text = (host_info or {}).get(key, "-")
            label.setText(text)
            label.setToolTip(text)
        products = ProductService.build_multi(records or [])
        headers = ["产品属性"] + [p["label"] or p["device"] for p in products]

        self.alert_label.setText(f"全部设备 · {len(products)} 块屏幕" if products else "暂无屏幕信息")
        self.table.clearContents()
        self.table.setColumnCount(max(2, len(headers)))
        self.table.setHorizontalHeaderLabels(headers if products else ["产品属性", "全部设备"])
        self.table.setRowCount(len(self.FIELDS))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 178)
        for row, (key, label) in enumerate(self.FIELDS):
            self.table.setItem(row, 0, self._item(label))
            if not products:
                self.table.setItem(row, 1, self._item("-" if key == "vendor" else None))
            for column, product in enumerate(products, 1):
                self.table.setItem(row, column, self._item(product["info"].get(key)))
        for column in range(1, len(headers)):
            self.table.horizontalHeaderItem(column).setToolTip(headers[column])

        if changes is None:
            changes = ProductService.detect_changes(records or [])
        self.change_count.setText(f"{len(changes)} 条记录" if changes else "暂无变更")
        self.change_table.setRowCount(len(changes))
        for row, event in enumerate(changes):
            detail = "\n".join(f"{i['label']}  {i['old']} → {i['new']}" for i in event["items"])
            hardware = event["severity"] == "hardware"
            state = event["severity_text"]
            values = [event["timestamp"], event.get("device_label") or event["device"], state, detail]
            for col, value in enumerate(values):
                item = self._item(value)
                if col == 2:
                    item.setForeground(QColor("#AF5800" if hardware else "#0066C7"))
                self.change_table.setItem(row, col, item)


class TouchTraceTask(QThread):
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, files, host_type, tz, executable=None, time_start=None, time_end=None, adapter=None, source_hold=None, prebuilt_input=None):
        super().__init__()
        self.files = list(files)
        self.host_type = host_type
        self.tz = tz
        self.executable = executable
        self.time_start = time_start
        self.time_end = time_end
        self.adapter = adapter
        self.source_hold = source_hold
        # 已有轨迹文件的路径和匹配行数，可省去再次提取。
        self.prebuilt_input = prebuilt_input

    def run(self):
        try:
            result = TouchTraceGenerator().generate_sources(
                self.files, host_type=self.host_type, tz=self.tz,
                web_executable=self.executable,
                time_start=self.time_start, time_end=self.time_end, adapter=self.adapter,
                prebuilt_input=self.prebuilt_input,
            )
            self.succeeded.emit(result)
        except Exception as e:
            self.failed.emit(str(e))
        finally:
            if self.source_hold is not None:
                self.source_hold.release()
                self.source_hold = None


class TimeFilterTask(QThread):
    """后台截取原始日志并重新提取产品信息、变更和触摸轨迹。"""
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, dataset, start_dt, end_dt, config, source_hold=None):
        super().__init__()
        self.dataset = dataset
        self.start_dt = start_dt
        self.end_dt = end_dt
        self.config = dict(config)
        self.source_hold = source_hold

    def run(self):
        try:
            files = self.dataset.apply_time_range(self.start_dt, self.end_dt)
            self.config["_time_filtered"] = True
            analyzer = Analyzer(self.config, should_stop=self.isInterruptionRequested)
            result = analyzer.run(files)
            self.succeeded.emit({"files": files, "result": result})
        except Exception as e:
            self.failed.emit(str(e))
        finally:
            if self.source_hold is not None:
                self.source_hold.release()
                self.source_hold = None


def _parse_stats_timestamp(value):
    """将统计信息中带小数秒的时间字符串还原为 datetime。"""
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S.%f")
    except ValueError:
        return None


def _time_filtered_window_has_real_overlap(filtered, time_start, time_end):
    """检查筛选结果的实际时间范围是否与用户选择的区间相交，防止边界行造成假命中。"""
    stats = getattr(filtered, "stats", {}) or {}
    min_ts = _parse_stats_timestamp(stats.get("min_timestamp"))
    max_ts = _parse_stats_timestamp(stats.get("max_timestamp"))
    if min_ts is None or max_ts is None:
        return False
    return not (max_ts < time_start or min_ts > time_end)


class MainWindow(QMainWindow):
    BASE_DIR = app_root()
    # 分析覆盖所有符合策略的设备。设备下拉框用于筛选展示，“全部设备”不参与设备映射。
    ALL_DEVICES_LABEL = "全部设备"


    def __init__(self):
        super().__init__()
        _install_gui_exception_hook()
        self.setWindowTitle("屏幕触摸日志分析工具")
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1080, screen.width() - 40), min(950, screen.height() - 65))
        self.setAcceptDrops(True)
        self.setStyleSheet(WINDOW_STYLE)
        self.setMinimumHeight(550)
        self.current_profile = None
        self.config = {}
        self.source = None
        self.task = None
        self.last_scan = None
        self.last_result = None
        self.touch_task = None
        self.time_filter_task = None
        self._time_dataset_stale = False
        self._time_filtered_analysis_result = None
        self.current_raw_dataset = CurrentRawLogDataset(self.BASE_DIR)
        self._build()
        self._load_configs()

    def _build(self):
        widget = QWidget()
        self.setCentralWidget(widget)
        root = QVBoxLayout(widget)
        root.setContentsMargins(20, 14, 20, 14)
        root.setSpacing(10)
        heading = QHBoxLayout()
        title = QLabel("屏幕触摸日志分析")
        title.setObjectName("title")
        heading.addWidget(title)
        self.status = QLabel("等待选择日志")
        self.status.setObjectName("secondary")
        self.status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        heading.addWidget(self.status, 1)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedSize(125, 6)
        self.progress.setValue(0)
        heading.addWidget(self.progress)
        root.addLayout(heading)

        options = QFrame()
        options.setObjectName("panel")
        rows = QVBoxLayout(options)
        rows.setContentsMargins(14, 12, 14, 12)
        rows.setSpacing(10)
        root.addWidget(options)
        path_row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("拖入日志文件、文件夹或压缩包")
        self.input.setAcceptDrops(False)
        self.input.textEdited.connect(self._path_edited)
        self.select = QPushButton("选择路径  ")
        self.select_menu = QMenu(self.select)
        self.select_menu.addAction("选择压缩包", self.choose_archive)
        self.select_menu.addAction("选择日志目录", self.choose_folder)
        self.select_menu.addAction("选择日志文件", self.choose_file)
        self.select.setMenu(self.select_menu)
        path_row.addWidget(QLabel("日志路径"))
        path_row.addWidget(self.input, 1)
        path_row.addWidget(self.select)
        rows.addLayout(path_row)

        actions = QHBoxLayout()
        self.config_combo = MenuComboBox()
        self.config_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.config_combo.setMinimumWidth(120)
        self.config_combo.currentIndexChanged.connect(self.load_config)
        self.device_combo = MenuComboBox()
        self.device_combo.setToolTip("筛选屏幕变更并选择轨迹配置，始终显示主机变更及全部屏幕属性")
        self.device_combo.currentIndexChanged.connect(self._refresh_product_info)
        self.start = QPushButton("开始分析")
        self.start.setObjectName("primary")
        self.start.clicked.connect(self.start_task)
        self.stop = QPushButton("停止")
        self.stop.clicked.connect(self.stop_task)
        self.stop.setEnabled(False)
        self.touch_trace = QPushButton("生成触摸轨迹")
        self.touch_trace.setObjectName("trace")
        self.touch_trace.clicked.connect(self.generate_touch_trace)
        self.touch_trace.setEnabled(False)
        actions.addWidget(QLabel("主机配置"))
        actions.addWidget(self.config_combo, 3)
        actions.addSpacing(8)
        actions.addWidget(QLabel("设备"))
        actions.addWidget(self.device_combo, 2)
        actions.addStretch(1)
        for button in (self.start, self.stop, self.touch_trace):
            actions.addWidget(button)
        rows.addLayout(actions)

        time_row = QHBoxLayout()
        self.time_filter_enabled = QCheckBox("时间筛选")
        self.time_filter_enabled.toggled.connect(self._on_time_filter_toggled)
        self.time_start = QDateTimeEdit()
        self.time_end = QDateTimeEdit()
        time_row.addWidget(self.time_filter_enabled)
        time_row.addStretch()
        for name, editor in (("开始", self.time_start), ("结束", self.time_end)):
            editor.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
            editor.setCalendarPopup(True)
            editor.setEnabled(False)
            editor.dateTimeChanged.connect(self._mark_time_filter_stale)
            time_row.addWidget(QLabel(name))
            time_row.addWidget(editor, 1)
        self.time_start.dateTimeChanged.connect(self._sync_end_date_from_start)
        self.time_apply = QPushButton("应用")
        self.time_apply.setEnabled(False)
        self.time_apply.clicked.connect(self.apply_time_filter_async)
        self.time_clear = QPushButton("清除")
        self.time_clear.clicked.connect(self.clear_time_filter)
        time_row.addWidget(self.time_apply)
        time_row.addWidget(self.time_clear)
        rows.addLayout(time_row)
        self.range_note = QLabel()
        self.range_note.setObjectName("secondary")
        self.range_note.hide()
        rows.addWidget(self.range_note)
        self.product_info = ProductInfoWidget()
        root.addWidget(self.product_info, 1)
        self._set_time_bounds()

    def _set_time_bounds(self):
        stats = getattr(self.last_result, "stats", {})
        first = _parse_stats_timestamp(stats.get("min_timestamp"))
        last = _parse_stats_timestamp(stats.get("max_timestamp"))
        if last and last.microsecond:
            last += timedelta(seconds=1)
        now = datetime.now()
        self.time_start.setDateTime((first or now).replace(microsecond=0))
        self.time_end.setDateTime((last or now).replace(microsecond=0))

    def _path_edited(self, text):
        path = text.strip().strip('"')
        self.source = path
        self.input.setToolTip(path)
        if self.last_result is not None:
            self._reset_results()
        self.status.setText("等待分析")

    def _reset_results(self):
        self.last_scan = None
        self.last_result = None
        self.current_raw_dataset.release_sources()
        self.clear_time_filter()
        self.progress.setValue(0)
        self.touch_trace.setEnabled(False)
        self.status.setText("等待分析")

    def _set_busy(self, busy):
        for widget in (self.input, self.select, self.config_combo, self.device_combo,
                       self.start, self.time_filter_enabled, self.time_clear):
            widget.setEnabled(not busy)
        for widget in (self.time_start, self.time_end, self.time_apply):
            widget.setEnabled(not busy and self.time_filter_enabled.isChecked())
        self.setAcceptDrops(not busy)
        self.touch_trace.setEnabled(not busy and bool(self.current_raw_dataset.files))

    def _sync_end_date_from_start(self, start_dt):
        """同步结束时间的日期为开始日期，保留结束时间的时分秒。"""
        if not self.time_end.isEnabled():
            return
        end_dt = self.time_end.dateTime()
        if end_dt.date() == start_dt.date():
            return
        synced = QDateTime(start_dt.date(), end_dt.time())
        self.time_end.blockSignals(True)
        try:
            self.time_end.setDateTime(synced)
        finally:
            self.time_end.blockSignals(False)
        self._mark_time_filter_stale()


    def _mark_time_filter_stale(self, *_args):
        if self.time_filter_enabled.isChecked():
            self._time_dataset_stale = True
            dataset = self.current_raw_dataset
            active = f"{dataset.time_start} 至 {dataset.time_end}" if dataset.enabled else "全部时间"
            self.range_note.setText(f"修改后请点击“应用”   ·   当前显示 {active}")
            self.range_note.show()

    def _on_time_filter_toggled(self, enabled):
        for widget in (self.time_start, self.time_end, self.time_apply):
            widget.setEnabled(enabled)
        if enabled:
            self._mark_time_filter_stale()
        else:
            self.current_raw_dataset.use_all()
            self._time_dataset_stale = False
            self._time_filtered_analysis_result = None
            self.range_note.hide()
            self._refresh_product_info()
            self.touch_trace.setEnabled(self.start.isEnabled() and bool(self.current_raw_dataset.source_files))
            self.status.setText("已恢复全部时间范围")

    def clear_time_filter(self):
        was_enabled = self.time_filter_enabled.isChecked()
        self.time_filter_enabled.setChecked(False)
        self._set_time_bounds()
        if not was_enabled:
            self._time_filtered_analysis_result = None
            self._refresh_product_info()

    def apply_time_filter_async(self):
        if not self.start.isEnabled():
            return
        if not self.current_raw_dataset.source_files:
            self.status.setText("请先分析日志")
            return
        start = self.time_start.dateTime().toPyDateTime()
        end = self.time_end.dateTime().toPyDateTime()
        if start > end:
            self.range_note.setText("开始时间不能晚于结束时间")
            return
        self.time_filter_task = TimeFilterTask(self.current_raw_dataset, start, end, self.config)
        self.time_filter_task.source_hold = self.current_raw_dataset.acquire_source_lease()
        self.time_filter_task.succeeded.connect(self._on_time_filter_ready)
        self.time_filter_task.failed.connect(self._on_time_filter_failed)
        self.time_filter_task.finished.connect(lambda: self._set_busy(False))
        self._set_busy(True)
        self.status.setText("正在筛选日志…")
        self.time_filter_task.start()

    def _on_time_filter_ready(self, payload):
        filtered = payload["result"]
        files = payload["files"]
        start = self.time_start.dateTime().toPyDateTime()
        end = self.time_end.dateTime().toPyDateTime()
        matched = bool(files) and _time_filtered_window_has_real_overlap(filtered, start, end)
        self._time_filtered_analysis_result = filtered if matched else None
        self._time_dataset_stale = False
        self.current_raw_dataset.files = files if matched else []
        self.current_raw_dataset.enabled = True
        self.current_raw_dataset.time_start = start
        self.current_raw_dataset.time_end = end
        self.range_note.setText(f"已应用   {start}  至  {end}")
        self.range_note.show()
        self._refresh_product_info()
        if not matched:
            self.status.setText("时间筛选完成，但该时间范围内没有匹配的原始日志")
            QMessageBox.warning(self, "时间筛选", "该时间范围内没有匹配到任何原始日志，请调整时间范围。")
        else:
            self.status.setText(f"时间筛选完成，共 {len(files)} 个文件")

    def _on_time_filter_failed(self, msg):
        self._time_dataset_stale = True
        self.range_note.setText("筛选失败，请重新应用或清除筛选")
        self.status.setText("时间筛选失败")
        QMessageBox.warning(self, "时间筛选", msg)

    def _load_configs(self):
        self.config_combo.blockSignals(True)
        self.config_combo.clear()
        self.profile_registry = ProfileRegistry(())
        try:
            self.profile_registry = ProfileRegistry.discover(self.BASE_DIR / "config")
            for profile in self.profile_registry.profiles:
                self.config_combo.addItem(profile.display_name, profile.host_id)
        except ConfigError as exc:
            QMessageBox.critical(self, "配置错误", str(exc))
        finally:
            self.config_combo.blockSignals(False)
        self.load_config()

    def load_config(self):
        if self.last_result is not None:
            self._reset_results()
        profile = self.profile_registry.get(self.config_combo.currentData())
        self.start.setEnabled(profile is not None)
        if profile is None:
            self.current_profile = None
            self.config = {}
            self.device_combo.clear()
            return
        self._apply_profile(profile)
        self.rebuild_devices()

    def _apply_profile(self, profile):
        """同步更新主机配置及其可变字典副本。"""
        # 切换前记下设备标识，避免显示名或选项顺序变化时选错设备。
        self._pending_device_canonical = MainWindow._selected_device_canonical(self)
        self.current_profile = profile
        self.config = profile.to_legacy_dict()

    def _selected_device_canonical(self, config=None):
        """按当前设备映射将界面选项转换为设备标识。"""
        combo = getattr(self, "device_combo", None)
        if combo is None or not hasattr(combo, "currentText"):
            return ""
        label = combo.currentText()
        mapping = (config if config is not None else getattr(self, "config", {})) or {}
        mapping = mapping.get("device_mapping", {}) or {}
        return str(mapping.get(label, "") or "")

    def rebuild_devices(self):
        self.device_combo.blockSignals(True); self.device_combo.clear()
        mapping = self.config.get("device_mapping", {}) or {}
        configured = self.config.get("selectable_devices")
        if configured is None:
            devices = list(mapping.keys())
        else:
            devices = [str(device) for device in configured if str(device) in mapping]
        preserve = getattr(self, "_pending_device_canonical", None)
        if preserve is None:
            preserve = MainWindow._selected_device_canonical(self, self.config)
        # 未保存设备或找不到相应选项时，默认选择全部设备。
        display_items = [MainWindow.ALL_DEVICES_LABEL] + devices if devices else devices
        self.device_combo.addItems(display_items or [self.config.get("device","默认")])
        if devices:
            selected_index = next(
                (index for index, device in enumerate(display_items)
                 if str(mapping.get(device, "") or "") == str(preserve or "")),
                0,
            )
            self.device_combo.setCurrentIndex(selected_index)
        self._pending_device_canonical = None
        self.device_combo.blockSignals(False)

    def choose_archive(self):
        if not self.config:
            return
        p, _ = QFileDialog.getOpenFileName(
            self, "选择压缩包", "",
            "压缩包 (*.zip *.rar *.7z *.tar.gz *.tgz *.gz)"
        )
        if p:
            self.set_source(p)

    def choose_folder(self):
        if not self.config:
            return
        p = QFileDialog.getExistingDirectory(self, "选择日志目录")
        if p:
            self.set_source(p)

    def choose_file(self):
        if not self.config:
            return
        # 支持一次选择多个日志文件。使用原生文件选择器的多选能力，
        # 不改变原来的“选择日志文件”入口和窗口风格。
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择日志文件", "",
            "日志文件（含无扩展名） (*)"
        )
        if paths:
            self.set_source(paths)

    def set_source(self, p):
        if getattr(self, "last_result", None) is not None:
            self._reset_results()
        if hasattr(self.input, "setToolTip"):
            self.input.setToolTip("\n".join(map(str, p)) if isinstance(p, (list, tuple)) else str(p))
        # source 统一支持单路径或路径列表；多选日志时保留完整路径列表，
        # 后续 Scanner 会按日志文件名序号统一排序并去重。
        if isinstance(p, (list, tuple)):
            paths = [str(x) for x in p if str(x)]
            self.source = paths
            if len(paths) == 1:
                self.input.setText(paths[0])
                self.status.setText("状态：已选择 日志文件")
            elif paths:
                self.input.setText(f"已选择 {len(paths)} 个日志文件")
                self.status.setText(f"状态：已选择 {len(paths)} 个日志文件")
            return

        self.source = p
        self.input.setText(p)
        if os.path.isdir(p):
            kind = "日志目录"
        elif p.lower().endswith((".zip", ".rar", ".7z", ".tar.gz", ".tgz", ".gz")):
            kind = "压缩包"
        else:
            kind = "日志文件"
        self.status.setText(f"状态：已选择 {kind}")

    def dragEnterEvent(self,e):
        if e.mimeData().hasUrls():e.acceptProposedAction()

    def dropEvent(self,e):
        paths = []
        for u in e.mimeData().urls():
            p=u.toLocalFile()
            if os.path.isdir(p) or os.path.isfile(p):
                paths.append(p)
        if paths:
            self.set_source(paths if len(paths) > 1 else paths[0])
            e.acceptProposedAction()

    def start_task(self):
        if not self.source:
            QMessageBox.warning(self,"提示","请先选择有效输入"); return
        if isinstance(self.source, (list, tuple)):
            if not self.source or any(not os.path.exists(p) or not os.path.isfile(p) for p in self.source):
                QMessageBox.warning(self,"提示","所选日志文件中存在无效文件，请重新选择"); return
        elif not os.path.exists(self.source):
            QMessageBox.warning(self,"提示","请先选择有效输入"); return
        if getattr(self, "last_result", None) is not None:
            self._reset_results()
        if self.current_profile is None:
            QMessageBox.warning(self, "主机配置", "请检查主机配置文件后重新启动。")
            return
        self.config["_product_event_naming"] = HostAdapterRegistry.for_profile(self.current_profile).product_event_naming
        self.task = AnalyzeTask(self.source, self.current_profile)
        self._set_busy(True)
        task = self.task
        task.status.connect(self.on_status); task.progress.connect(self.progress.setValue)
        task.result.connect(lambda result, task=task: self.on_task_result(task, result))
        task.error.connect(self.on_error); task.finished_ok.connect(self.on_finished)
        task.finished.connect(lambda task=task: self.on_task_thread_finished(task))
        self.stop.setEnabled(True)
        self.progress.setValue(0)
        task.start()

    def stop_task(self):
        task = self.task
        if task is None or not task.isRunning():
            return
        task.stop()
        self.status.setText("状态：正在停止...")

    def on_task_thread_finished(self, task):
        """对应线程真正结束后再恢复界面操作。"""
        if self.task is not task:
            lease = task.take_source_lease() if hasattr(task, "take_source_lease") else None
            if lease is not None:
                lease.release()
            return
        self.start.setEnabled(True)
        self.stop.setEnabled(False)
        if task.outcome == "cancelled":
            self.status.setText("状态：已停止")
        elif task.outcome == "success":
            self.status.setText("状态：分析完成")
        lease = task.take_source_lease() if hasattr(task, "take_source_lease") else None
        if lease is not None:
            lease.release()
        # 错误信息和状态由 on_error 负责更新。
        self.task = None
        if hasattr(self, "_set_busy"):
            self._set_busy(False)
            if task.outcome == "success" and self.last_result:
                errors = self.last_result.errors
                if errors:
                    self.status.setText(f"分析完成，{len(errors)} 个错误，详情见运行日志")
                    logging.warning("%s", "\n".join(errors))
                elif not self.current_raw_dataset.files:
                    self.status.setText("未找到可分析的日志")
                else:
                    self.status.setText(f"{self.current_profile.display_name}  ·  分析完成")

    def on_status(self,text):
        logging.info("%s", text)
        if re.match(r"^正在分析[:：]", text):
            match = re.search(r"进度\s+\d+/(\d+)", text)
            self.status.setText(
                f"状态：正在分析 {int(match.group(1))} 个日志文件..." if match
                else "状态：正在分析..."
            )
            return
        self.status.setText(text)

    def on_task_result(self, task, result):
        if self.task is not task:
            lease = task.take_source_lease()
            if lease is not None:
                lease.release()
            return
        scan = task.scan_result
        lease = task.take_source_lease()
        try:
            self.current_raw_dataset.set_source(scan.files, lease=lease)
        except Exception:
            if lease is not None:
                lease.release()
            raise
        self.last_scan = scan
        self.on_result(result)

    def on_result(self,r):
        try:
            self._on_result_impl(r)
        except Exception:
            text = traceback.format_exc()
            try:
                log_dir = self.BASE_DIR / "logs"
                log_dir.mkdir(parents=True, exist_ok=True)
                (log_dir / "analysis_result_handler_error.log").write_text(text, encoding="utf-8")
            except Exception:
                pass
            self.start.setEnabled(True); self.stop.setEnabled(False)
            self.status.setText("状态：分析已完成，但结果处理异常；详情见 logs/analysis_result_handler_error.log")
            QMessageBox.critical(self, "分析结果处理错误",
                                 "日志分析线程已经完成，但界面处理结果时发生异常。\n\n"
                                 "详细错误已保存到：logs/analysis_result_handler_error.log")

    def _on_result_impl(self, r):
        self.last_result = r
        self._time_filtered_analysis_result = None
        self.current_raw_dataset.use_all()
        if hasattr(self, "time_filter_enabled"):
            self.clear_time_filter()
        else:
            self._refresh_product_info()

    def on_finished(self):
        self.progress.setValue(100)

    def on_error(self, msg):
        self.status.setText("分析失败")
        QMessageBox.critical(self, "分析错误", msg)

    def _refresh_product_info(self):
        result = self.last_result
        # 仅切换设备或修改尚未应用的时间时，保留当前已生效的数据。
        if self.time_filter_enabled.isChecked() and self.current_raw_dataset.enabled:
            result = self._time_filtered_analysis_result
        changes = getattr(result, "product_changes", None)
        device = MainWindow._selected_device_canonical(self)
        if device and changes:
            changes = [
                event for event in changes
                if event["severity"] == "host" or event.get("device") == device
            ]
        self.product_info.update_info(
            host_info=getattr(result, "host_info", {}),
            records=getattr(result, "product_records", []),
            changes=changes,
        )

    def generate_touch_trace(self):
        if not self.start.isEnabled():
            return
        scan = self.last_scan
        if not scan or not getattr(scan, 'files', None):
            QMessageBox.warning(self, '触摸轨迹', '当前没有可供网页解析的原始日志文件。\n请先完成日志扫描。')
            return
        device = self.device_combo.currentText()
        host_type = self._resolve_touch_trace_host_type(device)
        if not host_type:
            QMessageBox.warning(self, '触摸轨迹', '当前主机/设备没有配置网页端触摸解析器类型。')
            return
        tz = self.config.get('touch_trace', {}).get('timezone', 8) if self.config else 8
        trace_cfg = self.config.get('touch_trace', {}) if self.config else {}
        exe = trace_cfg.get('executable') or None
        use_time = self.time_filter_enabled.isChecked()
        time_start = self.time_start.dateTime().toPyDateTime() if use_time else None
        time_end = self.time_end.dateTime().toPyDateTime() if use_time else None
        if use_time and time_start > time_end:
            QMessageBox.warning(self, '触摸轨迹', '时间筛选范围无效：开始时间不能晚于结束时间。')
            return
        # 复用轨迹文件前先确认界面范围与已应用范围一致。
        if use_time and (
            self._time_dataset_stale
            or self.current_raw_dataset.time_start != time_start
            or self.current_raw_dataset.time_end != time_end
        ):
            QMessageBox.information(self, '触摸轨迹', '时间范围已修改但尚未应用。\n请先点击时间筛选的“应用”，再生成触摸轨迹。')
            return
        # 优先使用与当前时间范围一致的分析输出，避免再次解压和扫描日志。
        ready = self._ready_touch_trace_file(host_type, use_time)
        if ready is not None and ready[1] == 0:
            QMessageBox.warning(self, "触摸轨迹", "当前范围内没有匹配的触摸报点。")
            return
        dataset = self.current_raw_dataset
        files = dataset.files if use_time else dataset.source_files
        if not ready and not files:
            QMessageBox.warning(self, "触摸轨迹", "当前范围内没有可用的原始日志。")
            return
        adapter = HostAdapterRegistry.for_profile(self.current_profile) if self.current_profile else None
        self.touch_task = TouchTraceTask(
            [] if ready else files, host_type, tz, exe, adapter=adapter,
            prebuilt_input=ready,
        )
        if not ready:
            self.touch_task.source_hold = dataset.acquire_source_lease()
        self.touch_task.succeeded.connect(self.on_touch_trace_succeeded)
        self.touch_task.failed.connect(self.on_touch_trace_failed)
        self.touch_task.finished.connect(lambda: self._set_busy(False))
        self.status.setText("正在生成触摸轨迹…")
        self._set_busy(True)
        self.touch_task.start()

    def _ready_touch_trace_file(self, host_type, use_time):
        """查找当前协议和已应用时间范围对应的轨迹输入，确认文件存在且可读后返回路径与行数。"""
        result = self._time_filtered_analysis_result if use_time else self.last_result
        if result is None:
            return None
        trace_files = getattr(result, "stats", {}).get("touch_trace_files") or {}
        entry = trace_files.get(host_type)
        if not entry:
            return None
        path = Path(entry.get("path", ""))
        if not path.is_file():
            return None
        return path, int(entry.get("matched", 0) or 0)

    def closeEvent(self, event):
        workers = (self.task, self.time_filter_task, self.touch_task)
        if not self.start.isEnabled() or any(worker and worker.isRunning() for worker in workers):
            self.stop_task()
            self.status.setText("正在结束任务，请稍后关闭")
            event.ignore()
            return
        self.current_raw_dataset.release_sources()
        super().closeEvent(event)

    def _touch_protocol_id(self, device):
        """优先使用项目配置中的触摸协议，缺省时读取旧版设备映射。"""
        host_type = self.current_profile.touch_protocol_id if self.current_profile else None
        if host_type:
            return host_type
        protocols = self.config.get("protocols", {}) if self.config else {}
        touch_protocol = protocols.get("touch")
        if isinstance(touch_protocol, dict):
            by_device = touch_protocol.get("by_device", {})
            return by_device.get(device) or touch_protocol.get("default")
        return touch_protocol

    def _resolve_touch_trace_host_type(self, device):
        host_type = self._touch_protocol_id(device)
        if host_type:
            return host_type
        mapping = self.config.get("touch_trace", {}).get("web_parser_type", {}) if self.config else {}
        return mapping.get(device) or (
            self.config.get("touch_trace", {}).get("web_parser_type_default") if self.config else None
        )

    def on_touch_trace_succeeded(self, result):
        if result.get("opened", True):
            self.status.setText(f"轨迹已打开 · {result['matched']} 条原始报点")
            return
        self.status.setText("轨迹已生成，自动打开失败")
        detail = result.get("url") or result.get("launch_error") or str(result.get("path"))
        QMessageBox.information(self, "触摸轨迹", str(detail))

    def on_touch_trace_failed(self, msg):
        self.status.setText('状态：触摸轨迹启动失败')
        QMessageBox.warning(self, '触摸轨迹生成失败', msg)
