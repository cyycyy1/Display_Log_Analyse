from services.product_service import ProductService


def _line(fid, payload, ts):
    return f"{ts} ads_service.241720 slog2 22016 [INFO]: ivi_touch[x] log_buf[0x{fid} {payload}]"


def test_product_change_order_follows_raw_record_order_even_when_timestamps_go_back():
    # 按日志出现顺序先收到 7 月 20 日的报文，再收到 7 月 21 日的报文。
    records = [
        ("ivi_touch", "20", _line("20", "0x32 0x30 0x32 0x36 0x30 0x37 0x32 0x30 0x02", "2026-07-21 19:05:11.561")),
        ("ivi_touch", "20", _line("20", "0x32 0x30 0x32 0x36 0x30 0x37 0x32 0x31 0x02", "2026-07-21 19:06:19.703")),
    ]
    changes = ProductService.detect_changes(records)
    assert len(changes) == 1
    item = changes[0]["items"][0]
    assert item["old"] == "20260720"
    assert item["new"] == "20260721"


def test_upgrade_method_label_is_not_printed_as_upgrade_date():
    records = [
        ("ivi_touch", "20", _line("20", "0x32 0x30 0x32 0x36 0x30 0x37 0x32 0x30 0x02", "2026-07-21 19:05:11.561")),
        ("ivi_touch", "20", _line("20", "0x32 0x30 0x32 0x36 0x30 0x37 0x32 0x31 0x01", "2026-07-21 19:06:19.703")),
    ]
    changes = ProductService.detect_changes(records)
    assert len(changes) == 1
    labels = [x["label"] for x in changes[0]["items"]]
    assert labels == ["最近一次升级日期", "升级方式"]
