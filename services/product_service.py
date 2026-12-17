import re
from datetime import datetime

from .host8155_adapter import parse_frame

FRAME_IDS=("14","15","19","20","46","serial","33","34")
VENDOR_MAP={0:"保留",1:"德赛",2:"东软",3:"创维",4:"天宝",5:"伯泰克",6:"华阳",7:"精电",8:"宏景",9:"海微",10:"华安鑫创",11:"伟世通",12:"天有为",13:"弗吉亚",14:"欧摩威（大陆）"}
SIZE_MAP={0:"保留",1:"10.25 Inch",2:"12.3 Inch",3:"3.1 Inch",4:"15.6 Inch",5:"13.2 Inch",6:"14.85 Inch",7:"9.2 Inch",8:"1.8 Inch",9:"5.98 Inch",10:"6.0 Inch",11:"8.88 Inch",12:"17.3 Inch",13:"21.4 Inch",14:"30 Inch",15:"12.8 Inch",16:"46.3 Inch",17:"16 Inch",18:"4.74 Inch"}
TYPE_MAP={0:"保留",1:"中控屏",2:"仪表屏",3:"ARHUD 显示屏",4:"副驾屏",5:"后排乘客屏（左）",6:"后排乘客屏（右）",7:"空调屏",8:"后排吸顶屏",9:"流媒体内后视镜屏",10:"左后视镜屏 CMSL",11:"右后视镜屏 CMSR",12:"后排扶手控制屏（左）",13:"后排扶手控制屏（右）",14:"WHUD 显示屏",15:"远端屏"}
HARDWARE_MAP={0:"版本 1（默认）",1:"版本 2（VAVE）",2:"版本 3",3:"版本 4"}
UPGRADE_MAP={0:"默认值",1:"U 盘升级",2:"OTA 升级"}

class ProductService:
    # 0x33 和 0x34 的零件号各占 11 个 ASCII 字节。尾部填充、扩展长度和校验字节均不计入，即使可打印也要排除。
    PART_NUMBER_FIELD_LENGTH = 11
    SOFTWARE_PART_NUMBER_FIELD_LENGTH = 11

    @staticmethod
    def _parts(line):
        m=re.search(r"log_buf\[0x[0-9a-fA-F]+\s+(.*?)\]",line)
        return m.group(1).split() if m else []

    @staticmethod
    def _hex(v):
        try:return int(str(v).lower().replace('0x',''),16)
        except:return None

    @classmethod
    def _bytes(cls,line):
        return [x for x in (cls._hex(v) for v in cls._parts(line)) if x is not None]

    @staticmethod
    def _ascii(vals):
        return ''.join(chr(v) for v in vals if 32<=v<=126).strip()

    @staticmethod
    def _timestamp(line):
        m=re.match(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\.(\d{3})",line)
        if m:
            return f"{m.group(1)} {m.group(2)}.{m.group(3)}"
        m=re.match(r"^(\d{4}[/-]\d{2}[/-]\d{2}) (\d{2}:\d{2}:\d{2})",line)
        return f"{m.group(1)} {m.group(2)}" if m else "未知时间"

    @staticmethod
    def _decode_hardware_version(data1, data2):
        """
        0x15 硬件版本按协议中的十进制值换算。

        例如协议明确给出的：
            1.3.5 -> data1=13(data) -> 0x0D，data2=50(data) -> 0x32

        因此不能直接把原始字节显示成 ``13.50``。实际版本由
        data1 的十位/个位组成前两段，data2 的十位组成第三段。
        """
        d1, d2 = int(data1), int(data2)
        return f"{d1 // 10}.{d1 % 10}.{d2 // 10}"

    @staticmethod
    def _version3(values):
        values = list(values or [])[:3]
        return '.'.join(f'{int(value):02d}' for value in values) if len(values) == 3 else '-'

    @classmethod
    def _decode_46(cls, line):
        # 仪表 TK、中控 TK、TCON 和 OSD 版本依次各占三个数值字节。
        b = cls._bytes(line)
        if len(b) < 12:
            return {}
        return {
            'instrument_tk_version': cls._version3(b[0:3]),
            'ivi_tk_version': cls._version3(b[3:6]),
            'tcon_version': cls._version3(b[6:9]),
            'osd_version': cls._version3(b[9:12]),
        }

    @classmethod
    def _serial_from_log(cls, line):
        """从序列号业务日志或完整的协议帧组读取序列号。"""
        if not line:
            return ''
        m=re.search(r'recv_serial_num[^\n]*?recv\s+data:\s*serial_num:\s*([^\s,}\]]+)', line, re.IGNORECASE)
        if m:
            return m.group(1).strip().rstrip('}')
        matches = re.findall(r"log_buf\[(0x[0-9a-fA-F]+\s+[^\]]+)\]", line)
        if not matches or len(matches) > 2:
            return ''
        base = parse_frame(matches[0])
        if not base or base[0] != 0x31:
            return ''
        # 只读取前十二个数字，排除 Data13、扩展长度和校验字节。
        digits = bytes(base[1:13])
        if not digits.isdigit():
            return ''
        if not base[-2]:
            return digits.decode('ascii') if len(matches) == 1 else ''
        ext = parse_frame(matches[1]) if len(matches) == 2 else None
        if not ext or ext[0] != 0x32 or len(ext) != base[-2]:
            return ''
        suffix = bytes(ext[1:-2]).rstrip(b'\x00')
        if not suffix or not all(33 <= value <= 126 for value in suffix):
            return ''
        return (digits + suffix).decode('ascii')

    @classmethod
    def _parsed(cls,fid,line,naming_policy=None):
        b=cls._bytes(line)
        if fid == '14':
            # 旧版短日志也须保留原始字节位置，防止尺寸字节被误当作供应商。
            b = [cls._hex(part) for part in cls._parts(line)[:4]]
            if len(b) < 4 or any(value is None or not 0 <= value <= 255 for value in b):
                return {}
            return {'vendor':VENDOR_MAP.get(b[0],f'未知(0x{b[0]:02X})'),'size':SIZE_MAP.get(b[1],f'未知(0x{b[1]:02X})'),'type':TYPE_MAP.get(b[2],f'未知(0x{b[2]:02X})'),'hardware':HARDWARE_MAP.get(b[3],f'未知(0x{b[3]:02X})')}
        if fid=='15' and len(b)>=12:
            return {'hardware_version':cls._decode_hardware_version(b[0], b[1]),'software_version':f'{b[2]:02d}.{b[3]:02d}.00','tp_version':f'{b[4]:02d}.{b[5]:02d}.{b[6]:02d}','vendor_code':cls._ascii(b[7:10]) or '-','software_internal_version':f'{b[10]:02d}.{b[11]:02d}'}
        if fid=='19' and len(b)>=4:
            named = naming_policy('boot_version', b[:4]) if callable(naming_policy) else None
            return {'boot_version': named or f'BOOT_CHERY_DDIS_{b[0]:02d}{b[1]:02d}_{b[2]:02d}_{b[3]:02d}'}
        if fid == '20':
            # 日期只占 Data1～8，禁止把升级方式、填充或校验字节补入日期。
            b = [cls._hex(part) for part in cls._parts(line)]
            result = {}
            if len(b) >= 9 and b[8] in UPGRADE_MAP:
                result['upgrade_method'] = UPGRADE_MAP[b[8]]
            if len(b) >= 8 and all(value is not None and 48 <= value <= 57 for value in b[:8]):
                date = bytes(b[:8]).decode('ascii')
                if date == '00000000':
                    result['upgrade_date'] = '未升级'
                else:
                    try:
                        datetime.strptime(date, '%Y%m%d')
                    except ValueError:
                        return result
                    result['upgrade_date'] = date
            return result
        if fid=='46':
            return cls._decode_46(line)
        if fid=='33':
            value=cls._ascii(b[:cls.PART_NUMBER_FIELD_LENGTH]).rstrip('}')
            return {'part_number':value} if value else {}
        if fid=='34':
            value=cls._ascii(b[:cls.SOFTWARE_PART_NUMBER_FIELD_LENGTH]).rstrip('}')
            return {'software_part_number':value} if value else {}
        return {}

    @staticmethod
    def _record_parts(record):
        """兼容旧版记录，并支持新版 (sequence, device, fid, line)。"""
        if isinstance(record, (tuple, list)) and len(record) == 4:
            return str(record[1] or ''), str(record[2]), record[3]
        if isinstance(record, (tuple, list)) and len(record) == 3:
            return str(record[0] or ''), str(record[1]), record[2]
        if isinstance(record, (tuple, list)) and len(record) == 2:
            return '', str(record[0]), record[1]
        return '', '', ''

    @classmethod
    def _device_label(cls, records):
        """动态生成设备列标题。原始主机或设备关键字是唯一标识，产品类型只作为辅助说明。

        不预设中控/仪表/HVAC 等固定设备集合；日志里出现什么设备，就展示什么设备。
        """
        records = list(records or [])
        device = ''
        typ = ''
        for dev, fid, line in reversed(records):
            if dev and not device:
                device = dev
            if fid == '14':
                parsed = cls._parsed(fid, line)
                typ = parsed.get('type', '')
                if typ:
                    break
        device = device or '未知设备'
        if typ and typ not in ('-', '保留'):
            return f'{device}（{typ}）'
        return device

    @classmethod
    def _build_one(cls, records):
        """构建单个设备的产品信息快照。"""
        latest = {}
        for _, fid, line in records:
            if fid in ('14', '20'):
                latest.setdefault(fid, {}).update(cls._parsed(fid, line))
            elif fid in FRAME_IDS:
                latest[fid] = line
        serial = ''
        if 'serial' in latest:
            serial = cls._serial_from_log(latest['serial'])
        result = {
            'vendor': '-', 'size': '-', 'type': '-', 'hardware': '-',
            'hardware_version': '-', 'software_version': '-', 'tp_version': '-',
            'vendor_code': '-', 'software_internal_version': '-',
            'boot_version': '-', 'upgrade_date': '-', 'upgrade_method': '-',
            'instrument_tk_version': '-', 'ivi_tk_version': '-',
            'tcon_version': '-', 'osd_version': '-',
            'serial_number': serial or '-', 'part_number': '-',
            'software_part_number': '-'
        }
        if latest.get('14'):
            result.update(latest['14'])
        if latest.get('15'):
            result.update(cls._parsed('15', latest['15']))
        if latest.get('19'):
            result.update(cls._parsed('19', latest['19']))
        if latest.get('20'):
            result.update(latest['20'])
        if latest.get('46'):
            result.update(cls._parsed('46', latest['46']))
        if latest.get('33'):
            result.update(cls._parsed('33', latest['33']))
        if latest.get('34'):
            result.update(cls._parsed('34', latest['34']))
        return result

    @classmethod
    def build_multi(cls, records=None):
        """同时构建所有设备/屏幕的产品基本信息，不依赖 UI 当前设备选择。"""
        grouped = {}
        for record in list(records or []):
            device, fid, line = cls._record_parts(record)
            if fid not in FRAME_IDS:
                continue
            grouped.setdefault(device or '未知设备', []).append((device, fid, line))

        products = []
        for device, dev_records in grouped.items():
            info = cls._build_one(dev_records)
            label = cls._device_label(dev_records)
            products.append({'device': device, 'label': label, 'info': info})

        # 完全按照日志中首次出现的设备关键字动态生成列；不预设设备数量或类型。
        # 同一设备保持原始日志发现顺序，未知新设备无需修改代码即可出现。
        return products

    @classmethod
    def detect_changes(cls, records, naming_policy=None):
        """按每个设备的**原始日志出现顺序**检测产品信息变化。

        重要规则：日志时间戳可能回拨，因此绝不能用 timestamp 排序来决定
        “先发生/后发生”。records 本身就是 Analyzer 按日志文件顺序追加的，
        这里以它的顺序作为唯一事件顺序。

        同一条通信帧内多个字段变化会合并；相邻产品信息帧如果时间戳正常递增
        且间隔 <= 5s，也视为同一次产品信息变化（例如 0x15 + 0x20）。
        一旦出现时间回拨，则不跨回拨点合并。
        """
        grouped = {}
        for local_seq, record in enumerate(list(records or [])):
            device, fid, line = cls._record_parts(record)
            # 新版 Analyzer 把真实日志顺序作为 record[0] 传入；
            # 旧调用没有该字段时继续使用局部序号。
            seq = int(record[0]) if isinstance(record, (tuple, list)) and len(record) == 4 else local_seq
            if fid in FRAME_IDS:
                grouped.setdefault(device or '未知设备', []).append((seq, device, fid, line))

        all_changes = []
        labels = {
            'vendor':'供应商', 'size':'尺寸', 'type':'类型', 'hardware':'硬件',
            'hardware_version':'硬件版本', 'software_version':'软件版本',
            'tp_version':'TP版本', 'vendor_code':'供应商代码',
            'software_internal_version':'软件内部版本', 'boot_version':'BOOT版本',
            'upgrade_date':'最近一次升级日期', 'upgrade_method':'升级方式',
            'instrument_tk_version':'仪表屏 TK 版本', 'ivi_tk_version':'中控屏 TK 版本',
            'tcon_version':'TCON Version', 'osd_version':'OSD Version',
            'serial_number':'Serial Number', 'part_number':'零件号',
            'software_part_number':'软件零件号'
        }

        for device, dev_records in grouped.items():
            baseline = {}
            changes = []
            field_meta = {
                '14': [('vendor','hardware'),('size','hardware'),('type','hardware'),('hardware','hardware')],
                '15': [('hardware_version','hardware'),('tp_version','hardware'),('vendor_code','hardware'),('software_version','software'),('software_internal_version','software')],
                '19': [('boot_version','software')],
                '20': [('upgrade_date','software'),('upgrade_method','software')],
                '46': [('instrument_tk_version','software'), ('ivi_tk_version','software'),
                       ('tcon_version','software'), ('osd_version','software')],
                '33': [('part_number','hardware')],
                '34': [('software_part_number','software')]
            }

            for seq, _, fid, line in dev_records:
                if fid == 'serial':
                    full_serial = cls._serial_from_log(line)
                    if full_serial:
                        old_meta = baseline.get('serial_number')
                        if old_meta and old_meta.get('value') != full_serial:
                            item = {
                                'field':'serial_number', 'label':labels['serial_number'],
                                'old':old_meta.get('value'), 'new':full_serial,
                                'frame_id':'serial', 'old_frame_id':old_meta.get('fid','serial'),
                                'old_timestamp':old_meta.get('timestamp', cls._timestamp(old_meta.get('line',''))),
                                'new_timestamp':cls._timestamp(line),
                                'old_line':old_meta.get('line',''), 'new_line':line,
                                'evidence':[x for x in (old_meta.get('line',''), line) if x]
                            }
                            changes.append({
                                'seq':seq, 'timestamp':cls._timestamp(line), 'severity':'hardware',
                                'items':[item], 'evidence':list(item['evidence'])
                            })
                        baseline['serial_number']={'value':full_serial,'line':line,'fid':'serial','timestamp':cls._timestamp(line)}
                    continue

                parsed = cls._parsed(fid, line, naming_policy)
                if fid == '15' and parsed.get('tp_version') == '255.255.00':
                    continue

                ts = cls._timestamp(line)
                changed_items = []
                for key, kind in field_meta.get(fid, []):
                    if key not in parsed:
                        continue
                    new_value = parsed[key]
                    old_meta = baseline.get(key)
                    if old_meta is None:
                        baseline[key] = {'value':new_value,'line':line,'fid':fid,'timestamp':ts}
                        continue
                    if old_meta.get('value') != new_value:
                        changed_items.append({
                            'field':key, 'label':labels.get(key,key),
                            'old':old_meta.get('value'), 'new':new_value,
                            'frame_id':fid, 'old_frame_id':old_meta.get('fid',''),
                            'old_timestamp':old_meta.get('timestamp', cls._timestamp(old_meta.get('line',''))),
                            'new_timestamp':ts,
                            'old_line':old_meta.get('line',''), 'new_line':line,
                            'evidence':[x for x in (old_meta.get('line',''), line) if x]
                        })
                    baseline[key] = {'value':new_value,'line':line,'fid':fid,'timestamp':ts}

                if changed_items:
                    evidence=[]
                    for item in changed_items:
                        for ln in item['evidence']:
                            if ln and ln not in evidence:
                                evidence.append(ln)
                    severity='hardware' if any(x['field'] in {'vendor','size','type','hardware','hardware_version','tp_version','vendor_code','part_number','serial_number'} for x in changed_items) else 'software'
                    changes.append({'seq':seq,'timestamp':ts,'severity':severity,'items':changed_items,'evidence':evidence})

            # 不排序！这里必须保持原始日志顺序。
            grouped_changes=[]
            for event in changes:
                if grouped_changes:
                    prev = grouped_changes[-1]
                    try:
                        prev_dt = datetime.fromisoformat(prev['timestamp'])
                        cur_dt = datetime.fromisoformat(event['timestamp'])
                        delta = (cur_dt - prev_dt).total_seconds()
                        # 只有时间正常递增且 <=5s 才跨帧合并。
                        close_enough = 0 <= delta <= 5 and event['seq'] > prev.get('_last_seq', -1)
                    except Exception:
                        close_enough = False
                    if close_enough:
                        prev['items'].extend(event.get('items', []))
                        for line in event.get('evidence', []):
                            if line and line not in prev['evidence']:
                                prev['evidence'].append(line)
                        if event['severity'] == 'hardware':
                            prev['severity'] = 'hardware'
                        prev['_last_seq'] = event.get('seq', prev.get('_last_seq', -1))
                        continue
                grouped_changes.append({
                    'seq':event.get('seq',0), 'timestamp':event.get('timestamp',''),
                    'severity':event.get('severity','software'),
                    'items':list(event.get('items',[])),
                    'evidence':list(event.get('evidence',[])),
                    '_last_seq':event.get('seq',0)
                })

            label = cls._device_label([(d,f,l) for _,d,f,l in dev_records])
            for event in grouped_changes:
                # 证据严格按原始日志顺序重建，绝不按时间戳排序。
                evidence_set={x for x in event.get('evidence',[]) if x}
                evidence=[]
                for _,_,_,source_line in dev_records:
                    if source_line in evidence_set and source_line not in evidence:
                        evidence.append(source_line)
                for line in event.get('evidence',[]):
                    if line and line not in evidence:
                        evidence.append(line)
                event['evidence']=evidence
                event['severity_text']='疑似换屏' if event['severity']=='hardware' else '软件信息变化'
                event['device']=device
                event['device_label']=label
                event['line']=next((item.get('new_line') for item in event.get('items',[]) if item.get('new_line')), '')
                event['sequence_index'] = int(event.get('seq', 0))
                event.pop('_last_seq',None)
                all_changes.append(event)

        # 根据分析器记录的出现顺序合并各设备的变更。
        all_changes.sort(key=lambda e: e.get('sequence_index', e.get('seq', 0)))
        for event in all_changes:
            event.pop('seq', None)
        return all_changes
