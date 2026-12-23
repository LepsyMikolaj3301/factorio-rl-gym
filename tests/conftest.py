from collections.abc import Iterator

import pytest

from factorio_rl_gym.servers import Server, start_servers, stop_servers

LIVE_PORT = 27900


@pytest.fixture(scope="session")
def live_server() -> Iterator[Server]:
    """One real Factorio server, shared by all live tests."""
    servers = start_servers(1, first_port=LIVE_PORT)
    yield servers[0]
    stop_servers(servers)
