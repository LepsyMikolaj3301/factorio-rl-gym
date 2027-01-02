"""Parallel environments that bring their own servers."""

import os
import statistics
import time
from collections import deque
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from typing import Any

import gymnasium
from gymnasium.vector.async_vector_env import AsyncState

from factorio_rl_gym.env import FactorioEnv, Task
from factorio_rl_gym.game import Game
from factorio_rl_gym.servers import (
    OwnedServer,
    ServerError,
    connect,
    start_owned_servers,
    stop_owned_servers,
)

_TIMED_STEPS = 1000
_TRIAL_SECONDS = 2.0


@dataclass(frozen=True)
class Timings:
    """Where the time of the last 1000 steps went.

    ``model_ms`` is the median time between a step returning and the next one being sent, so it
    includes everything the training loop does. ``games_ms`` is the median time inside a step.
    ``steps_per_second`` counts the steps of all environments and all time except explicit resets.
    It also counts the step that only starts a new episode, one per episode.
    """

    model_ms: float
    games_ms: float
    steps_per_second: float


@contextmanager
def _readable_process_errors() -> Generator[None]:
    try:
        yield
    except (EOFError, ConnectionError) as error:
        raise ServerError(
            "an environment process ended unexpectedly; its error, if it reported one, is above"
        ) from error


class FactorioVectorEnv(gymnasium.vector.AsyncVectorEnv):
    """Runs one environment per server, each in its own process. Made by :func:`start_envs`.

    It owns ``servers``: they stop on :meth:`close` and at the latest when this process ends.
    """

    def __init__(self, env_fns: Sequence[Callable[[], gymnasium.Env]], servers: list[OwnedServer]):
        self._servers = servers
        self._model_times: deque[float] = deque(maxlen=_TIMED_STEPS)
        self._games_times: deque[float] = deque(maxlen=_TIMED_STEPS)
        try:
            with _readable_process_errors():
                super().__init__(env_fns)
        except BaseException:
            stop_owned_servers(servers)
            raise
        self._sent_at = self._returned_at = time.perf_counter()

    def reset(self, **kwargs: Any) -> tuple[Any, dict[str, Any]]:
        with _readable_process_errors():
            result = super().reset(**kwargs)
        self._returned_at = time.perf_counter()
        return result

    def step_async(self, actions: Any) -> None:
        self._sent_at = time.perf_counter()
        with _readable_process_errors():
            super().step_async(actions)

    def step_wait(self, timeout: float | None = None) -> tuple[Any, Any, Any, Any, dict[str, Any]]:
        with _readable_process_errors():
            result = super().step_wait(timeout)
        self._model_times.append(self._sent_at - self._returned_at)
        self._returned_at = time.perf_counter()
        self._games_times.append(self._returned_at - self._sent_at)
        return result

    def call(self, name: str, *args: Any, **kwargs: Any) -> tuple[Any, ...]:
        with _readable_process_errors():  # also covers render()
            return super().call(name, *args, **kwargs)

    @property
    def timings(self) -> Timings:
        """How long the model and the games take."""
        if not self._games_times:
            raise RuntimeError("call step() first")
        total = sum(self._model_times) + sum(self._games_times)
        return Timings(
            model_ms=statistics.median(self._model_times) * 1000,
            games_ms=statistics.median(self._games_times) * 1000,
            steps_per_second=self.num_envs * len(self._games_times) / total,
        )

    def close_extras(self, timeout: float | None = None, terminate: bool = True) -> None:
        # Always terminates: the servers go away, so the processes have nothing to finish. Asking
        # them to stop fails after Ctrl-C, which also reaches them and can come during a step.
        self._state = AsyncState.DEFAULT
        try:
            super().close_extras(terminate=True)
        finally:
            stop_owned_servers(self._servers)


def start_envs(
    task: Callable[[], Task[Any, Any]],
    num_envs: int,
    ticks_per_step: int = 60,
    max_episode_steps: int | None = None,
    render_mode: str | None = None,
    mods: str | os.PathLike[str] | None = None,
    ready_timeout: float = 120.0,
) -> FactorioVectorEnv:
    """Start ``num_envs`` servers on free ports and return a vector environment that owns them.

    ``task`` is a :class:`Task` subclass, or any function that creates a task. With
    ``render_mode="rgb_array"``, ``render()`` returns one picture per game.
    ``mods`` is a folder of Factorio mods, unpacked or zipped, for the servers to load.
    They must all be ready within ``ready_timeout`` seconds.
    """
    servers = start_owned_servers(num_envs, ready_timeout, mods)
    env_fns = _env_fns(servers, task, ticks_per_step, max_episode_steps, render_mode)
    return FactorioVectorEnv(env_fns, servers)


def find_num_envs(
    task: Callable[[], Task[Any, Any]],
    policy: Callable[[Any], Any],
    ticks_per_step: int = 60,
    max_episode_steps: int | None = None,
    counts: Sequence[int] = (1, 2, 4, 8),
    mods: str | os.PathLike[str] | None = None,
    ready_timeout: float = 120.0,
) -> int:
    """Try each number of environments for two seconds and return the one with most steps/s.

    ``policy`` maps a batch of observations to a batch of actions: the model's forward pass.
    The other arguments are those of :func:`start_envs`.
    """
    speeds: dict[int, float] = {}
    servers = start_owned_servers(max(counts), ready_timeout, mods)
    try:
        env_fns = _env_fns(servers, task, ticks_per_step, max_episode_steps)
        for count in counts:
            envs = FactorioVectorEnv(env_fns[:count], servers=[])
            try:
                speeds[count] = _measure_speed(envs, policy)
            finally:
                envs.close()
    finally:
        stop_owned_servers(servers)
    return max(speeds, key=speeds.__getitem__)


def _measure_speed(envs: FactorioVectorEnv, policy: Callable[[Any], Any]) -> float:
    observations, _ = envs.reset()
    for _ in range(10):  # first calls are slow, for example while a model is compiled
        observations, *_ = envs.step(policy(observations))
    steps = 0
    start = time.perf_counter()
    while (elapsed := time.perf_counter() - start) < _TRIAL_SECONDS:
        observations, *_ = envs.step(policy(observations))
        steps += envs.num_envs
    return steps / elapsed


def _env_fns(
    servers: list[OwnedServer], task: Callable[[], Task[Any, Any]], *settings: Any
) -> list[Callable[[], gymnasium.Env]]:
    return [partial(_make_env, server.port, task, *settings) for server in servers]


def _make_env(
    port: int,
    task: Callable[[], Task[Any, Any]],
    ticks_per_step: int,
    max_episode_steps: int | None,
    render_mode: str | None = None,
) -> gymnasium.Env:
    env = FactorioEnv(Game(connect(port)), task(), ticks_per_step, render_mode)
    if max_episode_steps is None:
        return env
    return gymnasium.wrappers.TimeLimit(env, max_episode_steps)
