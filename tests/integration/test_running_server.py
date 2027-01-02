"""Tests of a real server started by the package."""

import pytest

from factorio_rl_gym import servers
from factorio_rl_gym.game import Game, GameError
from factorio_rl_gym.servers import list_servers

pytestmark = pytest.mark.live


def test_live_server_is_listed(live_server):
    assert live_server in list_servers()


def test_rendering_needs_a_reset():
    started = servers.start_owned_servers(1)
    game = Game(started[0].connect())
    with pytest.raises(GameError, match="call reset first"):
        game.render()
    game.close()
    servers.stop_owned_servers(started)


def test_updates_run_on_one_thread(live_server):
    # Factorio silently ignores unknown or misplaced settings, and more threads are much slower.
    assert "update-runner-threads-count = 1\n" in servers._docker("logs", live_server.name)
