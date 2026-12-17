from services.product_service import ProductService
from core.analyzer import Analyzer
import core.analyzer as analyzer_module


def test_product_devices_are_dynamic_and_use_raw_keywords():
    records = [
        ('ivi_touch', '14', '2026-07-20 11:00:00.000 [INFO]: ivi_touch[foo,1] log_buf[0x14 0x01 0x0a 0x01 0x00]'),
        ('cluster_touch', '14', '2026-07-20 11:00:01.000 [INFO]: cluster_touch[foo,1] log_buf[0x14 0x02 0x0b 0x02 0x00]'),
        ('hvac_touch', '14', '2026-07-20 11:00:02.000 [INFO]: hvac_touch[foo,1] log_buf[0x14 0x09 0x0a 0x07 0x00]'),
        ('rear_touch', '14', '2026-07-20 11:00:03.000 [INFO]: rear_touch[foo,1] log_buf[0x14 0x03 0x0c 0x08 0x00]'),
    ]
    products = ProductService.build_multi(records)
    assert [p['device'] for p in products] == ['ivi_touch', 'cluster_touch', 'hvac_touch', 'rear_touch']
    assert products[0]['label'].startswith('ivi_touch')
    assert products[1]['label'].startswith('cluster_touch')
    assert products[2]['label'].startswith('hvac_touch')
    assert products[3]['label'].startswith('rear_touch')


def test_product_device_detection_does_not_return_chinese_mapping_label():
    analyzer = Analyzer({'device_mapping': {'中控': 'ivi_touch', '仪表': 'cluster_touch'}}, [])
    line = '2026-07-20 11:00:00.000 [INFO]: new_panel_touch[recv_serial_num,879] recv data: serial_num:123'
    assert analyzer._product_device(line) == 'new_panel_touch'


def test_product_device_characterization_covers_legacy_detection_order():
    analyzer = Analyzer({'device_mapping': {'中控': 'ivi_touch', '仪表': 'cluster_touch'}}, [])
    cases = {
        # 第一条正则可以识别紧跟在 [INFO] 标记后的设备名。
        '2026-07-20 [INFO]: head_touch[recv,1]': 'head_touch',
        '2026-07-20 [INFO]: IVI_TOUCH[recv,1]': 'IVI_TOUCH',
        # 日志级别标记的间距或布局变化时，第二条正则匹配触摸设备名。
        'prefix hvac_touch[recv,1] payload': 'hvac_touch',
        # 备用映射区分大小写并按子串匹配，无需左方括号。
        'malformed line containing ivi_touch without a bracket': 'ivi_touch',
        'ordinary line without a device marker': '未知设备',
        '2026-07-20 [INFO]: [malformed': '未知设备',
    }
    for line, expected in cases.items():
        assert analyzer._product_device(line) == expected


def test_product_device_characterization_preserves_regex_precedence_and_dynamic_names():
    analyzer = Analyzer({'device_mapping': {'中控': 'ivi_touch', '仪表': 'cluster_touch'}}, [])
    assert analyzer._product_device(
        'prefix [INFO]: custom-host[fn] ivi_touch[fn]'
    ) == 'custom-host'
    assert analyzer._product_device(
        'prefix ivi_touch[fn] cluster_touch[fn]'
    ) == 'ivi_touch'
    assert analyzer._product_device(
        'prefix new_panel_touch[fn]'
    ) == 'new_panel_touch'


def test_product_device_fast_reject_keeps_unmarked_ascii_lines_off_regex(monkeypatch):
    analyzer = Analyzer({'device_mapping': {}}, [])

    class _ExplodingPattern:
        def search(self, *args, **kwargs):
            raise AssertionError('device regex should not run for an impossible ASCII line')

    monkeypatch.setattr(analyzer_module, '_INFO_DEVICE_RE', _ExplodingPattern())
    monkeypatch.setattr(analyzer_module, '_TOUCH_DEVICE_RE', _ExplodingPattern())
    assert analyzer._product_device('ordinary runtime line without markers') == '未知设备'


def test_product_device_matches_pre_optimization_parser_over_a_generated_corpus():
    """对比预编译正则及预先计算设备关键字前后的识别结果。"""
    import re as _re

    mapping = {'中控': 'ivi_touch', '仪表': 'cluster_touch', '空': '', 'x': 'rear_touch'}

    def legacy_product_device(cfg, line):
        if isinstance(line, str) and line.isascii():
            folded = line.lower()
            if "[info]:" not in folded and "_touch[" not in folded:
                m = cfg.get("device_mapping", {}) or {}
                for _, key in m.items():
                    if key and key in line:
                        break
                else:
                    return "未知设备"
        m = _re.search(r"\[INFO\]:\s*([A-Za-z0-9_.-]+)\[", line, _re.IGNORECASE)
        if m:
            return m.group(1)
        m = _re.search(r"\b([A-Za-z0-9_.-]+_touch)\[", line, _re.IGNORECASE)
        if m:
            return m.group(1)
        m = cfg.get("device_mapping", {}) or {}
        for _, key in m.items():
            if key and key in line:
                return key
        return "未知设备"

    analyzer = Analyzer({'device_mapping': mapping}, [])
    cfg = {'device_mapping': mapping}

    markers = ['[INFO]:', '[info]:', '[Info]:', 'INFO:', '']
    hosts = ['ivi_touch', 'IVI_TOUCH', 'custom-host', 'a.b_c', 'ivi_touch cluster_touch', '']
    tails = ['[recv,1]', '[', '', ' [malformed', 'x[fn] cluster_touch[fn]']
    prefixes = ['2026-07-20 11:00:00.000 ', 'prefix ', '', '中文 ']
    lines = []
    for p in prefixes:
        for mk in markers:
            for h in hosts:
                for t in tails:
                    lines.append(f"{p}{mk} {h}{t}".strip())
    lines += [
        'malformed line containing ivi_touch without a bracket',
        'ordinary line without a device marker',
        'contains 中控 label but no bracket',
        'rear_touch[fn] only in mapping value',
        '', '   ', '\n',
        '2026 [INFO]: [only',
        'ext:[display_process_tp_point,1] ivi_touch[fn]',
    ]

    for line in lines:
        assert analyzer._product_device(line) == legacy_product_device(cfg, line), repr(line)


def test_serial_number_admission_skips_regex_for_impossible_ascii_line(tmp_path, monkeypatch):
    path = tmp_path / 'plain.log'
    path.write_text('ordinary runtime line without a serial marker\n', encoding='utf-8')
    analyzer = Analyzer({'device_mapping': {}, 'buttons': [], 'log_filters': {}}, [])
    original_search = analyzer_module.re.search

    def guarded_search(pattern, string, *args, **kwargs):
        if isinstance(pattern, str) and pattern.startswith('recv_serial_num'):
            raise AssertionError('serial regex should not run for an impossible ASCII line')
        return original_search(pattern, string, *args, **kwargs)

    monkeypatch.setattr(analyzer_module.re, 'search', guarded_search)
    result = analyzer.run([path])
    assert result.errors == []
    assert not [record for record in result.product_records if record[2] == 'serial']


def test_serial_number_admission_preserves_case_insensitive_match(tmp_path):
    path = tmp_path / 'serial.log'
    line = (
        '2026-07-20 11:29:43.863 [INFO]: ivi_touch[RECV_SERIAL_NUM,879] '
        'RECV DATA: SERIAL_NUM:2025091800001636'
    )
    path.write_text(line + '\n', encoding='utf-8')
    analyzer = Analyzer({'device_mapping': {}, 'buttons': [], 'log_filters': {}}, [])
    result = analyzer.run([path])
    serials = [record for record in result.product_records if record[2] == 'serial']
    assert len(serials) == 1
    assert serials[0][3] == line


def test_serial_number_admission_keeps_non_ascii_line_on_legacy_path(tmp_path):
    path = tmp_path / 'serial_non_ascii.log'
    line = (
        '2026-07-20 11:29:43.863 中文 [INFO]: ivi_touch[recv_serial_num,879] '
        'recv data: serial_num:2025091800001636'
    )
    path.write_text(line + '\n', encoding='utf-8')
    analyzer = Analyzer({'device_mapping': {}, 'buttons': [], 'log_filters': {}}, [])
    result = analyzer.run([path])
    serials = [record for record in result.product_records if record[2] == 'serial']
    assert len(serials) == 1
    assert serials[0][3] == line
