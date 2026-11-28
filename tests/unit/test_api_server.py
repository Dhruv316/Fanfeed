from fanfeed.api.server import HOST, build_uvicorn_config
from fanfeed.config.settings import Settings


def test_config_listens_on_all_interfaces_at_the_configured_port() -> None:
    config = build_uvicorn_config(Settings(port=9123))
    assert HOST == "0.0.0.0"
    assert config.host == "0.0.0.0"
    assert config.port == 9123


def test_config_uses_the_light_setup_and_leaves_logging_to_us() -> None:
    config = build_uvicorn_config(Settings())
    assert config.loop == "asyncio"
    assert config.http == "h11"
    assert config.log_config is None
