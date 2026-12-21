import pytest

from woo_mcp.config import ConfigError, Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ["WOO_URL", "WOO_CONSUMER_KEY", "WOO_CONSUMER_SECRET", "WOO_DEMO", "WOO_ALLOW_WRITES", "WOO_TIMEOUT"]:
        monkeypatch.delenv(name, raising=False)


def test_demo_needs_no_credentials(monkeypatch):
    monkeypatch.setenv("WOO_DEMO", "true")
    assert Settings.from_env(env_file=None).demo is True


def test_missing_credentials_are_named(monkeypatch):
    monkeypatch.setenv("WOO_URL", "https://shop.example")
    with pytest.raises(ConfigError, match="WOO_CONSUMER_KEY, WOO_CONSUMER_SECRET"):
        Settings.from_env(env_file=None)


def test_url_must_have_scheme(monkeypatch):
    monkeypatch.setenv("WOO_URL", "shop.example")
    monkeypatch.setenv("WOO_CONSUMER_KEY", "ck")
    monkeypatch.setenv("WOO_CONSUMER_SECRET", "cs")
    with pytest.raises(ConfigError, match="http"):
        Settings.from_env(env_file=None)


def test_reads_env_file_without_overriding_real_env(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text(
        "WOO_URL=https://from-file.example/\nWOO_CONSUMER_KEY='ck_file'\nWOO_CONSUMER_SECRET=cs_file\n# comment\n"
    )
    monkeypatch.setenv("WOO_CONSUMER_KEY", "ck_env")
    settings = Settings.from_env(env_file=env)
    assert settings.consumer_key == "ck_env"
    assert settings.consumer_secret == "cs_file"
    assert settings.api_base == "https://from-file.example/wp-json/wc/v3"
    assert settings.allow_writes is False


def test_http_refuses_public_bind_without_opt_in(capsys):
    import pytest

    from woo_mcp.__main__ import main

    with pytest.raises(SystemExit) as exc:
        main(["--demo", "--http", "--host", "0.0.0.0"])
    assert exc.value.code == 2 and "--allow-remote" in capsys.readouterr().err
