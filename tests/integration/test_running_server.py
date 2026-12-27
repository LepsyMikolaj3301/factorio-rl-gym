"""Tests of a real server started by the package."""

import pytest

from factorio_rl_gym import servers
from factorio_rl_gym.servers import list_servers

pytestmark = pytest.mark.live


def test_live_server_is_listed(live_server):
    assert live_server in list_servers()


def test_updates_run_on_one_thread(live_server):
    # Factorio silently ignores unknown or misplaced settings, and more threads are much slower.
    assert "update-runner-threads-count = 1\n" in servers._docker("logs", live_server.name)
