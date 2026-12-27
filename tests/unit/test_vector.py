import multiprocessing
import os
import socket
from typing import Any

import gymnasium
import pytest

from factorio_rl_gym import vector
from factorio_rl_gym.servers import Server, ServerError
from factorio_rl_gym.vector import find_num_envs, make_vec

TASK: Any = None  # only ever passed to the replaced _make_env
real_is_free = vector._is_free


class CountingEnv(gymnasium.Env[Any, Any]):
    """Stands in for a game: action 1 fails."""

    observation_space = gymnasium.spaces.Discrete(10)
    action_space = gymnasium.spaces.Discrete(2)

    def reset(self, *, seed=None, options=None):
        return 0, {}

    def step(self, action):
        if action == 1:
            raise RuntimeError("the game failed")
        return 1, 1.0, False, False, {}


class Clock:
    now = 0.0

    def perf_counter(self):
        return self.now


@pytest.fixture
def stopped(monkeypatch):
    """Replaces Docker. Returns the server lists that were stopped."""
    stopped: list[list[Server]] = []

    def start(count, first_port):
        return [Server(f"fake-{i}", first_port + i) for i in range(count)]

    # Only forked processes see what the tests replace.
    fork = multiprocessing.get_context("fork")
    monkeypatch.setattr(multiprocessing, "get_context", lambda method: fork)
    monkeypatch.setattr(vector, "start_servers", start)
    monkeypatch.setattr(vector, "stop_servers", stopped.append)
    monkeypatch.setattr(vector, "_make_env", lambda *args: CountingEnv())
    return stopped


def test_closing_twice_stops_its_own_servers_once(stopped):
    envs = make_vec(TASK, num_envs=2)
    envs.reset()
    assert envs.step([0, 0])[0].tolist() == [1, 1]
    assert stopped == []
    envs.close()
    envs.close()
    [servers] = stopped
    assert [server.name for server in servers] == ["fake-0", "fake-1"]


def test_dropping_the_environments_stops_the_servers(stopped):
    envs = make_vec(TASK, num_envs=1)
    del envs
    assert len(stopped) == 1


def test_a_task_that_cannot_be_created_stops_the_servers(stopped, monkeypatch):
    def fail(*args):
        raise ValueError("bad task")

    monkeypatch.setattr(vector, "_make_env", fail)
    with pytest.raises(ValueError, match="bad task"):
        make_vec(TASK, num_envs=2)
    assert len(stopped) == 1


def test_a_process_that_dies_while_starting_stops_the_servers(stopped, monkeypatch):
    parent = os.getpid()
    monkeypatch.setattr(
        vector, "_make_env", lambda *args: CountingEnv() if os.getpid() == parent else os._exit(1)
    )
    with pytest.raises(ServerError, match="ended early"):
        make_vec(TASK, num_envs=2)
    assert len(stopped) == 1


@pytest.mark.filterwarnings("ignore:.*ERROR")
def test_a_failing_environment_raises_its_error_and_can_be_closed(stopped):
    envs = make_vec(TASK, num_envs=2)
    envs.reset()
    with pytest.raises(RuntimeError, match="the game failed"):
        envs.step([0, 1])
    envs.close()
    assert len(stopped) == 1


def test_a_script_imported_by_a_worker_starts_no_servers(stopped, monkeypatch):
    monkeypatch.setattr(multiprocessing.current_process(), "_inheriting", True, raising=False)
    with pytest.raises(RuntimeError, match="__main__"):
        make_vec(TASK, num_envs=1)


def test_timings_separate_the_model_from_the_games(stopped, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(vector, "time", clock)

    def step(self, actions):
        clock.now += 0.004

    envs = make_vec(TASK, num_envs=2)
    monkeypatch.setattr(gymnasium.vector.AsyncVectorEnv, "step", step)
    with pytest.raises(RuntimeError, match="step"):
        _ = envs.timings
    clock.now += 100  # before the reset, so nobody's time
    envs.reset()
    for thinking in (0.001, 0.001, 0.986):  # the last one is a training update
        clock.now += thinking
        envs.step([0, 0])
    envs.close()
    assert envs.timings.model_ms == pytest.approx(1)
    assert envs.timings.games_ms == pytest.approx(4)
    assert envs.timings.steps_per_second == pytest.approx(6)


def test_ports_in_use_are_skipped(monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as used:
        port = used.getsockname()[1]
        choices = iter([port - 1, port + 1])
        monkeypatch.setattr(vector.random.SystemRandom, "randrange", lambda *args: next(choices))
        monkeypatch.setattr(vector, "_is_free", lambda p: p != port or real_is_free(p))
        assert vector._free_ports(2) == port + 1


def test_no_free_ports_is_an_error(monkeypatch):
    monkeypatch.setattr(vector, "_is_free", lambda port: False)
    with pytest.raises(ServerError, match="free ports"):
        vector._free_ports(2)


def test_the_fastest_number_of_environments_wins(stopped, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(vector, "time", clock)
    seconds = {1: 0.1, 2: 0.12, 4: 0.3}

    def policy(observations):
        clock.now += seconds[len(observations)]
        return observations * 0

    assert find_num_envs(TASK, policy, counts=(1, 2, 4)) == 2
    assert [len(servers) for servers in stopped] == [1, 2, 4]


def test_a_failing_policy_stops_the_servers(stopped):
    def policy(observations):
        raise ValueError("bad model")

    with pytest.raises(ValueError, match="bad model"):
        find_num_envs(TASK, policy)
    assert len(stopped) == 1
