# factorio-rl-gym

Building blocks for [Gymnasium](https://gymnasium.farama.org/) environments in Factorio 2.0. Early development: nothing here is stable yet.

It provides the servers, the game client and the environment. You define the task: the starting
world, what the agent sees and does, and what it is rewarded for.

## Installation

```bash
pip install factorio-rl-gym   # or: uv add factorio-rl-gym
```

You also need [Docker](https://docs.docker.com/engine/install/). The first `factorio-rl-gym start`
downloads the server image (about 0.5 GB). The package contains the mod and mounts it into the
[`factoriotools/factorio`](https://hub.docker.com/r/factoriotools/factorio) image, so there is no
separate image to install or keep in step.

## Defining a task

This agent decides when to put more coal into a furnace:

```python
import gymnasium
import numpy as np

from factorio_rl_gym import FactorioEnv, Game, Task, connect
from factorio_rl_gym.game import Insert, Place, Scene


class KeepFurnaceBurning(Task):
    action_space = gymnasium.spaces.Discrete(3)  # wait, place the furnace, add coal
    observation_space = gymnasium.spaces.Box(0, np.inf, (2,), np.float32)

    def scene(self, rng):
        coal = int(rng.integers(5, 20))
        return Scene(size=8, inventory={"stone-furnace": 1, "coal": coal})

    def decode(self, choice):
        return [None, Place("stone-furnace", 3, 3), Insert("coal", 1, 3, 3)][choice]

    def observe(self, state):
        fuel = sum(entity.fuel.get("coal", 0) for entity in state.entities)
        return np.array([state.inventory.get("coal", 0), fuel], dtype=np.float32)

    def reward(self, before, after, rejected):
        return -1.0 if rejected else float(self.observe(after)[1] > 0)


def make_env(port=27000):
    env = FactorioEnv(Game(connect(port)), KeepFurnaceBurning(), ticks_per_step=60)
    return gymnasium.wrappers.TimeLimit(env, max_episode_steps=200)
```

`make_env()` returns a regular Gymnasium environment. Each step runs an exact number of game
ticks, and the same seed and actions always give the same episode. A task can also end episodes
(`terminated`) and mask actions (`action_mask`).

### Seeing the map

A task can ask for the map as a grid by declaring a `view`:

```python
from factorio_rl_gym import View


class SeeTheFurnace(KeepFurnaceBurning):
    view = View(map=["iron-ore", "water", "stone-furnace", "small-biter"], entities=False)
    observation_space = gymnasium.spaces.Box(0, 4, (8, 8), np.uint8)

    def observe(self, state):
        return state.map

    def reward(self, before, after, rejected):
        return float((after.map == 3).any())
```

`state.map` is a read-only NumPy array of shape `(size, size)`, indexed `[y, x]`. A tile is 0 if
nothing listed is on it, 1 for the first name in the list, 2 for the second, and so on. Names are
Factorio's internal names of entities (buildings, enemies, ore, trees) or tiles (water), up to 255.
An unknown name fails at reset.

- A tile holds one value. Where several listed things overlap, the one listed last is shown, so put
  ore and water before what stands on them.
- An entity fills its rectangle of tiles, turned with its direction. Units such as biters fill the
  tile they stand on. Vehicles and diagonal or curved rails are approximate. Parts outside the arena
  are cut off.
- `entities=False` leaves out `state.entities`, and using it then raises an error. The list
  describes every building with its contents, which is slow in large worlds: with 900 chests on a
  64x64 arena a step without game ticks takes about 36 ms with the list and 4 ms with only the map.
- The map takes longer the more entities and tiles it shows. 4096 tiles of ore add about 10 ms.

With `Game`, pass the view to `game.reset(scene, view)`. It applies until the next reset.

### Running in parallel

Several environments run in parallel with one server each:

```python
from functools import partial

if __name__ == "__main__":
    envs = gymnasium.vector.AsyncVectorEnv([partial(make_env, 27000 + i) for i in range(4)])
```

## Servers

Environments talk to headless Factorio servers running in Docker, one server per environment:

```bash
factorio-rl-gym start -n 4   # ports 27000-27003, reachable from this machine only
factorio-rl-gym list
factorio-rl-gym stop         # removes all of them
```

You do not need to own Factorio for this. The servers run without the Space Age expansion.

Each server uses about one CPU core while it runs, so more servers than physical cores add little.
On a 4-core laptop, steps of 60 ticks in a small world run at about 250 per second with one server,
750 with four and 900 with eight.

## Controlling the game

`Game` is the low-level client. The world stands still except during `step`, which runs an exact
number of ticks (60 ticks are one second of game time):

```python
from factorio_rl_gym.game import Direction, Game, Insert, Place, ResourcePatch, Scene
from factorio_rl_gym.servers import list_servers

game = Game(list_servers()[0].connect())
game.reset(
    Scene(
        size=16,
        resources=[ResourcePatch("iron-ore", x=2, y=2, width=6, height=6)],
        inventory={"burner-mining-drill": 1, "stone-furnace": 1, "coal": 10},
    )
)
game.step(Place("burner-mining-drill", 3, 3, Direction.SOUTH), ticks=0)
game.step(Place("stone-furnace", 3, 5), ticks=0)
game.step(Insert("coal", 5, x=3, y=3), ticks=0)
state, rejected = game.step(Insert("coal", 5, x=3, y=5), ticks=600)
print(state.produced)  # {'iron-ore': 2, 'iron-plate': 1}
```

Each action is one file in `server/mod/actions/`. Connecting two entities with belts, pipes or
power poles is planned as further actions.

## Development

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pre-commit install
```

Every commit runs ruff (lint and format), [ty](https://docs.astral.sh/ty/) and the unit tests
in `tests/unit`, which must cover at least 90% of the package. Run them all by hand with
`uv run pre-commit run --all-files`.

The integration tests in `tests/integration` run against a real server and need Docker:
`uv run pytest -m live`.

## License

[MIT](https://github.com/LepsyMikolaj3301/factorio-rl-gym/blob/main/LICENSE). Parts are derived from the Factorio Learning Environment, see
[NOTICE.md](https://github.com/LepsyMikolaj3301/factorio-rl-gym/blob/main/NOTICE.md).
