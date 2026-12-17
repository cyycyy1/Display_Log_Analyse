from pathlib import Path

import pytest

from config.profile_registry import ProfileRegistry
from core.analyzer import Analyzer
from services.product_service import ProductService


ROOT = Path(__file__).parents[1]


def _qnx_line(frame, values=None, device="ivi_touch", second=0):
    if values is None:
        values = [0] * 15
    if len(values) == 15:
        values = [*values[:-1], (frame + sum(values[:-1]) + 1) & 0xff]
    payload = " ".join(f"0x{value:x}" for value in values)
    return (
        f"2026-06-18 09:01:16.{second:03d} [INFO]: "
        f"{device}[x] log_buf[0x{frame:02x} {payload}]"
    )


def _supplier_line(code=1, device="ivi_touch", second=0):
    return _qnx_line(0x14, [code, 4, 1, 0] + [0] * 11, device, second)


def _touch_down_line(finger_id=1, x=92, y=1186, device="ivi_touch", second=0):
    x_hi, x_lo = divmod(x, 256)
    y_hi, y_lo = divmod(y, 256)
    frame = f"0x1 0x1 0x{finger_id:x} 0xc0 0x{x_hi:x} 0x{x_lo:x} 0x{y_hi:x} 0x{y_lo:x} 0x0 0x0 0x0 0x0"
    return (
        f"2026-06-18 09:01:16.{second:03d} [INFO]: {device}[ads_touch_info_proc,636] "
        f"touch_num:1, id=0, down, x={x}, y={y}, standard frame:[{frame}]"
    )


def _all_finger_leave_line(device="ivi_touch", second=0):
    return (
        f"2026-06-18 09:01:16.{second:03d} [INFO]: {device}[ads_touch_info_proc,657] "
        f"======all finger leave!======"
    )


def _analyze(tmp_path, lines, profile_id="chery_icc2_8155"):
    path = tmp_path / f"{profile_id}.log"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    profile = ProfileRegistry.discover(ROOT / "config").get(profile_id)
    cfg = profile.to_legacy_dict()
    cfg.pop("touch_trace", None)
    analyzer = Analyzer(cfg)
    return analyzer.run([path])


def test_handshake_does_not_discard_earlier_touch(tmp_path):
    result = _analyze(tmp_path, [
        _qnx_line(0x10),
        _touch_down_line(second=1),
        _qnx_line(0x10, second=2),
        _touch_down_line(second=3),
        _supplier_line(second=4),
    ])
    assert [e["sequence_index"] for e in result.touch_events] == [1, 3]


def test_touch_and_all_finger_leave_keep_source_order(tmp_path):
    # 全部手指离开事件没有帧数据，也必须保留在原始位置。
    lines = [
        _qnx_line(0x10, second=0),
        _touch_down_line(finger_id=1, second=1),
        _all_finger_leave_line(second=2),
        _touch_down_line(finger_id=1, x=500, y=500, second=3),
        _all_finger_leave_line(second=4),
        _supplier_line(second=5),
        _touch_down_line(finger_id=1, x=700, y=700, second=6),
        _all_finger_leave_line(second=7),
    ]
    result = _analyze(tmp_path, lines)

    assert [(e["fingerId"], e["eventType"]) for e in result.touch_events] == [
        ("ID1", "down"),
        ("*", "all_finger_leave"),
        ("ID1", "down"),
        ("*", "all_finger_leave"),
        ("ID1", "down"),
        ("*", "all_finger_leave"),
    ]

    assert [e["sequence_index"] for e in result.touch_events] == [1, 2, 3, 4, 6, 7]


@pytest.mark.parametrize("code,label", [(None, "-"), (1, "德赛"), (5, "伯泰克"), (0xFA, "未知(0xFA)")])
def test_vendor_is_display_only_across_devices(tmp_path, code, label):
    lines = [
        _touch_down_line(second=0),
        _supplier_line(2, "cluster_touch", 1),
        _touch_down_line(device="cluster_touch", second=2),
        _qnx_line(0x15, [13, 50, 7, 12] + [0] * 11, second=3),
    ]
    if code is not None:
        lines.append(_supplier_line(code, second=4))
    lines.extend([_all_finger_leave_line(second=5), _touch_down_line(second=6)])
    result = _analyze(tmp_path, lines)
    assert not result.errors
    products = {p["device"]: p["info"] for p in ProductService.build_multi(result.product_records)}
    assert products["ivi_touch"]["vendor"] == label
    assert products["ivi_touch"]["software_version"] == "07.12.00"
    assert products["cluster_touch"]["vendor"] == "东软"
    assert [(e["device"], e["eventType"]) for e in result.touch_events] == [
        ("ivi_touch", "down"), ("cluster_touch", "down"),
        ("ivi_touch", "all_finger_leave"), ("ivi_touch", "down"),
    ]


def test_vendor_change_is_recorded_without_interruption(tmp_path):
    result = _analyze(tmp_path, [
        _supplier_line(1), _touch_down_line(second=1), _supplier_line(0xFA, second=2),
        _touch_down_line(second=3), _supplier_line(5, second=4), _all_finger_leave_line(second=5),
    ])
    assert [event["sequence_index"] for event in result.touch_events] == [1, 3, 5]
    assert [item["new"] for event in result.product_changes for item in event["items"]
            if item["field"] == "vendor"] == ["未知(0xFA)", "伯泰克"]


def test_bad_short_frame_cannot_replace_last_valid_vendor(tmp_path):
    malformed = _qnx_line(0x14, [1, 4, 1, 0, 0]).replace("0x1 ", "bad-token ", 1)
    result = _analyze(tmp_path, [_supplier_line(5), malformed, _qnx_line(0x14, [1])])
    assert ProductService.build_multi(result.product_records)[0]["info"]["vendor"] == "伯泰克"
    assert not result.product_changes
