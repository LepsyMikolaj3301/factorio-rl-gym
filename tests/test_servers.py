import json
import re

import pytest
from factorio_rcon import RCONConnectError

from factorio_rl_gym import servers
from factorio_rl_gym.servers import Server, ServerError, list_servers, start_servers, stop_servers


class FakeDocker:
    """Records docker calls and tracks which containers exist."""

    def __init__(self):
        self.calls = []
        self.containers = {}
        self.fail_start_of = None
        self.running = "true"

    def __call__(self, command, *args):
        self.calls.append((command, *args))
        match command:
            case "create":
                name = args[args.index("--name") + 1]
                self.containers[name] = args[args.index("--publish") + 1].split(":")[1]
            case "start" if args[0] == self.fail_start_of:
                raise ServerError("port is already allocated")
            case "rm":
                for name in args[2:]:
                    del self.containers[name]
            case "ps":
                return "\n".join(self.containers)
            case "inspect" if args[0] == "--format":
                return self.running
            case "inspect":
                return json.dumps([self._info(name) for name in args])
            case "logs":
                return "the reason"
        return ""

    def _info(self, name):
        ports = {servers.CONTAINER_RCON_PORT: [{"HostPort": self.containers[name]}]}
        return {"Name": f"/{name}", "NetworkSettings": {"Ports": ports}}


class FakeConnection:
    def close(self):
        pass


@pytest.fixture
def docker(monkeypatch):
    fake = FakeDocker()
    monkeypatch.setattr(servers, "_docker", fake)
    monkeypatch.setattr(servers.time, "sleep", lambda _: None)
    monkeypatch.setattr(Server, "connect", lambda self, timeout: FakeConnection())
    return fake


def test_start_list_and_stop(docker):
    started = start_servers(2, first_port=5000)
    assert [server.port for server in started] == [5000, 5001]
    assert list_servers() == started
    stop_servers(started[:1])
    assert list_servers() == started[1:]
    stop_servers()
    assert list_servers() == []
    stop_servers()


def test_servers_are_published_on_localhost_only(docker):
    start_servers(1, first_port=5000)
    create = docker.calls[0]
    assert create[create.index("--publish") + 1].startswith("127.0.0.1:")


def test_image_is_pinned_by_digest(docker):
    start_servers(1)
    assert re.search(r":\d+\.\d+\.\d+@sha256:[0-9a-f]{64}$", docker.calls[0][-2])


def test_failed_start_removes_everything_it_created(docker):
    docker.fail_start_of = "factorio-rl-gym-5001"
    with pytest.raises(ServerError, match="already allocated"):
        start_servers(3, first_port=5000)
    assert docker.containers == {}


def test_name_conflict_leaves_the_existing_server_alone(docker, monkeypatch):
    existing = start_servers(1, first_port=5000)

    def refuse_create(command, *args):
        if command == "create":
            raise ServerError("name is already in use")
        return docker(command, *args)

    monkeypatch.setattr(servers, "_docker", refuse_create)
    with pytest.raises(ServerError, match="in use"):
        start_servers(1, first_port=5000)
    assert list_servers() == existing


def test_interrupted_create_leaves_nothing_behind(docker, monkeypatch):
    def interrupt_after_create(command, *args):
        result = docker(command, *args)
        if command == "create":
            raise KeyboardInterrupt
        return result

    monkeypatch.setattr(servers, "_docker", interrupt_after_create)
    with pytest.raises(KeyboardInterrupt):
        start_servers(1, first_port=5000)
    assert docker.containers == {}


def test_waits_until_rcon_accepts_connections(docker, monkeypatch):
    attempts = []

    def connect(self, timeout):
        attempts.append(self.port)
        if len(attempts) < 3:
            raise RCONConnectError("not yet")
        return FakeConnection()

    monkeypatch.setattr(Server, "connect", connect)
    start_servers(1)
    assert len(attempts) == 3


def test_crashed_server_reports_its_log(docker):
    docker.running = "false"
    with pytest.raises(ServerError, match="the reason"):
        start_servers(1)


def test_slow_server_times_out(docker):
    with pytest.raises(ServerError, match="not ready"):
        start_servers(1, ready_timeout=0)


def test_count_must_be_positive(docker):
    with pytest.raises(ValueError, match="count"):
        start_servers(0)


def test_docker_errors_are_readable(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(ServerError, match="not installed"):
        list_servers()
    script = tmp_path / "docker"
    script.write_text("#!/bin/sh\necho 'permission denied' >&2\nexit 1\n")
    script.chmod(0o755)
    with pytest.raises(ServerError, match="docker ps failed: permission denied"):
        list_servers()


@pytest.mark.live
def test_live_server_accepts_commands(live_server):
    connection = live_server.connect()
    # Factorio answers the first Lua command only with a warning about achievements.
    connection.send_command("/sc rcon.print(1)")
    assert connection.send_command("/sc rcon.print(script.active_mods.base)") == "2.0.73"
    assert live_server in list_servers()


@pytest.mark.live
def test_updates_run_on_one_thread(live_server):
    # Factorio silently ignores unknown or misplaced settings, and more threads are much slower.
    assert "update-runner-threads-count = 1\n" in servers._docker("logs", live_server.name)
