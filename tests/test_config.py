from config.config_loader import ConfigLoader
def test_config():
    c=ConfigLoader().validate({"device":"x"})
    assert c["version"]=="2.0"
