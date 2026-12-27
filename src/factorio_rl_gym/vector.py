"""Parallel environments that bring their own servers."""

import multiprocessing
import random
import socket
import statistics
import time
import weakref
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

import gymnasium
from gymnasium.vector.async_vector_env import AsyncState

from factorio_rl_gym.env import FactorioEnv, Task
from factorio_rl_gym.game import Game
from factorio_rl_gym.servers import (
    DEFAULT_PORT,
    Server,
    ServerError,
    connect,
    start_servers,
    stop_servers,
)

_TIMED_STEPS = 1000
_TRIAL_SECONDS = 2.0


@dataclass(frozen=True)
class Timings:
    """Where the time of the last 1000 steps went.

    ``model_ms`` is the median time between a step returning and the next one being sent, so it
    includes everything the training loop does. ``games_ms`` is the median time inside a step.
    ``steps_per_second`` counts the steps of all environments and all time except explicit resets.
    """

    model_ms: float
    games_ms: float
    steps_per_second: float


class FactorioVectorEnv(gymnasium.vector.AsyncVectorEnv):
    """Runs one environment per server, each in its own process. Made by :func:`make_vec`.

    It owns its servers: they are removed on :meth:`close` and at the latest when Python exits.
    """

    def __init__(self, env_fns: Sequence[Callable[[], gymnasium.Env]], servers: list[Server]):
        # Also runs at exit and when the object is garbage collected, but never twice.
        self._stop_servers = weakref.finalize(self, stop_servers, servers)
        self._model_times: deque[float] = deque(maxlen=_TIMED_STEPS)
        self._games_times: deque[float] = deque(maxlen=_TIMED_STEPS)
        try:
            super().__init__(env_fns)
        except BaseException as error:
            self._stop_servers()
            if isinstance(error, EOFError | ConnectionError):
                raise ServerError(
                    "an environment process ended early; see its error above"
                ) from error
            raise
        self._returned_at = time.perf_counter()

    def reset(self, **kwargs: Any) -> tuple[Any, dict[str, Any]]:
        result = super().reset(**kwargs)
        self._returned_at = time.perf_counter()
        return result

    def step(self, actions: Any) -> tuple[Any, Any, Any, Any, dict[str, Any]]:
        sent_at = time.perf_counter()
        result = super().step(actions)
        self._model_times.append(sent_at - self._returned_at)
        self._returned_at = time.perf_counter()
        self._games_times.append(self._returned_at - sent_at)
        return result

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
            self._stop_servers()


def make_vec(
    task: Callable[[], Task[Any, Any]],
    num_envs: int,
    ticks_per_step: int = 60,
    max_episode_steps: int | None = None,
) -> FactorioVectorEnv:
    """Start ``num_envs`` servers on free ports and return a vector environment that owns them.

    ``task`` is a :class:`Task` subclass, or any function that creates a task.
    """
    # Starting processes would fail with the same advice, but only after starting more servers.
    if getattr(multiprocessing.current_process(), "_inheriting", False):
        raise RuntimeError(
            "make_vec() ran while a worker process imported your script; "
            'put it under `if __name__ == "__main__":`'
        )
    servers = start_servers(num_envs, _free_ports(num_envs))
    env_fns = [
        partial(_make_env, server.port, task, ticks_per_step, max_episode_steps)
        for server in servers
    ]
    return FactorioVectorEnv(env_fns, servers)


def find_num_envs(
    task: Callable[[], Task[Any, Any]],
    policy: Callable[[Any], Any],
    ticks_per_step: int = 60,
    max_episode_steps: int | None = None,
    counts: Sequence[int] = (1, 2, 4, 8),
) -> int:
    """Try each number of environments for two seconds and return the one with most steps/s.

    ``policy`` maps a batch of observations to a batch of actions: the model's forward pass.
    """
    speeds: dict[int, float] = {}
    for count in counts:
        envs = make_vec(task, count, ticks_per_step, max_episode_steps)
        try:
            observations, _ = envs.reset()
            for _ in range(10):  # first calls are slow, for example while a model is compiled
                observations, *_ = envs.step(policy(observations))
            steps = 0
            start = time.perf_counter()
            while (elapsed := time.perf_counter() - start) < _TRIAL_SECONDS:
                observations, *_ = envs.step(policy(observations))
                steps += count
            speeds[count] = steps / elapsed
        finally:
            envs.close()
    return max(speeds, key=speeds.__getitem__)


def _make_env(
    port: int,
    task: Callable[[], Task[Any, Any]],
    ticks_per_step: int,
    max_episode_steps: int | None,
) -> gymnasium.Env:
    env = FactorioEnv(Game(connect(port)), task(), ticks_per_step)
    if max_episode_steps is None:
        return env
    return gymnasium.wrappers.TimeLimit(env, max_episode_steps)


def _free_ports(count: int) -> int:
    """Return the first of ``count`` consecutive free ports."""
    # Random, so that scripts starting together do not pick the same ports. SystemRandom leaves the
    # user's seeded random numbers alone. The range ends below the ports Linux gives to clients.
    for _ in range(100):
        first = random.SystemRandom().randrange(DEFAULT_PORT + 1000, 32_000)
        if all(map(_is_free, range(first, first + count))):
            return first
    raise ServerError(f"found no {count} consecutive free ports")


def _is_free(port: int) -> bool:
    try:
        socket.create_server(("127.0.0.1", port)).close()
    except OSError:
        return False
    return True
