"""A dummy agent learns on a real server, through the same API a user would train with."""

from typing import Any

import gymnasium
import numpy as np
import pytest

from factorio_rl_gym import FactorioEnv, Game, Task
from factorio_rl_gym.game import Insert, Place, Scene, View

pytestmark = pytest.mark.live


class LightFurnace(Task[Any, Any]):
    """Place a furnace, then fuel it. Observes how many of the two are done."""

    view = View(map=["stone-furnace"])
    observation_space = gymnasium.spaces.Discrete(3)
    action_space = gymnasium.spaces.Discrete(3)

    def scene(self, rng):
        return Scene(size=8, inventory={"stone-furnace": 1, "coal": 1})

    def observe(self, state):
        return int(state.map.any()) + sum(bool(entity.fuel) for entity in state.entities)

    def decode(self, choice):
        return [None, Place("stone-furnace", 3, 3), Insert("coal", 1, 3, 3)][choice]

    def reward(self, before, after, rejected):
        return 1.0 if self.terminated(after) else -0.1

    def terminated(self, state):
        return self.observe(state) == 2


def test_q_learning_solves_a_task(live_server):
    task_env = FactorioEnv(Game(live_server.connect()), LightFurnace(), ticks_per_step=10)
    env = gymnasium.wrappers.TimeLimit(task_env, max_episode_steps=20)
    rng = np.random.default_rng(0)
    values = np.zeros((3, 3))

    def play(explore):
        observation, _ = env.reset()
        total, done = 0.0, False
        while not done:
            greedy = int(values[observation].argmax())
            action = int(rng.integers(3)) if rng.random() < explore else greedy
            after, reward, terminated, truncated, _ = env.step(action)
            target = reward + 0.9 * values[after].max() * (not terminated)
            values[observation, action] += 0.5 * (target - values[observation, action])
            observation, total, done = after, total + float(reward), terminated or truncated
        return total

    for _ in range(30):
        play(explore=0.5)
    # The best possible episode: place the furnace, then fuel it.
    assert play(explore=0) == pytest.approx(0.9)
    env.close()
