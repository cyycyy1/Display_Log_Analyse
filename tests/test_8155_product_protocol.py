"""奇瑞 8155 产品信息按《显示屏与主机通讯规范》V18 解析。"""

import pytest

from core.analyzer import Analyzer
from services.product_service import ProductService


def _frame(cmd, data=(), ext=0, corrupt=False):
    body = bytes(data)
    if cmd != 0x32:
        body = body.ljust(13, b"\0")
    payload = bytes([cmd]) + body + bytes([ext])
    checksum = (sum(payload) + 1) & 255
    return " ".join(f"0x{x:02x}" for x in [*payload, checksum ^ int(corrupt)])


def _log(payload, cluster=False):
    if cluster:
        return f"2026-08-19 17:45:43.960 ads_cluster.12 slog 1 DESAY_SV_[ads_process_messages,1488]-[{payload}]"
    return f"2026-08-19 17:45:43.960 mtouch.123 slog 200 ads_ivi[INFO]: [ads_process_messages,1125] [{payload}]"


def _run(tmp_path, *sources):
    files = []
    for index, lines in enumerate(sources):
        path = tmp_path / f"{index}.log"
        path.write_text("\n".join(lines), encoding="utf-8")
        files.append(path)
    cfg = {"host": {"id": "chery_icc2_8155"}}
    result = Analyzer(cfg).run(files)
    assert not result.errors
    products = ProductService.build_multi(result.product_records)
    return result, {entry["device"]: entry["info"] for entry in products}


@pytest.mark.parametrize("code,name", [(1, "德赛"), (13, "弗吉亚"), (14, "欧摩威（大陆）"), (0xFE, "未知(0xFE)")])
def test_vendor_and_bad_checksum(tmp_path, code, name):
    bad = _frame(0x14, [1, 4, 1], corrupt=True)
    result, products = _run(tmp_path, [
        _log(_frame(0x14, [code, 4, 1])),
        _log(bad),
        f"2026-08-19 17:45:44.960 [INFO]: ivi_touch[x] log_buf[{bad}]",
    ])
    assert result.stats["invalid_protocol_frames"] == 2
    assert result.stats["line_count"] == 3
    assert products["ivi_touch"]["vendor"] == name
    assert not result.product_changes


def test_versions_and_tk_changes(tmp_path):
    result, products = _run(tmp_path, [
        _log(_frame(0x15, [13, 50, 7, 12, 3, 4, 5, 65, 66, 67, 8, 9])),
        _log(_frame(0x46, range(1, 13))),
        _log(_frame(0x46, [4, 2, 3, 1, *range(5, 13)])),
    ])
    info = products["ivi_touch"]
    assert len(info) == 19
    assert info["software_version"] == "07.12.00"
    assert info["hardware_version"] == "1.3.5"
    assert info["instrument_tk_version"] == "04.02.03"
    assert info["ivi_tk_version"] == "01.05.06"
    assert info["tcon_version"] == "07.08.09"
    assert info["osd_version"] == "10.11.12"
    change, = result.product_changes
    assert change["severity"] == "software"
    assert {item["field"] for item in change["items"]} == {"instrument_tk_version", "ivi_tk_version"}


@pytest.mark.parametrize("date,method,expected,label", [
    (b"00000000", 0, "未升级", "默认值"),
    (b"20240229", 1, "20240229", "U 盘升级"),
    (b"20250229", 2, "-", "OTA 升级"),
    (b"2025121?", 51, "-", "-"),
])
def test_upgrade_fields(tmp_path, date, method, expected, label):
    _, products = _run(tmp_path, [_log(_frame(0x20, date + bytes([method])))])
    info = products["ivi_touch"]
    assert (info["upgrade_date"], info["upgrade_method"]) == (expected, label)


def test_serial_evidence_and_device_isolation(tmp_path):
    result, products = _run(tmp_path, [
        _log(_frame(0x31, b"202310110000Z")),
        _log(_frame(0x31, b"202310110001", ext=6)),
        _log(_frame(0x31, b"202310110002", ext=5), True),
        _log(_frame(0x32, b"AB"), True),
        _log(_frame(0x32, b"CD\0")),
    ])
    assert products["cluster_touch"]["serial_number"] == "202310110002AB"
    assert products["ivi_touch"]["serial_number"] == "202310110001CD"
    change, = result.product_changes
    item, = change["items"]
    assert (item["old"], item["new"]) == ("202310110000", "202310110001CD")
    assert "log_buf[0x31" in item["new_line"] and "log_buf[0x32" in item["new_line"]


def test_unmatched_extensions_leave_previous_value_intact(tmp_path):
    head = _log(_frame(0x31, b"202310110001", ext=5))
    tail = _log(_frame(0x32, b"AB"))
    result, products = _run(tmp_path, [
        "2026-08-19 17:45:42.960 [INFO]: ivi_touch[recv_serial_num,879] recv data: serial_num:OLD",
        tail, head, _log(_frame(0x32, b"A")),
        head, _log(_frame(0x32, b"AB", corrupt=True)), tail,
        head, _log(_frame(0x10)), tail,
        head, _log(_frame(0x32, b"AB", ext=1)),
        head, _log(_frame(0x32, b"A\xff")),
        _log(_frame(0x31, b"20231011ABCD")),
        head,
    ], [tail])
    assert products["ivi_touch"]["serial_number"] == "OLD"
    assert not result.product_changes
