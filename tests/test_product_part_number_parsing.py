from services.product_service import ProductService


def _frame(frame_id, text, trailer):
    payload = " ".join(f"0x{byte:02x}" for byte in text.encode("ascii"))
    padding = "0 0 0"
    return f"log_buf[0x{frame_id} {payload} {padding} 0x{trailer:02x} ]"


def test_part_number_uses_protocol_field_boundary_not_printable_tail():
    line = _frame("33", "701000392AA", 0x7C)
    assert ProductService._parsed("33", line)["part_number"] == "701000392AA"


def test_software_part_number_uses_protocol_field_boundary_not_printable_tail():
    line = _frame("34", "S0000046151", 0x79)
    assert ProductService._parsed("34", line)["software_part_number"] == "S0000046151"


def test_printable_and_nonprintable_trailers_never_leak_into_fields():
    for trailer in (0x7C, 0x79, 0x7A, 0x41, 0x30, 0x5F, 0x89):
        assert ProductService._parsed("33", _frame("33", "701000392AA", trailer))["part_number"] == "701000392AA"
        assert ProductService._parsed("34", _frame("34", "S0000046151", trailer))["software_part_number"] == "S0000046151"


def test_real_device_samples_share_the_same_boundary():
    samples = {
        "cluster_touch": ("701000392AA", "S0000046151", 0x7C, 0x79),
        "ivi_touch": ("703006577AA", "S0000057240", 0x89, 0x7A),
        "head_touch": ("703002415AA", "S0000046118", 0x7C, 0x7C),
    }
    for part, software, part_tail, software_tail in samples.values():
        assert ProductService._parsed("33", _frame("33", part, part_tail))["part_number"] == part
        assert ProductService._parsed("34", _frame("34", software, software_tail))["software_part_number"] == software
