import gc
import multiprocessing
import os
import re
from pathlib import Path
from typing import Any

import gymnasium
import pytest

from factorio_rl_gym import vector
from factorio_rl_gym.servers import Server, ServerError
from factorio_rl_gym.vector import find_num_envs, start_envs

TASK: Any = None  # only ever passed to the replaced _make_env


class CountingEnv(gymnasium.Env[Any, Any]):
    """Stands in for a game: action 1 fails, 2 kills the process."""

    observation_space = gymnasium.spaces.Discrete(10)
    action_space = gymnasium.spaces.Discrete(3)

    def reset(self, *, seed=None, options=None):
        if options:
            os._exit(1)
        return 0, {}

    def step(self, action):
        if action == 1:
            raise RuntimeError("the game failed")
        if action == 2:
            os._exit(1)
        return 1, 1.0, False, False, {}


class Clock:
    now = 0.0

    def perf_counter(self):
        return self.now


@pytest.fixture
def stopped(monkeypatch):
    """Replaces Docker. Returns the server lists that were stopped."""
    stopped: list[list[Server]] = []

    def start(count, ready_timeout, mods):
        return [Server(f"{mods or 'fake'}-{i}", i) for i in range(count)]

    def stop(servers):
        if servers:
            stopped.append(servers)

    # Only forked processes see what the tests replace.
    fork = multiprocessing.get_context("fork")
    monkeypatch.setattr(multiprocessing, "get_context", lambda method: fork)
    monkeypatch.setattr(vector, "start_owned_servers", start)
    monkeypatch.setattr(vector, "stop_owned_servers", stop)
    monkeypatch.setattr(vector, "_make_env", lambda *args: CountingEnv())
    yield stopped
    gc.collect()  # environments left over from expected errors would show up in the next test


def test_closing_twice_stops_its_own_servers_once(stopped):
    envs = start_envs(TASK, num_envs=2)
    envs.reset()
    assert envs.step([0, 0])[0].tolist() == [1, 1]
    assert stopped == []
    envs.close()
    envs.close()
    [servers] = stopped
    assert [server.name for server in servers] == ["fake-0", "fake-1"]


def test_dropping_the_environments_stops_the_servers(stopped):
    envs = start_envs(TASK, num_envs=1)
    del envs
    assert len(stopped) == 1


def test_a_task_that_cannot_be_created_stops_the_servers(stopped, monkeypatch):
    def fail(*args):
        raise ValueError("bad task")

    monkeypatch.setattr(vector, "_make_env", fail)
    with pytest.raises(ValueError, match="bad task"):
        start_envs(TASK, num_envs=2)
    assert len(stopped) == 1


def test_a_process_that_dies_while_starting_stops_the_servers(stopped, monkeypatch):
    parent = os.getpid()
    monkeypatch.setattr(
        vector, "_make_env", lambda *args: CountingEnv() if os.getpid() == parent else os._exit(1)
    )
    with pytest.raises(ServerError, match="ended unexpectedly"):
        start_envs(TASK, num_envs=2)
    assert stopped  # twice on Python 3.14, which also closes the unfinished object


@pytest.mark.filterwarnings("ignore:.*ERROR")
def test_a_failing_environment_raises_its_error_and_can_be_closed(stopped):
    envs = start_envs(TASK, num_envs=2)
    envs.reset()
    with pytest.raises(RuntimeError, match="the game failed"):
        envs.step([0, 1])
    envs.close()
    assert len(stopped) == 1


def test_a_process_that_dies_is_a_readable_error_and_can_be_closed(stopped):
    envs = start_envs(TASK, num_envs=2)
    envs.reset()
    with pytest.raises(ServerError, match="ended unexpectedly"):
        envs.step([0, 2])
    with pytest.raises(ServerError, match="ended unexpectedly"):
        start_envs(TASK, num_envs=1).reset(options={"die": True})
    envs.close()


def test_a_process_that_died_is_a_readable_error_when_rendering(stopped):
    envs = start_envs(TASK, num_envs=2)
    envs.reset()
    envs.processes[1].kill()
    envs.processes[1].join()
    with pytest.raises(ServerError, match="ended unexpectedly"):
        envs.render()
    envs.close()


def test_timings_separate_the_model_from_the_games(stopped, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(vector, "time", clock)

    def step_wait(self, timeout=None):
        clock.now += 0.004
        return real_step_wait(self, timeout)

    real_step_wait = gymnasium.vector.AsyncVectorEnv.step_wait
    envs = start_envs(TASK, num_envs=2)
    monkeypatch.setattr(gymnasium.vector.AsyncVectorEnv, "step_wait", step_wait)
    with pytest.raises(RuntimeError, match="step"):
        _ = envs.timings
    clock.now += 100  # before the reset, so nobody's time
    envs.reset()
    for thinking in (0.001, 0.001, 0.986):  # the last one is a training update
        clock.now += thinking
        envs.step_async([0, 0])
        envs.step_wait()
    envs.close()
    assert envs.timings.model_ms == pytest.approx(1)
    assert envs.timings.games_ms == pytest.approx(4)
    assert envs.timings.steps_per_second == pytest.approx(6)


def test_the_fastest_number_of_environments_wins(stopped, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(vector, "time", clock)
    seconds = {1: 0.1, 2: 0.12, 4: 0.3}

    def policy(observations):
        clock.now += seconds[len(observations)]
        return observations * 0

    assert find_num_envs(TASK, policy, counts=(1, 2, 4), mods="a") == 2
    assert [[server.name for server in servers] for servers in stopped] == [
        ["a-0", "a-1", "a-2", "a-3"]
    ]


def test_the_readme_finds_a_number_of_games(stopped, monkeypatch):
    monkeypatch.setattr(vector, "_TRIAL_SECONDS", 0.01)
    readme = (Path(__file__).parents[2] / "README.md").read_text()
    [example] = re.findall(r"```python\n(from factorio_rl_gym import find_num.*?)```", readme, re.S)
    namespace = {"KeepFurnaceBurning": TASK, "policy": lambda observations: observations * 0}
    exec(example, namespace)
    assert namespace["num_envs"] in (1, 2, 4, 8)


def test_a_failing_policy_stops_the_servers(stopped):
    def policy(observations):
        raise ValueError("bad model")

    with pytest.raises(ValueError, match="bad model"):
        find_num_envs(TASK, policy)
    assert len(stopped) == 1
