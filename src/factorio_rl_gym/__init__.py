"""Gymnasium environments for reinforcement learning in Factorio 2.0."""

from importlib.metadata import version
from typing import Any

import gymnasium

from factorio_rl_gym.env import FactorioEnv, Task
from factorio_rl_gym.game import Game
from factorio_rl_gym.servers import DEFAULT_PORT, connect
from factorio_rl_gym.tasks.iron_plates import IronPlates

__all__ = ["FactorioEnv", "Game", "IronPlates", "Task", "make_iron_plates"]
__version__ = version("factorio-rl-gym")


def make_iron_plates(
    port: int = DEFAULT_PORT, ticks_per_step: int = 60, **task_options: Any
) -> FactorioEnv:
    """Create the environment registered as ``factorio-rl-gym/IronPlates-v0``."""
    task = IronPlates(**task_options)
    return FactorioEnv(Game(connect(port)), task, ticks_per_step)


gymnasium.register(
    id="factorio-rl-gym/IronPlates-v0",
    entry_point="factorio_rl_gym:make_iron_plates",
    max_episode_steps=200,
)
