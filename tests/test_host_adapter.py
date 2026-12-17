from pathlib import Path

from config.project_profile import ProjectProfile
from core.host_adapter import CheryHostAdapter, DefaultHostAdapter, HostAdapterRegistry
from core.log_source_policy import LogSourcePolicy
from services.product_service import ProductService


def test_default_adapter_is_noop_and_chery_adapter_is_registered():
    default = DefaultHostAdapter()
    assert default.normalize_raw_line(b"x", "desay8155") == b"x"
    chery = HostAdapterRegistry.get("chery_icc2_8155")
    assert isinstance(chery, CheryHostAdapter)
    assert chery.device_role("ivi_touch") == "PRIMARY_TOUCH"
    assert chery.device_role("cluster_touch") == "CLUSTER"


def test_product_naming_policy_preserves_chery_public_output():
    adapter = CheryHostAdapter()
    assert adapter.product_event_naming("boot_version", [1, 2, 3, 4]) == "BOOT_CHERY_DDIS_0102_03_04"
    assert ProductService._parsed("19", "log_buf[0x19 0x01 0x02 0x03 0x04]", adapter.product_event_naming)["boot_version"] == "BOOT_CHERY_DDIS_0102_03_04"


def test_synthetic_oem_b_runs_policy_extractor_and_scanner(tmp_path):
    from core.extractor import Extractor
    from core.scanner import LogScanner
    profile = ProjectProfile.from_config({
        'host': {'id': 'synthetic_oem_b', 'display_name': 'Synthetic OEM B'},
        'protocols': {'touch': 'desay8155'},
        'log_sources': {'archive_paths': ['vendor/runtime'], 'directory_rules': [{'extension': '.log', 'directory': 'vendor/runtime'}], 'ignored_extensions': []},
    })
    log = tmp_path / 'vendor' / 'runtime' / '1_capture.log'
    log.parent.mkdir(parents=True)
    log.write_text('shared desay8155 frame', encoding='utf-8')
    policy = LogSourcePolicy.from_log_sources(profile.log_sources)
    roots = Extractor().prepare(tmp_path, {}, policy)
    assert roots == [log.parent]
    result = LogScanner(policy).scan(roots)
    assert result.files == [log]
