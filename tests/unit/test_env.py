from dataclasses import replace
from typing import Any

import gymnasium
import pytest

from factorio_rl_gym.env import FactorioEnv, Task
from factorio_rl_gym.game import Remove, Scene, State, View


class FakeGame:
    """Counts ticks and rejects every action."""

    def __init__(self):
        self.actions = []
        self.closed = False

    def reset(self, scene, view):
        self.scene = scene
        self.view = view
        self.state = State(tick=0, inventory={}, entities=[], produced={})
        return self.state

    def step(self, action, ticks):
        self.actions.append(action)
        self.state = replace(self.state, tick=self.state.tick + ticks)
        return self.state, "blocked" if action else None

    def render(self):
        return "picture"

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


def test_reset_asks_for_the_view_of_the_task(env, game):
    env.task.view = View(map=["coal"], entities=False)
    env.reset()
    assert game.view == env.task.view


def test_step_needs_reset(env):
    with pytest.raises(RuntimeError, match="reset"):
        env.step(0)


def test_render_returns_a_picture_only_if_asked_for(env, game):
    env.reset()
    with pytest.warns(UserWarning, match="rgb_array"):
        assert env.render() is None
    env = FactorioEnv(game, TickTask(), render_mode="rgb_array")
    with pytest.raises(RuntimeError, match="reset"):
        env.render()
    env.reset()
    assert env.render() == "picture"
    with pytest.raises(ValueError, match="human"):
        FactorioEnv(game, TickTask(), render_mode="human")


def test_tasks_have_no_mask_and_no_end_by_default(env):
    env.reset()
    assert env.action_masks() is None
    assert Task.terminated(env.task, env.state) is False


def test_close(env, game):
    env.close()
    assert game.closed
