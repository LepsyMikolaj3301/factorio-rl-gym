"""Building blocks for reinforcement learning environments in Factorio 2.0."""

from importlib.metadata import version

from factorio_rl_gym.env import FactorioEnv, Task
from factorio_rl_gym.game import Game, View
from factorio_rl_gym.servers import connect
from factorio_rl_gym.vector import find_num_envs, make_vec

__all__ = ["FactorioEnv", "Game", "Task", "View", "connect", "find_num_envs", "make_vec"]
__version__ = version("factorio-rl-gym")
