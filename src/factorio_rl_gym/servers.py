"""Start and stop Factorio servers in Docker, one container per server."""

import json
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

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


def connect(port: int, timeout: float = 30.0) -> RCONClient:
    """Open an RCON connection to the server on ``port``."""
    return RCONClient("127.0.0.1", port, RCON_PASSWORD, timeout=timeout)


def _docker(*args: str) -> str:
    try:
        result = subprocess.run(["docker", *args], capture_output=True, text=True, check=False)
    except FileNotFoundError as error:
        raise ServerError("Docker is not installed or not on PATH") from error
    if result.returncode != 0:
        raise ServerError(f"docker {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def start_servers(
    count: int = 1, first_port: int = DEFAULT_PORT, ready_timeout: float = 120.0
) -> list[Server]:
    """Start ``count`` servers on consecutive ports and wait until they accept commands.

    If any server fails, all servers started by this call are removed again.
    """
    if count < 1:
        raise ValueError("count must be at least 1")
    servers: list[Server] = []
    try:
        for port in range(first_port, first_port + count):
            server = Server(f"{LABEL}-{port}", port)
            try:
                _docker("create", *_create_args(server))
            except ServerError:
                raise  # not created; the name may belong to a server that is already running
            except BaseException:
                servers.append(server)  # interrupted, so it may exist
                raise
            servers.append(server)
            _docker("start", server.name)
        deadline = time.monotonic() + ready_timeout
        for server in servers:
            _wait_until_ready(server, deadline)
    except BaseException:
        stop_servers(servers)
        raise
    return servers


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


def _wait_until_ready(server: Server, deadline: float) -> None:
    while time.monotonic() < deadline:
        if _docker("inspect", "--format", "{{.State.Running}}", server.name) != "true":
            raise ServerError(
                f"{server.name} exited:\n{_docker('logs', '--tail', '20', server.name)}"
            )
        try:
            server.connect(timeout=5).close()
            return
        except RCONBaseError:
            time.sleep(0.25)
    raise ServerError(f"{server.name} was not ready in time")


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
