"""Start and stop Factorio servers in Docker, one container per server."""

import json
import multiprocessing
import os
import random
import socket
import subprocess
import tempfile
import threading
import time
import warnings
import weakref
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from factorio_rcon import RCONBaseError, RCONClient

#: Pinned by digest because upstream rebuilds its tags: a release always runs the same server.
IMAGE = (
    "factoriotools/factorio:2.0.73"
    "@sha256:6471fbfb7eab3abf55bb53fed632606ecf17bf930891bccddff724afab9ed94c"
)
LABEL = "factorio-rl-gym"
CONTAINER_RCON_PORT = "27015/tcp"
DEFAULT_PORT = 27000
#: Servers listen on localhost only, so this is not a secret.
RCON_PASSWORD = "factorio"

_SERVER_DIR = Path(__file__).parent / "server"
#: Stopping takes about a second, so after this long Docker itself must be stuck.
_STOP_TIMEOUT = 10.0


class ServerError(RuntimeError):
    """Docker or a Factorio server failed."""


@dataclass(frozen=True)
class Server:
    """A running Factorio server."""

    name: str
    port: int

    def connect(self, timeout: float = 30.0) -> RCONClient:
        """Open a new RCON connection."""
        return connect(self.port, timeout)

    def _raise_if_exited(self) -> None:
        if (log := self._crash_log()) is not None:
            raise ServerError(f"{self.name} exited:\n{log}")

    def _crash_log(self) -> str | None:
        """Return the end of the log if the server is no longer running."""
        if _docker("inspect", "--format", "{{.State.Running}}", self.name) == "true":
            return None
        return _useful_part(_docker("logs", self.name))


@dataclass(frozen=True)
class OwnedServer(Server):
    """A server that ends with the process that started it, even if that is killed.

    It stops when the standard input of its ``docker run`` closes. Only this process holds the
    other end, and the operating system closes it when the process is gone.
    """

    _process: subprocess.Popen[bytes]
    _lifeline: IO[bytes]
    _started: IO[bytes]
    _log: IO[bytes]

    def _crash_log(self) -> str | None:
        if self._process.poll() is None:
            return None
        self._log.seek(0)
        return _useful_part(self._log.read().decode(errors="replace"))


def _useful_part(log: str) -> str:
    """Return what follows Factorio's first error, or the end of the log if it shows none.

    A mod can log a harmless error long before the real one, so the end is always included.
    """
    lines = log.splitlines()
    first_error = next((i for i, line in enumerate(lines) if " Error " in line), -20)
    lines = lines[first_error:]
    if len(lines) > 70:
        lines = [*lines[:50], "[...]", *lines[-20:]]
    return "\n".join(lines)


_lifelines: weakref.WeakSet[IO[bytes]] = weakref.WeakSet()


def _close_lifelines() -> None:
    for lifeline in list(_lifelines):
        lifeline.close()


# A forked child gets a copy of every lifeline and would keep the servers alive.
if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_close_lifelines)


def connect(port: int, timeout: float = 30.0) -> RCONClient:
    """Open an RCON connection to the server on ``port``."""
    return RCONClient("127.0.0.1", port, RCON_PASSWORD, timeout=timeout)


def _docker(*args: str) -> str:
    try:
        # In its own session, docker does not get the terminal's Ctrl-C, which could end it halfway
        # and hide whether it did its work.
        result = subprocess.run(
            ["docker", *args],
            capture_output=True,
            text=True,
            errors="replace",  # mods can log anything
            check=False,
            start_new_session=True,
        )
    except FileNotFoundError as error:
        raise ServerError("Docker is not installed or not on PATH") from error
    if result.returncode != 0:
        raise ServerError(f"docker {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def start_servers(
    count: int = 1,
    first_port: int = DEFAULT_PORT,
    ready_timeout: float = 120.0,
    mods: str | os.PathLike[str] | None = None,
) -> list[Server]:
    """Start ``count`` servers on consecutive ports and wait until they accept commands.

    ``mods`` is a folder of Factorio mods, unpacked or zipped, for the servers to load.
    If any server fails, all servers started by this call are removed again.
    """
    mount = _mods_mount(mods)
    _prepare(count)
    servers = [Server(f"{LABEL}-{port}", port) for port in range(first_port, first_port + count)]
    # Only these are removed on failure: a refused name may belong to a server already running.
    created: list[Server] = []
    failed = threading.Event()

    def start(server: Server) -> None:
        _docker("create", *mount, *_create_args(server))
        created.append(server)
        if failed.is_set():  # a second Ctrl-C let the cleanup run before this container existed
            stop_servers([server])
        else:
            _docker("start", server.name)

    try:
        # Leaving the pool waits for calls in flight, so `created` is complete before the cleanup.
        with ThreadPoolExecutor() as pool:
            list(pool.map(start, servers))
        _wait_until_ready(servers, ready_timeout)
    except BaseException:
        failed.set()  # before the cleanup, so that no container is missed by both
        stop_servers(created)
        raise
    return servers


def start_owned_servers(
    count: int, ready_timeout: float = 120.0, mods: str | os.PathLike[str] | None = None
) -> list[OwnedServer]:
    """Start servers on free ports that end with this process, however it ends.

    ``mods`` is the same as for :func:`start_servers`.
    """
    # Starting the workers would fail with the same advice, but only after starting more servers.
    if getattr(multiprocessing.current_process(), "_inheriting", False):
        raise RuntimeError(
            "a worker process imported your script and reached the code that starts servers; "
            'put that code under `if __name__ == "__main__":`'
        )
    mount = _mods_mount(mods)
    _prepare(count)
    first_port = _free_ports(count)
    servers: list[OwnedServer] = []
    try:
        for port in range(first_port, first_port + count):
            servers.append(_run_owned(Server(f"{LABEL}-{port}", port), mount))
        for server in servers:
            # Without this line docker failed, and the port may lead to somebody else's server.
            if not server._started.readline():
                server._process.wait()
                server._raise_if_exited()
        _wait_until_ready(servers, ready_timeout)
    except BaseException:
        stop_owned_servers(servers)
        raise
    return servers


def _free_ports(count: int) -> int:
    """Return the first of ``count`` consecutive free ports."""
    # Random, so that scripts starting together do not pick the same ports. SystemRandom leaves the
    # user's seeded random numbers alone. The range ends below the ports Linux gives to clients.
    for _ in range(100):
        first = random.SystemRandom().randrange(DEFAULT_PORT + 1000, 32_000)
        if all(map(_is_free, range(first, first + count))):
            return first
    raise ServerError(f"found no {count} consecutive free ports")


def _is_free(port: int) -> bool:
    try:
        socket.create_server(("127.0.0.1", port)).close()
    except OSError:
        return False
    return True


def _run_owned(server: Server, mount: list[str]) -> OwnedServer:
    log = tempfile.TemporaryFile()  # noqa: SIM115 (not a pipe: nobody reads it, so it would fill up)
    process = subprocess.Popen(
        ["docker", "run", "--rm", "--interactive", *mount, *_create_args(server), "owned"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,  # carries only one line, see start.sh
        stderr=log,
        bufsize=0,
        start_new_session=True,  # as in _docker
    )
    assert process.stdin
    assert process.stdout
    # Python keeps a dropped Popen until its process ends, so it must not hold the lifeline: servers
    # that are no longer referenced would never stop.
    lifeline, process.stdin = process.stdin, None
    _lifelines.add(lifeline)
    return OwnedServer(server.name, server.port, process, lifeline, process.stdout, log)


def stop_owned_servers(servers: list[OwnedServer]) -> None:
    """Stop ``servers`` and wait until their containers are removed.

    If Docker is stuck, this warns and returns: the servers stop once it responds again.
    """
    for server in servers:
        server._lifeline.close()
    deadline = time.monotonic() + _STOP_TIMEOUT
    for server in servers:
        try:
            server._process.wait(max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            # Not an exception, which would hide the error that made the caller stop the servers.
            warnings.warn(f"Docker has not stopped {server.name} yet", RuntimeWarning, stacklevel=2)
        server._started.close()
        server._log.close()


def _prepare(count: int) -> None:
    """Check ``count`` and download the image if it is missing.

    Doing this first keeps the threads of ``start_servers`` from being stuck in a long download.
    """
    if count < 1:
        raise ValueError("count must be at least 1")
    try:
        _docker("image", "inspect", IMAGE)
    except ServerError:
        _docker("pull", IMAGE)


def _mods_mount(mods: str | os.PathLike[str] | None) -> list[str]:
    if mods is None:
        return []
    if not os.fspath(mods):  # would mean the current directory
        raise ValueError("the path of the mods folder is empty")
    folder = Path(mods).expanduser().resolve()
    try:
        if not folder.is_dir():
            raise ValueError(f"mods folder not found: {folder}")
        if (folder / "info.json").exists():  # Factorio would silently ignore it
            raise ValueError(f"{folder} is itself a mod; pass the folder that contains it")
    except OSError as error:
        raise ValueError(f"cannot read the mods folder {folder}: {error.strerror}") from error
    # The quotes are CSV syntax, for paths with a comma. --volume would split paths at a colon.
    source = str(folder).replace('"', '""')
    return ["--mount", f'type=bind,"source={source}",target=/rl-gym-mods,readonly']


def _create_args(server: Server) -> list[str]:
    return [
        "--name",
        server.name,
        "--label",
        LABEL,
        "--publish",
        f"127.0.0.1:{server.port}:{CONTAINER_RCON_PORT}",
        "--volume",
        f"{_SERVER_DIR}:/rl-gym:ro",
        "--env",
        f"RCON_PASSWORD={RCON_PASSWORD}",
        "--user",
        "factorio",
        "--entrypoint",
        "sh",
        IMAGE,
        "/rl-gym/start.sh",
    ]


def _wait_until_ready(servers: Sequence[Server], timeout: float) -> None:
    deadline = time.monotonic() + timeout
    for server in servers:
        while True:
            if time.monotonic() >= deadline:
                raise ServerError(f"{server.name} was not ready in time")
            try:
                server.connect(timeout=5).close()
                break
            except RCONBaseError:
                time.sleep(0.05)
            server._raise_if_exited()


def list_servers() -> list[Server]:
    """Return the running servers, ordered by port."""
    ids = _docker("ps", "--quiet", "--filter", f"label={LABEL}").split()
    if not ids:
        return []
    servers = [
        Server(
            info["Name"].removeprefix("/"),
            int(info["NetworkSettings"]["Ports"][CONTAINER_RCON_PORT][0]["HostPort"]),
        )
        for info in json.loads(_docker("inspect", *ids))
    ]
    return sorted(servers, key=lambda server: server.port)


def stop_servers(servers: list[Server] | None = None) -> None:
    """Remove ``servers``, or every server of this package, including crashed ones."""
    if servers is None:
        names = _docker("ps", "--all", "--quiet", "--filter", f"label={LABEL}").split()
    else:
        names = [server.name for server in servers]
    if names:
        _docker("rm", "--force", "--volumes", *names)
