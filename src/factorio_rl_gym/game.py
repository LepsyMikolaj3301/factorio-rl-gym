"""Typed client for the factorio-rl-gym mod running on a server."""

import base64
import json
import math
import time
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from enum import IntEnum
from typing import Any, ClassVar, Literal, Protocol

import numpy as np
from factorio_rcon import RCONBaseError

from factorio_rl_gym.render import draw

_POLL_INTERVAL = 0.0005


class Direction(IntEnum):
    """The diagonals are for :class:`Walk` and some rails. Other entities cannot face them."""

    NORTH = 0
    NORTHEAST = 2
    EAST = 4
    SOUTHEAST = 6
    SOUTH = 8
    SOUTHWEST = 10
    WEST = 12
    NORTHWEST = 14


@dataclass(frozen=True)
class Action:
    """Something the agent does in one step.

    To make your own, subclass it as a frozen dataclass and set ``lua`` to a string that returns
    ``function(arena, action)``. ``action`` has the fields of the dataclass. The function returns
    nothing on success, or a string that says why the action was rejected.
    """

    #: ``None`` only for the built-in actions, whose Lua is in ``server/mod/actions``.
    lua: ClassVar[str | None] = None

    def __init_subclass__(cls) -> None:
        if cls.lua is None and cls.__module__ != __name__:
            raise TypeError(f"{cls.__name__} needs a class attribute `lua` with its Lua code")


@dataclass(frozen=True)
class Place(Action):
    """Place an entity from the inventory with its top-left tile at (x, y).

    ``replace`` allows it to take the place of a similar entity, such as a slower belt, which goes
    to the inventory. The new entity keeps the settings, and the contents as far as they fit.
    ``type`` is for underground belts: the entrance (``"input"``, the default) or the exit
    (``"output"``). At both, ``direction`` is where the items move.
    """

    name: str
    x: int
    y: int
    direction: Direction = Direction.NORTH
    replace: bool = False
    type: Literal["input", "output"] | None = None


@dataclass(frozen=True)
class Remove(Action):
    """Pick up the entity at (x, y) and everything inside it."""

    x: int
    y: int


@dataclass(frozen=True)
class Insert(Action):
    """Move up to ``count`` items from the inventory into the entity at (x, y)."""

    item: str
    count: int
    x: int
    y: int


@dataclass(frozen=True)
class Take(Action):
    """Take up to ``count`` items, by default all, from the entity at (x, y).

    Without ``item``, this takes from its output, such as the contents of a chest, or from a belt.
    With ``item``, it takes that item from anywhere in the entity, also fuel and modules.
    """

    x: int
    y: int
    item: str | None = None
    count: int | None = None


@dataclass(frozen=True)
class Rotate(Action):
    """Turn the entity at (x, y) to face ``direction``."""

    x: int
    y: int
    direction: Direction


@dataclass(frozen=True)
class Repair(Action):
    """Repair the entity at (x, y) as far as the repair packs in the inventory last."""

    x: int
    y: int


@dataclass(frozen=True)
class SetRecipe(Action):
    """Choose what the assembling machine at (x, y) makes, or ``None`` for nothing.

    The ingredients and products of the previous recipe go to the inventory.
    """

    x: int
    y: int
    recipe: str | None


@dataclass(frozen=True)
class SetFilters(Action):
    """Let the inserter at (x, y) move only ``items``, or with ``blacklist`` everything else.

    Without ``items`` it moves everything.
    """

    x: int
    y: int
    items: Sequence[str] = ()
    blacklist: bool = False


@dataclass(frozen=True)
class SetSplitter(Action):
    """Set all options of the splitter at (x, y).

    ``input`` and ``output`` are the preferred sides, seen in the direction of the belt. Items
    called ``filter`` go only to the ``output`` side and all others to the other side.
    """

    x: int
    y: int
    input: Literal["left", "none", "right"] = "none"
    output: Literal["left", "none", "right"] = "none"
    filter: str | None = None


@dataclass(frozen=True)
class LimitSlots(Action):
    """Let inserters fill only the first ``slots`` slots of the chest at (x, y), or all."""

    x: int
    y: int
    slots: int | None = None


@dataclass(frozen=True)
class CopySettings(Action):
    """Copy recipe, filters, slot limit and other settings from (x, y) to (to_x, to_y)."""

    x: int
    y: int
    to_x: int
    to_y: int


@dataclass(frozen=True)
class SetWire(Action):
    """Connect, or with ``connected=False`` disconnect, the entities at (x, y) and (to_x, to_y).

    For combinators and power switches, which have two sides, the wire goes from the output (right)
    side of the first entity to the input (left) side of the second.
    """

    x: int
    y: int
    to_x: int
    to_y: int
    wire: Literal["copper", "red", "green"] = "copper"
    connected: bool = True


@dataclass(frozen=True)
class Mine(Action):
    """Mine by hand, instantly: ``count`` units of ore, or a whole tree or rock at (x, y).

    This also picks up an item that lies on the ground.
    """

    x: int
    y: int
    count: int = 1


@dataclass(frozen=True)
class PlaceTile(Action):
    """Cover the tile (x, y), for example with ``"landfill"``, ``"stone-path"`` or ``"concrete"``.

    Paving that was there goes to the inventory.
    """

    name: str
    x: int
    y: int


@dataclass(frozen=True)
class RemoveTile(Action):
    """Pick up the paving or landfill at the tile (x, y)."""

    x: int
    y: int


@dataclass(frozen=True)
class Walk(Action):
    """Walk in ``direction`` during this step. Needs ``Scene.character``, as all actions below."""

    direction: Direction


@dataclass(frozen=True)
class Craft(Action):
    """Start to make ``recipe`` by hand ``count`` times, with the parts it needs.

    This takes game time, during which the agent can do other things. The ingredients leave the
    inventory at once. Orders are made one after another.
    """

    recipe: str
    count: int = 1


@dataclass(frozen=True)
class Equip(Action):
    """Put on a gun, armour or up to ``count`` magazines, by default as many as fit.

    What was there before goes to the inventory, with a gun also its ammunition. ``count=0`` only
    takes the item off, also from the slots that the game fills with what the character crafts.
    """

    item: str
    count: int | None = None


@dataclass(frozen=True)
class Shoot(Action):
    """Shoot during this step at the enemy in range that is nearest to (x, y).

    In a vehicle, this uses its first gun that has ammunition.
    """

    x: float
    y: float


@dataclass(frozen=True)
class EnterVehicle(Action):
    """Get into the car or tank at (x, y)."""

    x: int
    y: int


@dataclass(frozen=True)
class LeaveVehicle(Action):
    """Stop the vehicle and get out next to it."""


@dataclass(frozen=True)
class Drive(Action):
    """Drive during this step. Afterwards the vehicle rolls on until it stops."""

    pedal: Literal["accelerating", "braking", "reversing", "nothing"]
    steer: Literal["left", "straight", "right"] = "straight"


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
    """What the world looks like at the start of an episode.

    ``lua`` is a string that returns ``function(arena, args)``, which runs once the rest is built.
    ``args`` is ``lua_args``, which can hold anything that fits in JSON.
    ``character`` is the tile on which the agent's body starts, or ``None`` for no body.
    """

    size: int
    resources: Sequence[ResourcePatch] = ()
    inventory: Mapping[str, int] = field(default_factory=dict)
    lua: str | None = None
    lua_args: Mapping[str, Any] = field(default_factory=dict)
    character: tuple[int, int] | None = None


@dataclass(frozen=True)
class View:
    """What :class:`State` contains besides the inventory and production.

    ``map`` lists the entities and tiles to draw into ``State.map``. Where several cover the same
    tile, the one listed last is shown. ``entities=False`` leaves out the entity list, which is
    slow in large worlds. ``lua`` is a string that returns ``function(arena)``; what that function
    returns, which must fit in JSON, becomes ``State.custom``.
    """

    map: Sequence[str] = ()
    entities: bool = True
    lua: str | None = None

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
class Character:
    """The agent's body. (x, y) is its exact position, so the middle of tile (3, 3) is (3.5, 3.5).

    ``equipment`` counts the guns, ammunition and armour it uses, which are not in the inventory.
    ``crafting`` counts the recipes still to be made by hand, those of parts included.
    """

    x: float
    y: float
    health: float
    equipment: Mapping[str, int]
    crafting: Mapping[str, int]
    vehicle: str | None = None


@dataclass(frozen=True)
class State:
    """The world after the last step. ``tick`` and ``produced`` count from the reset.

    ``map`` is a read-only ``uint8`` array indexed ``[y, x]``: 0 is a tile with nothing from
    ``View.map``, 1 is its first name, 2 its second. It is ``None`` if the view has no names.
    ``custom`` is what ``View.lua`` returned. ``character`` is ``None`` if the scene has none or it
    is dead.
    """

    tick: int
    inventory: Mapping[str, int]
    entities: Sequence[Entity]
    produced: Mapping[str, int]
    map: np.ndarray | None = None
    custom: Any = None
    character: Character | None = None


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
        payload = None
        if action is not None:
            payload = {"name": type(action).__name__, "lua": action.lua, "fields": asdict(action)}
        rejected = self._call("step", action=payload, ticks=ticks).get("rejected")
        return self._observe(), rejected

    def run_lua(self, lua: str) -> Any:
        """Run ``lua`` once and return its result, for example to explore the game while debugging.

        It can use ``arena``, and the globals that other custom Lua has set since the reset.
        """
        return self._call("run_lua", lua=lua).get("result")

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
            custom=state.get("custom"),
            character=Character(**state["character"]) if "character" in state else None,
        )

    def _call(self, operation: str, **arguments: Any) -> dict[str, Any]:
        request = json.dumps({"operation": operation, **arguments}, default=_from_numpy)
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


def _from_numpy(value: Any) -> Any:
    if isinstance(value, np.generic | np.ndarray):
        return value.tolist()
    raise TypeError(f"cannot send a {type(value).__name__} to the game: {value!r}")


def _decode_map(encoded: str) -> np.ndarray:
    cells = np.frombuffer(zlib.decompress(base64.b64decode(encoded)), np.uint8)
    size = math.isqrt(len(cells))
    return cells.reshape(size, size)
