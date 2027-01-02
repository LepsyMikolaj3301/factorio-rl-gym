"""A dummy agent learns on a real server, through the same API a user would train with."""

from typing import Any

import gymnasium
import numpy as np
import pytest

from factorio_rl_gym import Task, start_envs
from factorio_rl_gym.game import Insert, Place, Scene, View

pytestmark = pytest.mark.live


class LightFurnace(Task[Any, Any]):
    """Place a furnace, then fuel it. Observes how many of the two are done."""

    view = View(map=["stone-furnace"])
    observation_space = gymnasium.spaces.Discrete(3)
    action_space = gymnasium.spaces.Discrete(3)

    def scene(self, rng):
        return Scene(size=8, inventory={"stone-furnace": 1, "coal": 1}, character=(6, 6))

    def observe(self, state):
        return int(state.map.any()) + sum(bool(entity.fuel) for entity in state.entities)

    def decode(self, choice):
        return [None, Place("stone-furnace", 3, 3), Insert("coal", 1, 3, 3)][choice]

    def reward(self, before, after, rejected):
        return 1.0 if self.terminated(after) else -0.1

    def terminated(self, state):
        return self.observe(state) == 2


def test_q_learning_solves_a_task_in_parallel():
    envs = start_envs(LightFurnace, num_envs=2, ticks_per_step=10, max_episode_steps=20)
    rng = np.random.default_rng(0)
    values = np.zeros((3, 3))

    observations, _ = envs.reset()
    done = np.zeros(2, bool)
    for _ in range(200):
        greedy = values[observations].argmax(axis=1)
        actions = np.where(rng.random(2) < 0.5, rng.integers(3, size=2), greedy)
        after, rewards, terminated, truncated, _ = envs.step(actions)
        for i in np.flatnonzero(~done):  # the step after an episode's end only resets it
            target = rewards[i] + 0.9 * values[after[i]].max() * (not terminated[i])
            state = observations[i], actions[i]
            values[state] += 0.5 * (target - values[state])
        observations, done = after, terminated | truncated

    # The best possible episode: place the furnace, then fuel it.
    observations, _ = envs.reset()
    for expected in (-0.1, 1.0):
        observations, rewards, *_ = envs.step(values[observations].argmax(axis=1))
        assert rewards.tolist() == [expected] * 2

    envs.reset()
    limits = [envs.step([0, 0])[3].tolist() for _ in range(20)]
    assert limits == [[False] * 2] * 19 + [[True] * 2]
    envs.close()
