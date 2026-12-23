"""Produce as many iron plates as possible with burner drills and stone furnaces."""

from typing import Any

import gymnasium
import numpy as np

from factorio_rl_gym.env import Task
from factorio_rl_gym.game import (
    Action,
    Direction,
    Insert,
    Place,
    Remove,
    ResourcePatch,
    Scene,
    State,
    Take,
)

DRILL = "burner-mining-drill"
FURNACE = "stone-furnace"
COAL = "coal"
PLATE = "iron-plate"

VERBS = ("wait", "place drill", "place furnace", "insert coal", "take", "remove")
DIRECTIONS = tuple(Direction)
CHANNELS = ("ore", "drill", "furnace", "facing x", "facing y", "fuel", "plates", "working")

_FACING = {
    Direction.NORTH: (0, -1),
    Direction.EAST: (1, 0),
    Direction.SOUTH: (0, 1),
    Direction.WEST: (-1, 0),
}
_CARRIED = (DRILL, FURNACE, COAL)
_ORE_SIZE = 4
_COAL_PER_INSERT = 5
#: Counts are divided by these and capped at 1.
_FUEL_SCALE = 5
_PLATE_SCALE = 100


class IronPlates(Task[dict[str, Any], np.ndarray]):
    """One ore patch at a random place; the reward is the number of plates smelted.

    An action is ``[verb, x, y, direction]``. ``x`` and ``y`` are ignored by "wait", and the
    direction by everything except "place drill". The observation has a ``grid`` with one layer
    per entry of ``CHANNELS``, indexed ``[channel, y, x]``, and the ``inventory`` as the share
    of the starting drills, furnaces and coal that is left.
    """

    def __init__(
        self,
        size: int = 12,
        drills: int = 3,
        furnaces: int = 3,
        coal: int = 50,
        rejection_penalty: float = 0.01,
    ):
        if size < _ORE_SIZE:
            raise ValueError(f"size must be at least {_ORE_SIZE}")
        self.size = size
        self.rejection_penalty = rejection_penalty
        self._start = {DRILL: drills, FURNACE: furnaces, COAL: coal}
        self._ore = np.zeros((size, size), dtype=np.float32)
        self.action_space = gymnasium.spaces.MultiDiscrete(
            [len(VERBS), size, size, len(DIRECTIONS)]
        )
        self.observation_space = gymnasium.spaces.Dict(
            {
                "grid": gymnasium.spaces.Box(-1, 1, (len(CHANNELS), size, size), np.float32),
                "inventory": gymnasium.spaces.Box(0, 1, (len(_CARRIED),), np.float32),
            }
        )

    def scene(self, rng: np.random.Generator) -> Scene:
        x, y = (int(value) for value in rng.integers(0, self.size - _ORE_SIZE + 1, size=2))
        self._ore[:] = 0
        self._ore[y : y + _ORE_SIZE, x : x + _ORE_SIZE] = 1
        return Scene(
            size=self.size,
            resources=[ResourcePatch("iron-ore", x, y, _ORE_SIZE, _ORE_SIZE)],
            inventory={name: count for name, count in self._start.items() if count},
        )

    def observe(self, state: State) -> dict[str, Any]:
        grid = np.zeros((len(CHANNELS), self.size, self.size), dtype=np.float32)
        grid[0] = self._ore
        for entity in state.entities:
            is_drill = entity.name == DRILL
            facing = _FACING[Direction(entity.direction)] if is_drill else (0, 0)
            grid[
                1:,
                entity.y : entity.y + entity.height,
                entity.x : entity.x + entity.width,
            ] = np.array(
                [
                    is_drill,
                    not is_drill,
                    *facing,
                    min(1, entity.fuel.get(COAL, 0) / _FUEL_SCALE),
                    min(1, entity.items.get(PLATE, 0) / _PLATE_SCALE),
                    entity.status == "working",
                ],
                dtype=np.float32,
            )[:, None, None]
        inventory = [state.inventory.get(name, 0) / max(1, self._start[name]) for name in _CARRIED]
        return {"grid": grid, "inventory": np.array(inventory, dtype=np.float32)}

    def decode(self, choice: np.ndarray) -> Action | None:
        verb, x, y, direction = (int(value) for value in choice)
        match VERBS[verb]:
            case "place drill":
                return Place(DRILL, x, y, DIRECTIONS[direction])
            case "place furnace":
                return Place(FURNACE, x, y)
            case "insert coal":
                return Insert(COAL, _COAL_PER_INSERT, x, y)
            case "take":
                return Take(x, y)
            case "remove":
                return Remove(x, y)
            case _:
                return None

    def reward(self, before: State, after: State, rejected: str | None) -> float:
        plates = after.produced.get(PLATE, 0) - before.produced.get(PLATE, 0)
        return plates - (self.rejection_penalty if rejected else 0.0)

    def action_mask(self, state: State) -> np.ndarray:
        """Mask verbs that cannot work anywhere; positions and directions are always allowed."""
        has_entities = bool(state.entities)
        verbs = [
            True,
            DRILL in state.inventory,
            FURNACE in state.inventory,
            COAL in state.inventory and has_entities,
            has_entities,
            has_entities,
        ]
        return np.array(verbs + [True] * (2 * self.size + len(DIRECTIONS)))
