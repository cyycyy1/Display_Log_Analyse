"""标准帧和扩展帧归一化后的触摸事件。"""

import pytest

from config.config_loader import ConfigLoader
from core.analyzer import Analyzer
from services.touch_event_extractor import TouchEventExtractor


def _touch_line(ts, text_id, text_action, text_x, text_y, frame):
    return (
        f"{ts} [INFO]: ivi_touch[ads_touch_info_proc,1] "
        f"touch_num:1, id={text_id}, {text_action}, x={text_x}, y={text_y}, "
        f"standard frame:[{frame}]"
    )


@pytest.mark.parametrize(
    ("status", "expected_action"),
    [(0xC0, "down"), (0x90, "move"), (0xA0, "up")],
)
def test_touch_frame_bytes_are_authoritative_over_text_fields(status, expected_action):
    # 文字描述为 ID0 在 (1,1) 按下，实际动作、坐标和 ID5 均应取自报文。
    line = _touch_line(
        "2026-08-22 10:00:00.000",
        0,
        "down",
        1,
        1,
        f"0x01 0x01 0x05 0x{status:02X} 0x01 0x23 0x04 0x56",
    )

    events = TouchEventExtractor().extract([line])

    assert [(event["fingerId"], event["eventType"], event["x"], event["y"]) for event in events] == [
        ("ID5", expected_action, 0x0123, 0x0456)
    ]


def test_current_standard_and_extended_multitouch_order():
    line = (
        "2026-08-22 10:00:00.000 [INFO]: ivi_touch[ads_touch_info_proc,1] "
        "touch_num:3, id=0, down, x=1, y=1, "
        "standard frame:[0x01 0x03 "
        "0x01 0xC0 0x01 0x23 0x04 0x56 "
        "0x02 0x90 0x02 0x34 0x05 0x67], "
        "extended frame:[0x02 0x03 0xA0 0x03 0x45 0x06 0x78]"
    )

    events = TouchEventExtractor().extract([line])

    # 先输出标准帧的触点，再输出扩展帧的触点。
    assert [
        (event["fingerId"], event["eventType"], event["x"], event["y"])
        for event in events
    ] == [
        ("ID1", "down", 0x0123, 0x0456),
        ("ID2", "move", 0x0234, 0x0567),
        ("ID3", "up", 0x0345, 0x0678),
    ]


def test_analyzer_all_finger_leave_resets_state_before_next_touch(tmp_path):
    log = tmp_path / "touch.log"
    first_down = _touch_line(
        "2026-08-22 10:00:00.000", 0, "down", 1, 1,
        "0x01 0x01 0x01 0xC0 0x00 0x32 0x00 0x32",
    )
    second_down = _touch_line(
        "2026-08-22 10:00:02.000", 0, "down", 1, 1,
        "0x01 0x01 0x01 0xC0 0x00 0x3C 0x00 0x3C",
    )
    leave1 = "2026-08-22 10:00:01.000 [INFO]: ivi_touch[x,1] all finger leave!"
    leave2 = "2026-08-22 10:00:03.000 [INFO]: ivi_touch[x,1] all finger leave!"
    log.write_text("\n".join((first_down, leave1, second_down, leave2)), encoding="utf-8")

    cfg = ConfigLoader().load("config/chery_icc2_8155.json")
    cfg["_device"] = "中控"
    result = Analyzer(cfg, []).run([log])

    assert [event["eventType"] for event in result.touch_events] == [
        "down", "all_finger_leave", "down", "all_finger_leave"
    ]
