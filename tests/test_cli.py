import pytest

from factorio_rl_gym import cli
from factorio_rl_gym.servers import Server, ServerError


def test_start_passes_options_and_prints_servers(monkeypatch, capsys):
    monkeypatch.setattr(cli, "start_servers", lambda count, port: [Server("a", port + count)])
    assert cli.main(["start", "-n", "2", "--port", "5000"]) == 0
    assert capsys.readouterr().out == "a  127.0.0.1:5002\n"


def test_list(monkeypatch, capsys):
    monkeypatch.setattr(cli, "list_servers", lambda: [Server("a", 1)])
    assert cli.main(["list"]) == 0
    assert "127.0.0.1:1" in capsys.readouterr().out


def test_stop(monkeypatch):
    stopped = []
    monkeypatch.setattr(cli, "stop_servers", lambda: stopped.append(True))
    assert cli.main(["stop"]) == 0
    assert stopped


def test_errors_go_to_stderr(monkeypatch, capsys):
    def fail():
        raise ServerError("no docker")

    monkeypatch.setattr(cli, "list_servers", fail)
    assert cli.main(["list"]) == 1
    assert capsys.readouterr().err == "no docker\n"


def test_command_is_required():
    with pytest.raises(SystemExit):
        cli.main([])
