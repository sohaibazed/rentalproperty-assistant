"""The env file: reading, updating in place, and the first-time setup command."""

import pytest

from rental_agent import cli, config, envfile


def test_read_takes_quoted_and_plain_values_and_skips_comments(tmp_path):
    path = tmp_path / "rental.env"
    path.write_text("# a comment\n"
                    "\n"
                    "A='pa$$w0rd \"quoted\" #hash'\n"
                    'B="double"\n'
                    "C=plain # trailing comment\n"
                    "# D='commented out'\n")
    assert envfile.read(path) == {"A": 'pa$$w0rd "quoted" #hash', "B": "double", "C": "plain"}


def test_read_without_a_file_is_empty(tmp_path):
    assert envfile.read(tmp_path / "missing.env") == {}


def test_update_changes_adds_and_removes_and_keeps_the_rest(tmp_path):
    path = tmp_path / "config" / "rental.env"
    path.parent.mkdir()
    path.write_text("# my note\nKEEP='1'\nCHANGE='old'\nREMOVE='x'\n")
    envfile.update(path, {"CHANGE": "new", "REMOVE": None, "ADD": '{"a":1}'})
    assert path.read_text() == "# my note\nKEEP='1'\nCHANGE='new'\nADD='{\"a\":1}'\n"
    assert oct(path.stat().st_mode)[-3:] == "600"
    assert not list(path.parent.glob("*.partial"))


@pytest.mark.parametrize("value", ["it's", "two\nlines"])
def test_update_refuses_a_value_the_format_cannot_hold(tmp_path, value):
    path = tmp_path / "rental.env"
    path.write_text("A='1'\n")
    with pytest.raises(ValueError, match="single quote or a line break"):
        envfile.update(path, {"B": value})
    assert path.read_text() == "A='1'\n"               # nothing written


def test_setting_prefers_the_environment_over_the_file(tmp_path, monkeypatch):
    path = tmp_path / "rental.env"
    path.write_text("RENTAL_UI_PASSWORD='from-file'\n")
    monkeypatch.setenv("RENTAL_ENV_FILE", str(path))
    monkeypatch.delenv("RENTAL_UI_PASSWORD", raising=False)
    assert config.setting("RENTAL_UI_PASSWORD") == "from-file"
    monkeypatch.setenv("RENTAL_UI_PASSWORD", "from-env")
    assert config.setting("RENTAL_UI_PASSWORD") == "from-env"


def test_database_url_in_the_environment_wins_over_the_file(monkeypatch):
    monkeypatch.setenv("RENTAL_DB_URL", "postgresql://test-db")
    settings = config.load_settings({"RENTAL_DB_URL": "postgresql://real-db"})
    assert settings.db_url == "postgresql://test-db"


def test_init_env_creates_the_file_once_and_never_changes_it(tmp_path, monkeypatch, capsys):
    path = tmp_path / "config" / "rental.env"
    monkeypatch.setenv("RENTAL_ENV_FILE", str(path))
    monkeypatch.setattr("builtins.input", lambda _: " Owner@Example.com ")
    monkeypatch.setattr(cli.getpass, "getpass", lambda _: "pass word $1")

    assert cli.main(["init-env"]) == 0
    first = envfile.read(path)
    assert first["RENTAL_UI_USERNAME"] == "owner@example.com"
    assert first["RENTAL_UI_PASSWORD"] == "pass word $1"
    assert all(len(first[name]) == 64 for name in cli.GENERATED)
    assert oct(path.stat().st_mode)[-3:] == "600"
    assert "CLOUDFLARE_TUNNEL_TOKEN" not in first            # only as a commented-out example

    assert cli.main(["init-env"]) == 0                 # asks nothing, changes nothing
    assert envfile.read(path) == first
    assert "nothing was missing" in capsys.readouterr().out


def test_init_env_saves_nothing_when_the_passwords_differ(tmp_path, monkeypatch):
    path = tmp_path / "rental.env"
    monkeypatch.setenv("RENTAL_ENV_FILE", str(path))
    monkeypatch.setattr("builtins.input", lambda _: "owner@example.com")
    answers = iter(["one", "two"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda _: next(answers))
    assert cli.main(["init-env"]) == 1
    assert envfile.read(path) == {}
