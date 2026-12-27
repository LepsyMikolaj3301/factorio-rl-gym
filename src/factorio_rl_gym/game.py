"""Typed client for the factorio-rl-gym mod running on a server."""

import base64
import json
import math
import time
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from enum import IntEnum
from typing import Any, Protocol

import numpy as np
from factorio_rcon import RCONBaseError

from factorio_rl_gym.render import draw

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
class View:
    """What :class:`State` contains besides the inventory and production.

    ``map`` lists the entities and tiles to draw into ``State.map``. Where several cover the same
    tile, the one listed last is shown. ``entities=False`` leaves out the entity list, which is
    slow in large worlds.
    """

    map: Sequence[str] = ()
    entities: bool = True

    def __post_init__(self) -> None:
        if len(self.map) > 255:
            raise ValueError("a map can show at most 255 names")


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
    """The world after the last step. ``tick`` and ``produced`` count from the reset.

    ``map`` is a read-only ``uint8`` array indexed ``[y, x]``: 0 is a tile with nothing from
    ``View.map``, 1 is its first name, 2 its second. It is ``None`` if the view has no names.
    """

    tick: int
    inventory: Mapping[str, int]
    entities: Sequence[Entity]
    produced: Mapping[str, int]
    map: np.ndarray | None = None


class _NoEntities(Sequence[Entity]):
    """Stands in for the entity list a view left out, so that it is not mistaken for no entities."""

    def __len__(self) -> int:
        raise GameError("the view has entities=False, so the entity list was not requested")

    def __getitem__(self, index: Any) -> Any:
        return len(self)  # raises


_NO_ENTITIES = _NoEntities()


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

    def reset(self, scene: Scene, view: View | None = None) -> State:
        """Clear the world and build ``scene``. ``view`` applies until the next reset."""
        self._call("reset", scene=asdict(scene), view=asdict(view or View()))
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

    def render(self) -> np.ndarray:
        """Return a picture of the whole arena as an RGB array. Does not change the game."""
        reply = self._call("render")
        return draw(_decode_map(reply["tiles"]), reply["colors"], reply["entities"])

    def close(self) -> None:
        self._connection.close()

    def _observe(self) -> State:
        deadline = time.monotonic() + self._step_timeout
        while (reply := self._call("observe")).get("pending"):
            if time.monotonic() > deadline:
                raise GameError("the game did not finish the step in time")
            time.sleep(_POLL_INTERVAL)
        state = reply["state"]
        entities = _NO_ENTITIES
        if "entities" in state:
            entities = [Entity(**entity) for entity in state["entities"]]
        return State(
            tick=state["tick"],
            inventory=state["inventory"],
            entities=entities,
            produced=state["produced"],
            map=_decode_map(state["map"]) if "map" in state else None,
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


def _decode_map(encoded: str) -> np.ndarray:
    cells = np.frombuffer(zlib.decompress(base64.b64decode(encoded)), np.uint8)
    size = math.isqrt(len(cells))
    return cells.reshape(size, size)
