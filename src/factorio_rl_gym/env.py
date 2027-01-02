"""The Gymnasium environment and the interface tasks implement."""

from abc import ABC, abstractmethod
from typing import Any

import gymnasium
import numpy as np

from factorio_rl_gym.game import Action, Game, Scene, State, View


class Task[Observation, Choice](ABC):
    """Defines what the agent sees, does and is rewarded for.

    A task keeps no episode state other than what :meth:`scene` sets up.
    """

    observation_space: gymnasium.Space[Observation]
    action_space: gymnasium.Space[Choice]
    #: What the states passed to the methods below contain.
    view: View = View()

    @abstractmethod
    def scene(self, rng: np.random.Generator) -> Scene:
        """Return the starting world. Called once per episode; take all randomness from ``rng``."""

    @abstractmethod
    def observe(self, state: State) -> Observation:
        """Turn the game state into an observation."""

    @abstractmethod
    def decode(self, choice: Choice) -> Action | None:
        """Turn the agent's choice into a game action. ``None`` waits."""

    @abstractmethod
    def reward(self, before: State, after: State, rejected: str | None) -> float:
        """Return the reward for one step. ``rejected`` says why the action was impossible."""

    def terminated(self, state: State) -> bool:
        """Whether the episode has reached its natural end."""
        return False

    def action_mask(self, state: State) -> np.ndarray | None:
        """Return which choices make sense, in the flat layout of sb3-contrib's MaskablePPO."""
        return None


class FactorioEnv[Observation, Choice](gymnasium.Env[Observation, Choice]):
    """Runs a :class:`Task` on one Factorio server.

    Every step applies one action and then runs exactly ``ticks_per_step`` ticks. Episodes have
    no time limit of their own; add one with ``gymnasium.wrappers.TimeLimit``.
    """

    metadata: dict[str, Any] = {"render_modes": ["rgb_array"], "render_fps": 10}  # noqa: RUF012

    def __init__(
        self,
        game: Game,
        task: Task[Observation, Choice],
        ticks_per_step: int = 60,
        render_mode: str | None = None,
    ):
        if render_mode not in (None, *self.metadata["render_modes"]):
            raise ValueError(f"unknown render mode {render_mode!r}, use 'rgb_array'")
        self.render_mode = render_mode
        self.game = game
        self.task = task
        self.ticks_per_step = ticks_per_step
        self.observation_space = task.observation_space
        self.action_space = task.action_space
        self._state: State | None = None

    @property
    def state(self) -> State:
        """The game state behind the latest observation."""
        if self._state is None:
            raise RuntimeError("call reset() first")
        return self._state

    def reset(
        self, *, seed: int | None = None, options: dict[str, Any] | None = None
    ) -> tuple[Observation, dict[str, Any]]:
        super().reset(seed=seed)
        self._state = self.game.reset(self.task.scene(self.np_random), self.task.view)
        return self.task.observe(self._state), {}

    def step(self, action: Choice) -> tuple[Observation, float, bool, bool, dict[str, Any]]:
        before = self.state
        after, rejected = self.game.step(self.task.decode(action), self.ticks_per_step)
        self._state = after
        return (
            self.task.observe(after),
            self.task.reward(before, after, rejected),
            self.task.terminated(after),
            False,
            {"tick": after.tick, "rejected": rejected},
        )

    def action_masks(self) -> np.ndarray | None:
        """Return the task's action mask; sb3-contrib's MaskablePPO looks for this name."""
        return self.task.action_mask(self.state)

    def render(self) -> np.ndarray | None:
        """Return a picture of the arena, or ``None`` without ``render_mode="rgb_array"``."""
        if self.render_mode is None:
            gymnasium.logger.warn('render() needs an environment made with render_mode="rgb_array"')
            return None
        _ = self.state  # raises before the first reset
        return self.game.render()

    def close(self) -> None:
        self.game.close()
