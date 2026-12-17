from services.product_service import ProductService


def _line(fid, payload, ts):
    return f"{ts} ads_service.241720 slog2 22016 [INFO]: ivi_touch[x] log_buf[0x{fid} {payload}]"


def test_product_change_evidence_keeps_before_after_and_15_20_frames():
    records = [
        ("ivi_touch", "15", _line("15", "0x0D 0x32 0x05 0x04 0x01 0x02 0x00 0x39 0x42 0x43 0x05 0x04", "2026-07-20 11:29:40.000")),
        ("ivi_touch", "20", _line("20", "0x30 0x30 0x30 0x30 0x30 0x30 0x30 0x30 0x00", "2026-07-20 11:29:40.100")),
        ("ivi_touch", "15", _line("15", "0x0D 0x32 0x06 0x00 0x01 0x02 0x00 0x39 0x42 0x43 0x05 0x05", "2026-07-20 11:29:43.848")),
        ("ivi_touch", "20", _line("20", "0x32 0x30 0x32 0x36 0x30 0x37 0x32 0x30 0x02", "2026-07-20 11:29:43.900")),
    ]
    changes = ProductService.detect_changes(records)
    assert len(changes) == 1
    evidence = changes[0]["evidence"]
    assert len(evidence) == 4
    assert "log_buf[0x15" in evidence[0]
    assert "log_buf[0x20" in evidence[1]
    assert "log_buf[0x15" in evidence[2]
    assert "log_buf[0x20" in evidence[3]
    assert evidence[0] != evidence[2]
    assert evidence[1] != evidence[3]
