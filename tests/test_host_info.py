"""验证主机基本信息、跨文件变更以及无效日志处理。"""

from core.analyzer import Analyzer


def _part(value, offset="128*128"):
    return f"AIS.65571 MDSS_DrvConfig_GetEolcfg_Date:891 HIGH Offset: {offset}, GetEolcfg_Date: {value}."


def _config(name):
    return ("display.53275 [1][MDSS_DrvConfig_GetConfigFilePath:5023]"
            f"'DISPLAY_CATALOG_PATH' environment variable set, pParserCtx->pConfigFilePath = '{name}'")


def test_host_changes_across_files_and_rollback(tmp_path):
    first = tmp_path / "1.log"
    second = tmp_path / "2.log"
    first.write_text("\n".join([
        "2000-01-01 00:00:01.000 " + _part("703007266AA"),
        "2000-01-01 00:00:02.000 " + _config("/bin/qcdisplaycfg.xml"),
        "2000-01-01 00:00:03.000 " + _config("/other/qcdisplaycfg.xml"),
    ]), encoding="utf8")
    second.write_text("\n".join([
        "1970-01-01 00:00:01.106 " + _config("/bin/qcdisplaycfg_t26_e7_hud.xml"),
        "1970-01-01 00:00:01.351 " + _part("703007266AB").replace("891 HIGH", "433 ALWAYS"),
        "1970-01-01 00:00:02.001 " + _part("703007266AA"),
        _part("Chery-SV-1MP-2-CAMERA", "5760*128"),
        _part("0"), _part(""), _config(""), _config("/bin/invalid.txt"),
    ]), encoding="utf8")
    result = Analyzer({}).run([first, second])
    assert not result.errors and not result.product_records
    assert result.host_info == {"part_number": "703007266AA", "display_config": "qcdisplaycfg_t26_e7_hud.xml"}
    assert [e["sequence_index"] for e in result.product_changes] == [3, 4, 5]
    assert [e["items"][0]["label"] for e in result.product_changes] == ["屏参", "零件号", "零件号"]
    change = result.product_changes[0]
    assert change["timestamp"] == "1970-01-01 00:00:01.106"
    assert change["items"][0]["old_timestamp"] == "2000-01-01 00:00:03.000"
    assert "/other/qcdisplaycfg.xml" in change["evidence"][0]
    assert change["items"][0]["new"] == result.host_info["display_config"]


def test_host_state_resets_between_analyses(tmp_path):
    analyzer = Analyzer({})
    log = tmp_path / "input.log"
    log.write_text(_part("703007266AA"), encoding="utf8")
    assert analyzer.run([log]).host_info == {"part_number": "703007266AA"}
    log.write_text("\n".join([_part("0"), _part(""), _part("camera", "1128*128"),
                              _config("bad"), "unrelated GetEolcfg_Date: 123."]), encoding="utf8")
    result = analyzer.run([log])
    assert result.host_info == {} and not result.product_changes
