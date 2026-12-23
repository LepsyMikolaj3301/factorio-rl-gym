"""Building blocks for reinforcement learning environments in Factorio 2.0."""

from importlib.metadata import version

from factorio_rl_gym.env import FactorioEnv, Task
from factorio_rl_gym.game import Game
from factorio_rl_gym.servers import connect

__all__ = ["FactorioEnv", "Game", "Task", "connect"]
__version__ = version("factorio-rl-gym")
