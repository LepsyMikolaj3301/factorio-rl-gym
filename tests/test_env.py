from dataclasses import replace
from typing import Any

import gymnasium
import numpy as np
import pytest

from factorio_rl_gym.env import FactorioEnv, Task
from factorio_rl_gym.game import Remove, Scene, State


class FakeGame:
    """Counts ticks and rejects every action."""

    def __init__(self):
        self.actions = []
        self.closed = False

    def reset(self, scene):
        self.scene = scene
        self.state = State(tick=0, inventory={}, entities=[], produced={})
        return self.state

    def step(self, action, ticks):
        self.actions.append(action)
        self.state = replace(self.state, tick=self.state.tick + ticks)
        return self.state, "blocked" if action else None

    def close(self):
        self.closed = True


class TickTask(Task[Any, Any]):
    """Observes the tick; ends after 120 ticks. Action 1 removes something, 0 waits."""

    observation_space = gymnasium.spaces.Discrete(1000)
    action_space = gymnasium.spaces.Discrete(2)

    def scene(self, rng):
        return Scene(size=int(rng.integers(1, 1000)))

    def observe(self, state):
        return state.tick

    def decode(self, choice):
        return Remove(0, 0) if choice else None

    def reward(self, before, after, rejected):
        return -1.0 if rejected else float(after.tick - before.tick)

    def terminated(self, state):
        return state.tick >= 120


@pytest.fixture
def game():
    return FakeGame()


@pytest.fixture
def env(game):
    return FactorioEnv(game, TickTask(), ticks_per_step=60)


def test_step_reports_what_happened(env, game):
    assert env.reset() == (0, {})
    assert env.step(0) == (60, 60.0, False, False, {"tick": 60, "rejected": None})
    assert env.step(1) == (120, -1.0, True, False, {"tick": 120, "rejected": "blocked"})
    assert game.actions == [None, Remove(0, 0)]


def test_seed_decides_the_scene(env, game):
    env.reset(seed=1)
    first = game.scene
    env.reset()
    assert game.scene != first
    env.reset(seed=1)
    assert game.scene == first


def test_step_needs_reset(env):
    with pytest.raises(RuntimeError, match="reset"):
        env.step(0)


def test_tasks_have_no_mask_and_no_end_by_default(env):
    env.reset()
    assert env.action_masks() is None
    assert Task.terminated(env.task, env.state) is False


def test_close(env, game):
    env.close()
    assert game.closed


@pytest.mark.live
def test_registered_environment_follows_the_gymnasium_api(live_server):
    from gymnasium.utils.env_checker import check_env

    import factorio_rl_gym  # noqa: F401

    env = gymnasium.make("factorio-rl-gym/IronPlates-v0", port=live_server.port)
    check_env(env.unwrapped, skip_render_check=True)
    env.reset(seed=0)
    truncated = [env.step(np.zeros(4, dtype=int))[3] for _ in range(200)]
    assert truncated == [False] * 199 + [True]
    env.close()
