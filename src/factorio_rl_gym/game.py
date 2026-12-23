"""Typed client for the factorio-rl-gym mod running on a server."""

import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from enum import IntEnum
from typing import Any, Protocol

from factorio_rcon import RCONBaseError

_POLL_INTERVAL = 0.0005


class Direction(IntEnum):
    NORTH = 0
    EAST = 4
    SOUTH = 8
    WEST = 12


@dataclass(frozen=True)
class Place:
    """Place an entity from the inventory with its top-left tile at (x, y)."""

    name: str
    x: int
    y: int
    direction: Direction = Direction.NORTH


@dataclass(frozen=True)
class Remove:
    """Pick up the entity at (x, y) and everything inside it."""

    x: int
    y: int


@dataclass(frozen=True)
class Insert:
    """Move up to ``count`` items from the inventory into the entity at (x, y)."""

    item: str
    count: int
    x: int
    y: int


@dataclass(frozen=True)
class Take:
    """Take everything from the output of the entity at (x, y)."""

    x: int
    y: int


Action = Place | Remove | Insert | Take


@dataclass(frozen=True)
class ResourcePatch:
    """A rectangle of ore with ``amount`` on every tile."""

    name: str
    x: int
    y: int
    width: int
    height: int
    amount: int = 100_000


@dataclass(frozen=True)
class Scene:
    """What the world looks like at the start of an episode."""

    size: int
    resources: Sequence[ResourcePatch] = ()
    inventory: Mapping[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Entity:
    """A placed entity. (x, y) is its top-left tile."""

    name: str
    x: int
    y: int
    width: int
    height: int
    direction: int
    fuel: Mapping[str, int]
    items: Mapping[str, int]
    status: str | None = None


@dataclass(frozen=True)
class State:
    """The world after the last step. ``tick`` and ``produced`` count from the reset."""

    tick: int
    inventory: Mapping[str, int]
    entities: Sequence[Entity]
    produced: Mapping[str, int]


class Connection(Protocol):
    """The part of ``factorio_rcon.RCONClient`` that :class:`Game` uses."""

    def send_command(self, command: str, /) -> str | None: ...

    def close(self) -> None: ...


class GameError(RuntimeError):
    """The mod failed or did not answer. Actions the game rejects do not raise this."""


class Game:
    """Controls one server. The game only advances during :meth:`step`."""

    def __init__(self, connection: Connection, step_timeout: float = 60.0):
        self._connection = connection
        self._step_timeout = step_timeout

    def reset(self, scene: Scene) -> State:
        """Clear the world and build ``scene``."""
        self._call("reset", scene=asdict(scene))
        return self._observe()

    def step(self, action: Action | None, ticks: int) -> tuple[State, str | None]:
        """Apply ``action``, run exactly ``ticks`` ticks and return the new state.

        The second value says why the game rejected the action, or is ``None``.
        """
        if ticks < 0:
            raise ValueError("ticks must not be negative")
        payload = {"type": type(action).__name__.lower(), **asdict(action)} if action else None
        rejected = self._call("step", action=payload, ticks=ticks).get("rejected")
        return self._observe(), rejected

    def close(self) -> None:
        self._connection.close()

    def _observe(self) -> State:
        deadline = time.monotonic() + self._step_timeout
        while (reply := self._call("observe")).get("pending"):
            if time.monotonic() > deadline:
                raise GameError("the game did not finish the step in time")
            time.sleep(_POLL_INTERVAL)
        state = reply["state"]
        return State(
            tick=state["tick"],
            inventory=state["inventory"],
            entities=[Entity(**entity) for entity in state["entities"]],
            produced=state["produced"],
        )

    def _call(self, operation: str, **arguments: Any) -> dict[str, Any]:
        request = json.dumps({"operation": operation, **arguments})
        try:
            response = self._connection.send_command(f"/rl-gym {request}")
        except RCONBaseError as error:
            raise GameError(f"lost the connection to the server: {error}") from error
        if not response:
            raise GameError(f"no answer to {operation!r}; is the mod loaded?")
        reply = json.loads(response)
        if "error" in reply:
            raise GameError(reply["error"])
        return reply
