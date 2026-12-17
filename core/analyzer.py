import re
from datetime import datetime

from services.touch_event_extractor import TouchEventExtractor
from services.host8155_adapter import parse_frame, frame_device
from services.line_adapter_registry import LineAdapterRegistry
from services.host_info_service import HostInfoService
from services.product_service import FRAME_IDS, ProductService
from services.touch_trace_lines import emit_trace_line
from parsers.touch.protocol_registry import TouchProtocolRegistry
from utils.log_streams import open_log_text
from utils.paths import app_path
from .host_adapter import HostAdapterRegistry


# 逐行识别设备时复用编译好的正则表达式。
_INFO_DEVICE_RE = re.compile(r"\[INFO\]:\s*([A-Za-z0-9_.-]+)\[", re.IGNORECASE)
_TOUCH_DEVICE_RE = re.compile(r"\b([A-Za-z0-9_.-]+_touch)\[", re.IGNORECASE)


class AnalysisResult:
    def __init__(self):
        self.errors = []
        self.stats = {}
        self.host_info = {}
        self.product_records = []  # (sequence_index, device, frame_id, raw_line)，按主机保留产品信息原始顺序
        self.product_changes = []  # 主机和屏幕的变更事件
        self.touch_events = []  # 统一触摸事件流，包含全部手指离开事件。


class Analyzer:
    def __init__(self, host_cfg, parsers=None, status=None, progress=None, should_stop=None):
        # 保留旧调用方传入解析器列表的位置参数，产品与触摸解析由内置服务处理。
        self.cfg = host_cfg
        self.status=status or (lambda *_:None)
        self.progress=progress or (lambda *_:None)
        self.should_stop=should_stop or (lambda:False)
        # 轨迹文件使用与界面一致的主机适配器。
        host_section = host_cfg.get("host") or {}
        self._host_adapter = HostAdapterRegistry.get(
            host_section.get("adapter_id") or host_section.get("id")
        )
        self._line_adapter = LineAdapterRegistry.for_config(self.cfg)
        # 设备映射在构造后保持不变，提前提取备用匹配关键字。
        self._device_keys = tuple(
            key for key in (self.cfg.get("device_mapping") or {}).values() if key
        )
        # 连续多行常有相同的时间前缀，缓存最近一次解析结果。
        self._time_cache_key = None
        self._time_cache_val = None
        self._line_adapter_parse_touch = getattr(self._line_adapter, "parse_touch", None)

    def _time(self, line):
        """读取行首时间。仅缓存上一次字符串前缀及其结果，缺少时间时返回 None。"""
        if type(line) is str:
            key = line[:27]
            if key == self._time_cache_key:
                return self._time_cache_val
            result = self._parse_time(line)
            self._time_cache_key = key
            self._time_cache_val = result
            return result
        # 非字符串沿用原有处理方式，不写入缓存。
        return self._parse_time(line)

    def _parse_time(self, line):
        """只解析行首时间，缺失时返回 None，保留无时间戳行的原始位置。"""
        # 常见日志采用固定宽度的 ASCII 时间前缀，优先交给 datetime.fromisoformat 解析。特殊格式使用下方兼容逻辑。
        if not line:
            return None
        if (
            isinstance(line, str)
            and len(line) >= 19
            and line[10] == " " and line[13] == ":" and line[16] == ":"
            and line[4] in "-/" and line[7] in "-/"
            and line[:19].isascii()
        ):
            prefix = line[:19]
            if line[4] != "-" or line[7] != "-":
                # 将日期分隔符统一为短横线。
                prefix = f"{prefix[:4]}-{prefix[5:7]}-{prefix[8:]}"
            if len(line) > 19 and line[19] == ".":
                # 用 lstrip 统计小数点后连续的数字，最多取六位。
                frac = line[20:26]
                digit_count = len(frac) - len(frac.lstrip("0123456789"))
                end = 20 + digit_count
                if (
                    end < len(line)
                    and line[end].isdecimal()
                    and not line[end].isascii()
                ):
                    # 小数部分遇到非 ASCII 数字时走兼容路径。
                    return None
                if digit_count:  # 单独的小数点视为没有小数部分。
                    prefix += line[19:end]
            try:
                return datetime.fromisoformat(prefix)
            except ValueError:
                return None
        m = re.match(
            r"^(\d{4}[-/]\d{2}[-/]\d{2}) (\d{2}:\d{2}:\d{2})(?:\.(\d{1,6}))?",
            line or "",
        )
        if not m:
            return None
        try:
            date_part = m.group(1).replace("/", "-")
            fraction = (m.group(3) or "0").ljust(6, "0")[:6]
            return datetime.strptime(
                f"{date_part} {m.group(2)}.{fraction}",
                "%Y-%m-%d %H:%M:%S.%f",
            )
        except ValueError:
            return None

    def _open(self, path):
        return open_log_text(path)

    def _product_device(self, line):
        """动态识别产品信息所属的主机或设备关键字。

        不把设备集合写死。优先读取 [INFO]: 后紧邻的 ``host[func,...]`` 关键字；
        这样日志里出现新的 ``xxx_touch``、``yyy_touch`` 或其他合法主机名称时，
        屏幕基本信息页都可以自动生成新列。配置中的 device_mapping 只作为兼容兜底，
        返回值始终使用实际日志关键字，而不是“中控/仪表”这种显示名称。
        """
        # 先检查设备标记，跳过不可能匹配正则表达式的普通 ASCII 行。
        device_keys = self._device_keys
        if isinstance(line, str) and line.isascii():
            folded = line.lower()
            if "[info]:" not in folded and "_touch[" not in folded:
                for key in device_keys:
                    if key in line:
                        break
                else:
                    return "未知设备"

        # 典型：... [INFO]: ivi_touch[recv_serial_num,879] ...
        m=_INFO_DEVICE_RE.search(line)
        if m:
            return m.group(1)

        # 兼容 INFO 前缀格式差异。
        m=_TOUCH_DEVICE_RE.search(line)
        if m:
            return m.group(1)

        # 最后才使用旧配置映射，仅用于少数格式异常日志。
        for key in device_keys:
            if key in line:
                return key
        return "未知设备"

    def run(self, files):
        result = AnalysisResult()
        host = HostInfoService()
        # 扫描时同步提取轨迹输入，避免点击生成时重新读取日志。仅处理配置中声明且已注册的协议。
        touch_trace_cfg = self.cfg.get("touch_trace", {}) or {}
        candidate_ids = {v for v in (touch_trace_cfg.get("web_parser_type", {}) or {}).values() if v}
        default_id = touch_trace_cfg.get("web_parser_type_default")
        if default_id:
            candidate_ids.add(default_id)
        known_ids = set(TouchProtocolRegistry.ids())
        self._trace_protocol_ids = tuple(sorted(candidate_ids & known_ids))
        self._trace_buffers = {protocol_id: [] for protocol_id in self._trace_protocol_ids}
        # 在循环外解析协议适配器，省去每行重复查找和校验。
        self._trace_adapters = {
            protocol_id: TouchProtocolRegistry.get(protocol_id)
            for protocol_id in self._trace_protocol_ids
        }
        analysis_started = datetime.now()
        previous_dt = None
        rollback_count = 0
        timestamped_line_count = 0
        untimestamped_line_count = 0
        first_timestamp_in_order = None
        last_timestamp_in_order = None
        min_timestamp = None
        max_timestamp = None
        touch_extractor = TouchEventExtractor()

        total=len(files)
        # 全局行序号决定事件顺序，时间回退时也保持不变。
        invalid_protocol_frames = 0
        line_seq = 0
        previous_touch_frame_identity = None

        def append_touch_events(seq, candidate, device):
            try:
                events = touch_extractor.extract([candidate])
            except (ValueError, IndexError, TypeError):
                return
            for event in events:
                event["device"] = device
                event["sequence_index"] = seq
            result.touch_events.extend(events)

        for idx,path in enumerate(files,1):
            if self.should_stop(): break
            pending_serial = {}
            source_identity = str(path)
            self.status(f"正在分析: {source_identity}\\n进度 {idx}/{total}")
            try:
                with self._open(path) as fp:
                    for line in fp:
                        if self.should_stop(): break
                        line=line.strip()
                        if self._trace_protocol_ids:
                            # 统一去掉行首尾空白并补一个换行，与单独提取轨迹时的格式一致。筛选标记使用 ASCII。
                            raw = line.encode("utf-8") + b"\n"
                            for protocol_id, adapter in self._trace_adapters.items():
                                emitted = emit_trace_line(raw, adapter, self._host_adapter)
                                if emitted is not None:
                                    self._trace_buffers[protocol_id].append(emitted)
                        current_seq = line_seq
                        line_seq += 1
                        record = self._line_adapter.parse(line, source=source_identity) if self._line_adapter else None
                        touch_record = (
                            self._line_adapter_parse_touch(line, source=source_identity)
                            if self._line_adapter_parse_touch else None
                        )
                        normalized_line = record.log_buf_line() if record else None
                        normalized_touch_line = touch_record.touch_line() if touch_record else None
                        # 只合并相邻重复报点。比较来源、时间、设备、函数、帧类型和数据字节，忽略附带的文字描述。
                        touch_line = normalized_touch_line or line
                        touch_frame_identity = TouchEventExtractor.frame_identity(
                            touch_line, source_identity=source_identity
                        )
                        duplicate_touch_print = (
                            touch_frame_identity is not None
                            and touch_frame_identity == previous_touch_frame_identity
                        )
                        previous_touch_frame_identity = touch_frame_identity
                        # 按原始顺序统计时间回退，保留全部日志及其顺序。
                        current_dt = self._time(line)
                        if "MDSS_DrvConfig_Get" in line:
                            host.consume(line, current_seq, current_dt)
                        if current_dt is not None:
                            timestamped_line_count += 1
                            if first_timestamp_in_order is None:
                                first_timestamp_in_order = current_dt
                            last_timestamp_in_order = current_dt
                            min_timestamp = current_dt if min_timestamp is None or current_dt < min_timestamp else min_timestamp
                            max_timestamp = current_dt if max_timestamp is None or current_dt > max_timestamp else max_timestamp
                            if previous_dt is not None and current_dt < previous_dt:
                                rollback_count += 1
                        else:
                            untimestamped_line_count += 1
                        if current_dt is not None:
                            previous_dt = current_dt
                        # 先统计时间，再丢弃无法解析的原始报文。
                        if self._line_adapter and not record and "ads_process_messages" in line.lower():
                            invalid_device = frame_device(line)
                            if invalid_device:
                                invalid_protocol_frames += 1
                                pending_serial.pop(invalid_device, None)
                                continue
                        protocol_line = normalized_line or line
                        # 8155 的触摸日志优先使用适配器识别出的设备。
                        adapted_touch_device = (
                            getattr(touch_record, "canonical_device", None)
                            if touch_record is not None else None
                        )
                        line_device = (
                            str(adapted_touch_device)
                            if adapted_touch_device else self._product_device(protocol_line)
                        )
                        m_frame = (
                            re.search(r"log_buf\[0x([0-9a-fA-F]+)\s+(.*)\]", protocol_line)
                            if "log_buf[" in protocol_line else None
                        )
                        frame_id = m_frame.group(1).lower() if m_frame else ""
                        # 旧版日志有时只打印部分已解码字段，完整帧与序列号帧必须校验。
                        frame = record.raw_bytes if record else None
                        if m_frame and not record and (frame_id in {"31", "32"} or len(m_frame[2].split()) >= 15):
                            frame = parse_frame(f"0x{m_frame[1]} {m_frame[2]}")
                            if not frame:
                                invalid_protocol_frames += 1
                                pending_serial.pop(line_device, None)
                                continue
                        # 同一文件内按设备分别等待下一帧，保留两条日志作为变更依据。
                        if m_frame or touch_frame_identity is not None:
                            prior = pending_serial.pop(line_device, None)
                            if frame_id in {"31", "32"} and line_device != "未知设备":
                                if frame_id == "31" and frame[-2]:
                                    pending_serial[line_device] = protocol_line
                                else:
                                    evidence = f"{prior}\n{protocol_line}" if prior and frame_id == "32" else protocol_line
                                    if ProductService._serial_from_log(evidence):
                                        result.product_records.append((current_seq, line_device, "serial", evidence))
                        if frame_id in FRAME_IDS:
                            result.product_records.append((current_seq, line_device, frame_id, protocol_line))
                        if (
                            (not line.isascii() or "recv_serial_num" in line.lower())
                            and re.search(r'recv_serial_num[^\n]*?recv\s+data:\s*serial_num:', line, re.IGNORECASE)
                        ):
                            device = self._product_device(line)
                            pending_serial.pop(device, None)
                            if ProductService._serial_from_log(line):
                                result.product_records.append((current_seq, device, "serial", line))
                        # 保留未附带报点帧的全部手指离开记录。
                        possible_touch_event = (
                            touch_frame_identity is not None
                            or not touch_line.isascii()
                            or "finger" in touch_line.lower()
                        )
                        if not possible_touch_event or duplicate_touch_print:
                            continue
                        append_touch_events(current_seq, touch_line, line_device)

            except Exception as e:
                result.errors.append(f"{path}: {e}")
            self.progress(int(idx/max(total,1)*100))
        # 产品信息变化检测必须使用原始日志出现顺序，而不是按时间戳排序。
        # 这样即使系统时间回拨，也不会破坏“前一份产品信息 -> 后一份产品信息”的关系。
        try:
            result.product_changes = ProductService.detect_changes(result.product_records, naming_policy=self.cfg.get("_product_event_naming"))
        except Exception as e:
            result.errors.append(f"产品信息变化检测失败: {e}")

        # 主机字段独立比较，屏幕的跨帧合并规则只作用于屏幕。
        result.host_info = host.info
        if host.changes:
            result.product_changes.extend(host.changes)
            result.product_changes.sort(key=lambda event: event["sequence_index"])

        result.stats = {
            "elapsed_seconds": (datetime.now() - analysis_started).total_seconds(),
            "rollback_count": rollback_count,
            "timestamped_line_count": timestamped_line_count,
            "untimestamped_line_count": untimestamped_line_count,
            "line_count": line_seq,
            "invalid_protocol_frames": invalid_protocol_frames,
            "first_timestamp_in_order": first_timestamp_in_order.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] if first_timestamp_in_order else None,
            "last_timestamp_in_order": last_timestamp_in_order.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] if last_timestamp_in_order else None,
            "min_timestamp": min_timestamp.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] if min_timestamp else None,
            "max_timestamp": max_timestamp.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] if max_timestamp else None,
        }

        if self._trace_protocol_ids:
            # 即使匹配数为零也覆盖旧轨迹文件，避免下一次生成时误用历史数据。
            trace_files = {}
            for protocol_id in self._trace_protocol_ids:
                suffix = "_filtered" if self.cfg.get("_time_filtered") else ""
                path = app_path("output", f"touch_input_{protocol_id}{suffix}.txt")
                path.parent.mkdir(parents=True, exist_ok=True)
                buffer = self._trace_buffers[protocol_id]
                try:
                    path.write_bytes(b"".join(buffer))
                    trace_files[protocol_id] = {"path": str(path), "matched": len(buffer)}
                except OSError as e:
                    result.errors.append(f"触摸轨迹输入文件写入失败 ({protocol_id}): {e}")
            result.stats["touch_trace_files"] = trace_files

        # 保留原始日志顺序，不再按时间戳排序。
        return result
