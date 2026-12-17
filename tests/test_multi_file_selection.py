from pathlib import Path
from core.extractor import Extractor
from core.scanner import LogScanner

def test_prepare_accepts_multiple_explicit_log_files(tmp_path):
    p2 = tmp_path / '2_2026-07-20.log'
    p1 = tmp_path / '1_2026-07-20.log'
    p1.write_text('a', encoding='utf-8')
    p2.write_text('b', encoding='utf-8')
    sources = Extractor().prepare([str(p2), str(p1)], {'extract': {}})
    assert {p.name for p in sources} == {p1.name, p2.name}
    scan = LogScanner().scan(sources)
    assert [p.name for p in scan.files] == [p1.name, p2.name]
