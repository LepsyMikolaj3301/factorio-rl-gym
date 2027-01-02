import json
import multiprocessing
import os
import signal
import socket
import threading
import time

import pytest
from factorio_rcon import RCONConnectError

from factorio_rl_gym import servers
from factorio_rl_gym.servers import (
    Server,
    ServerError,
    list_servers,
    start_owned_servers,
    start_servers,
    stop_owned_servers,
    stop_servers,
)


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
    [create] = [call for call in docker.calls if call[0] == "create"]
    assert create[create.index("--publish") + 1].startswith("127.0.0.1:")


def test_the_mods_folder_is_mounted_by_its_absolute_path(docker, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / 'my "mods"').mkdir()
    for mods in ('my "mods"', '~/my "mods"', tmp_path / 'my "mods"'):
        start_servers(1, mods=mods)
        [create] = [call for call in docker.calls if call[0] == "create"]
        mount = create[create.index("--mount") + 1]
        assert mount == f'type=bind,"source={tmp_path}/my ""mods""",target=/rl-gym-mods,readonly'
        docker.calls.clear()


@pytest.mark.parametrize("start", [start_servers, start_owned_servers])
def test_a_wrong_mods_folder_starts_nothing(docker, tmp_path, start):
    with pytest.raises(ValueError, match=r"not found: .*/missing"):
        start(1, mods=tmp_path / "missing")
    (tmp_path / "info.json").touch()
    with pytest.raises(ValueError, match="itself a mod"):
        start(1, mods=tmp_path)
    with pytest.raises(ValueError, match="empty"):
        start(1, mods="")
    closed = tmp_path / "closed"
    closed.mkdir(mode=0)
    with pytest.raises(ValueError, match="closed/mods"):  # not a PermissionError
        start(1, mods=closed / "mods")
    assert docker.calls == []


def test_failed_start_removes_everything_it_created(docker):
    docker.fail_start_of = "factorio-rl-gym-5001"
    with pytest.raises(ServerError, match="already allocated"):
        start_servers(3, first_port=5000)
    assert docker.containers == {}


def test_name_conflict_leaves_the_existing_server_alone(docker, monkeypatch):
    existing = start_servers(1, first_port=5001)

    def refuse_taken_name(command, *args):
        if command == "create" and existing[0].name in args:
            raise ServerError("name is already in use")
        return docker(command, *args)

    monkeypatch.setattr(servers, "_docker", refuse_taken_name)
    with pytest.raises(ServerError, match="in use"):
        start_servers(3, first_port=5000)
    assert list_servers() == existing


def fail():
    raise ServerError("no space left")


def press_ctrl_c():
    main = threading.main_thread().ident
    assert main is not None
    threading.Event().wait(0.05)  # the main thread is now waiting for the containers
    signal.pthread_kill(main, signal.SIGINT)


@pytest.mark.parametrize(
    ("stop", "error"), [(fail, ServerError), (press_ctrl_c, KeyboardInterrupt)]
)
def test_cleanup_waits_for_containers_still_being_created(docker, monkeypatch, stop, error):
    slow_create_began = threading.Event()

    def docker_with_slow_create(command, *args):
        if command == "create" and "factorio-rl-gym-5000" in args:
            assert slow_create_began.wait(5)
            stop()
        elif command == "create":
            slow_create_began.set()
            threading.Event().wait(0.2)  # long enough for a cleanup that does not wait
        return docker(command, *args)

    monkeypatch.setattr(servers, "_docker", docker_with_slow_create)
    with pytest.raises(error):
        start_servers(2, first_port=5000)
    assert any("factorio-rl-gym-5001" in call for call in docker.calls if call[0] == "create")
    assert docker.containers == {}


def test_container_created_after_the_cleanup_is_removed(docker, monkeypatch):
    cleanup_is_over = threading.Event()
    removed = threading.Event()

    def docker_with_late_create(command, *args):
        if command == "create":
            press_ctrl_c()
            press_ctrl_c()  # ends the wait for this very call
            assert cleanup_is_over.wait(5)
        result = docker(command, *args)
        if command == "rm":
            removed.set()
        return result

    monkeypatch.setattr(servers, "_docker", docker_with_late_create)
    with pytest.raises(KeyboardInterrupt):
        start_servers(1)
    cleanup_is_over.set()
    assert removed.wait(5)
    assert docker.containers == {}


def test_missing_image_is_downloaded_first(docker, monkeypatch):
    def without_image(command, *args):
        result = docker(command, *args)
        if command == "image":
            raise ServerError("no such image")
        return result

    monkeypatch.setattr(servers, "_docker", without_image)
    start_servers(1)
    assert [call[0] for call in docker.calls][:3] == ["image", "pull", "create"]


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


def test_crashed_server_reports_its_log(docker, monkeypatch):
    def refuse(self, timeout):
        raise RCONConnectError("refused")

    monkeypatch.setattr(Server, "connect", refuse)
    docker.running = "false"
    with pytest.raises(ServerError, match="the reason"):
        start_servers(1)


def test_a_long_crash_log_is_cut_to_the_error():
    noise = [f"0.1 Info {i}" for i in range(30)]
    trace = [f"stack {i}" for i in range(30)]
    error = ["0.2 Error Util.cpp:81: my mistake", *trace]
    assert servers._useful_part("\n".join([*noise, *error])) == "\n".join(error)
    assert servers._useful_part("\n".join(noise)) == "\n".join(noise[-20:])
    harmless = ["0.0 Error not important", *noise, *noise]
    shown = servers._useful_part("\n".join([*harmless, *error])).splitlines()
    assert shown == [*harmless[:50], "[...]", *error[-20:]]


def test_docker_output_that_is_not_text_is_readable(monkeypatch, tmp_path):
    (tmp_path / "docker").write_text("#!/bin/sh\nprintf 'bad \\377 byte'\n")
    (tmp_path / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    assert servers._docker("logs") == "bad \ufffd byte"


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


def test_ctrl_c_does_not_reach_docker(monkeypatch, tmp_path):
    script = tmp_path / "docker"
    # Signals its whole process group, which must not include this test.
    script.write_text("#!/bin/sh\ntrap '' INT\nkill -INT 0\necho finished\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert servers._docker("create") == "finished"


@pytest.fixture
def owned_docker(monkeypatch, tmp_path):
    """A docker whose containers write a line to the returned file when their input ends."""
    ended = tmp_path / "ended"
    ended.touch()
    script = tmp_path / "docker"
    script.write_text(f"""#!/bin/sh
        [ "$1" = run ] || exit 0
        if [ -e {tmp_path}/broken ]; then echo "port is already allocated" >&2; exit 125; fi
        echo started
        while read -r _; do :; done
        echo ended >> {ended}
        echo "the reason" >&2
    """)
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setattr(Server, "connect", lambda self, timeout: FakeConnection())
    return ended


def test_owned_servers_run_until_they_are_stopped(owned_docker):
    started = start_owned_servers(2)
    assert started[1].port == started[0].port + 1
    assert [server._process.poll() for server in started] == [None, None]
    stop_owned_servers(started)
    stop_owned_servers(started)
    assert owned_docker.read_text() == "ended\n" * 2


def test_owned_servers_stop_when_nothing_refers_to_them(owned_docker):
    started = start_owned_servers(2)
    processes = [server._process for server in started]
    del started
    for process in processes:
        process.wait(5)
    assert owned_docker.read_text() == "ended\n" * 2


def test_forked_children_do_not_keep_owned_servers_alive(owned_docker):
    [server] = start_owned_servers(1)
    fork = multiprocessing.get_context("fork")
    child = fork.Process(target=time.sleep, args=(60,), daemon=True)
    child.start()
    stop_owned_servers([server])
    assert owned_docker.read_text() == "ended\n"
    assert child.is_alive()
    child.kill()
    child.join()


def test_stopping_gives_up_when_docker_is_stuck(owned_docker, monkeypatch):
    started = start_owned_servers(2)
    monkeypatch.setattr(servers, "_STOP_TIMEOUT", 0.1)
    for server in started:
        server._process.send_signal(signal.SIGSTOP)
    with pytest.warns(RuntimeWarning, match="has not stopped") as warned:
        stop_owned_servers(started)
    assert len(warned) == 2
    for server in started:
        server._process.send_signal(signal.SIGCONT)
        server._process.wait(5)
    assert owned_docker.read_text() == "ended\n" * 2


def test_a_taken_port_is_an_error_although_a_server_answers_there(owned_docker):
    (owned_docker.parent / "broken").touch()
    with pytest.raises(ServerError, match="exited:\nport is already allocated"):
        start_owned_servers(1)


def test_an_owned_server_that_crashes_shows_its_log(owned_docker, monkeypatch):
    def crash(self, timeout):
        self._lifeline.close()
        self._process.wait()
        raise RCONConnectError("refused")

    monkeypatch.setattr(Server, "connect", crash)
    with pytest.raises(ServerError, match="exited:\nthe reason"):
        start_owned_servers(1)


def test_a_failed_start_stops_the_owned_servers(owned_docker):
    with pytest.raises(ServerError, match="not ready"):
        start_owned_servers(2, ready_timeout=0)
    assert owned_docker.read_text() == "ended\n" * 2


def test_a_script_imported_by_a_worker_starts_no_servers(monkeypatch):
    monkeypatch.setattr(multiprocessing.current_process(), "_inheriting", True, raising=False)
    with pytest.raises(RuntimeError, match="__main__"):
        start_owned_servers(1)


def test_ports_in_use_are_skipped(monkeypatch):
    is_free = servers._is_free
    with socket.create_server(("127.0.0.1", 0)) as used:
        port = used.getsockname()[1]
        choices = iter([port - 1, port + 1])
        monkeypatch.setattr(servers.random.SystemRandom, "randrange", lambda *args: next(choices))
        monkeypatch.setattr(servers, "_is_free", lambda p: p != port or is_free(p))
        assert servers._free_ports(2) == port + 1


def test_no_free_ports_is_an_error(monkeypatch):
    monkeypatch.setattr(servers, "_is_free", lambda port: False)
    with pytest.raises(ServerError, match="free ports"):
        servers._free_ports(2)
