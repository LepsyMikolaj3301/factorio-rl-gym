# factorio-rl-gym

Building blocks for [Gymnasium](https://gymnasium.farama.org/) environments in Factorio 2.0. Early development: nothing here is stable yet.

It provides the servers, the game client and the environment. You define the task: the starting
world, what the agent sees and does, and what it is rewarded for.

## Installation

```bash
pip install factorio-rl-gym   # or: uv add factorio-rl-gym
```

You also need [Docker](https://docs.docker.com/engine/install/), but not Factorio itself. The first
run downloads the server image (about 0.5 GB). The package contains the mod and mounts it into the
[`factoriotools/factorio`](https://hub.docker.com/r/factoriotools/factorio) image, so there is no
separate image to install or keep in step.

## Quick start

This script plays four games in parallel with random actions. The agent decides when to put more
coal into a furnace:

```python
import gymnasium
import numpy as np

from factorio_rl_gym import Task, start_envs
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


if __name__ == "__main__":
    envs = start_envs(KeepFurnaceBurning, num_envs=4, ticks_per_step=60, max_episode_steps=200)
    observations, infos = envs.reset(seed=0)
    for _ in range(500):
        actions = envs.action_space.sample()  # your model goes here
        observations, rewards, terminated, truncated, infos = envs.step(actions)
    print(envs.timings)
    envs.close()
```

You write one game, and `num_envs` is how many copies of it run. `start_envs` starts a Factorio
server for each copy on a free port, which takes a few seconds, and returns one object for all of
them, a regular Gymnasium [vector environment](https://gymnasium.farama.org/api/vector/). The loop
goes over time, not over the games: `step` takes one action per game, runs all games at the same time
and returns when the slowest is done. The games stand still between steps, however long the model
takes. When an episode ends, the next `step` ignores that game's action and starts a new episode.

- **Servers stop** on `envs.close()`, and within about a second when the script ends in any other
  way: without `close()`, by an exception, by Ctrl-C, or when it is killed or its terminal closed.
  Other running servers are left alone.
- **`if __name__ == "__main__":`** is required on macOS and Windows, and on Linux from Python 3.14.
  Each environment runs in its own process, which there imports your script again.
- **Errors** in a task or a game are raised by `step` or `reset`, with the worker's traceback on
  stderr. Close the environments afterwards. A game that hangs fails within about a minute.
- Only Linux is tested. macOS and Windows should work through Docker Desktop, but nobody has checked.

## Defining a task

A task is a subclass of `Task`, like the one above. Each step applies one action and then runs
exactly `ticks_per_step` game ticks (60 are one second of game time). The same seed and actions
always give the same episode, except with units such as biters. A task can also end episodes
(`terminated`) and mask actions (`action_mask`). If it needs arguments, pass `start_envs` a function
that creates it, such as `functools.partial(MyTask, size=16)`.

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

### Your own Lua

Where the building blocks end, you can write Lua against the
[Factorio API](https://lua-api.factorio.com/2.0.73/) and pass it as a string. It runs inside the
existing requests, so it adds no round trips. In this task, waves of biters attack a chest, and the
agent chooses where to strike:

```python
from dataclasses import dataclass

import gymnasium
import numpy as np

from factorio_rl_gym import Task, View
from factorio_rl_gym.game import Action, Scene


@dataclass(frozen=True)
class Strike(Action):
    x: float
    y: float
    lua = """
    return function(arena, action)
      local biters = arena.surface().find_entities_filtered({
        force = "enemy", position = { action.x, action.y }, radius = 2,
      })
      if #biters == 0 then
        return "missed"
      end
      for _, biter in pairs(biters) do
        biter.damage(10, arena.force())
      end
    end
    """


WAVES = """
return function(arena, args)
  local surface = arena.surface()
  chest = surface.create_entity({
    name = "steel-chest", position = { 8.5, 14.5 }, force = arena.force(),
  })
  arena.every(args.ticks_per_wave, function()
    local biter = surface.create_entity({
      name = "small-biter", position = { args.column + 0.5, 0.5 }, force = "enemy",
    })
    if chest.valid then
      biter.commandable.set_command({ type = defines.command.attack, target = chest })
    end
  end)
end
"""

HEALTH_AND_BITERS = """
return function(arena)
  local biters = {}
  for _, biter in pairs(arena.surface().find_entities_filtered({ force = "enemy" })) do
    table.insert(biters, { biter.position.x, biter.position.y })
  end
  return { health = chest.valid and chest.health or 0, biters = biters }
end
"""


class DefendTheChest(Task):
    view = View(entities=False, lua=HEALTH_AND_BITERS)
    action_space = gymnasium.spaces.Box(0, 16, (2,), np.float32)  # where to strike
    observation_space = gymnasium.spaces.Box(-np.inf, np.inf, (3,), np.float32)

    def scene(self, rng):
        args = {"ticks_per_wave": 120, "column": int(rng.integers(16))}
        return Scene(size=16, lua=WAVES, lua_args=args)

    def decode(self, choice):
        return Strike(*choice)

    def observe(self, state):
        x, y = state.custom["biters"][0] if state.custom["biters"] else (0, 0)
        return np.array([state.custom["health"], x, y], dtype=np.float32)

    def reward(self, before, after, rejected):
        return -1.0 if self.terminated(after) else 0.1

    def terminated(self, state):
        return state.custom["health"] == 0
```

Each string returns a function:

- **`Action.lua`**: `function(arena, action)`, where `action` has the fields of your dataclass. It
  returns nothing on success, or a string as the reason for a rejection.
- **`Scene.lua`**: `function(arena, args)`, called at the end of every reset, with `Scene.lua_args`.
- **`View.lua`**: `function(arena)`, called after every step. What it returns becomes
  `state.custom`: numbers, text, booleans, and tables of these. An empty table arrives as `{}`, also
  where you expect a list. Number keys other than 1 to n arrive as text: `{ [57] = 1 }` becomes
  `{"57": 1}`. The same happens to number keys in `lua_args`.

They can use all of Factorio's API except `script` and `rcon`, and these functions:

| Function | |
|---|---|
| `arena.surface()`, `arena.force()` | the surface with the play area, and the agent's force |
| `arena.inventory()` | the agent's items |
| `arena.character()` | the agent's [body](#a-character), or `nil` without one or after its death |
| `arena.in_reach(x, y)` | whether the body reaches a tile; without a body, always `true` |
| `arena.contains(x, y, width, height)` | whether a rectangle of tiles is inside the play area |
| `arena.entity_at(x, y)` | the agent's entity on a tile of the play area, or `nil` |
| `arena.tick()` | game ticks since the reset |
| `arena.every(ticks, handler)` | calls `handler(event)` in the last of every `ticks` ticks, a whole number |
| `arena.on(defines.events.…, handler)` | calls `handler(event)` on every such [event](https://lua-api.factorio.com/2.0.73/events.html) |

**What lasts.** Global variables, such as `chest` above, are shared by all your Lua. They, the
handlers and the loaded code are gone at the next reset, which also restores tiles, removes all
entities on the surface and resets every force's research, evolution and statistics. Other changes
stay until you undo them: `lab-dark-1` and `lab-dark-2` tiles you laid, forces you created, `game.map_settings`, settings of the surface such as
`peaceful_mode`, and other surfaces. If you need them, set them in every scene. Do not replace
functions in `arena` or in Lua's own tables such as `table`, and do not add console commands: that
lasts until the server restarts and can break the package.

**Repeatable episodes.** Take randomness from `rng` in `scene` and pass it in `lua_args`; for random
numbers in Lua, pass a seed to `game.create_random_generator(seed)`. `math.random` continues across
episodes. Units such as biters do not move exactly the same in every episode, even with the same
seed and actions.

**Errors** raise `GameError` with the place, such as `Strike.lua:3: attempt to index …`. After an
error in a scene or a handler, every step fails until the next reset. An endless loop hangs the
server, which then has to be restarted.

**Speed.** Python sends an action's Lua with every use, which takes less than 0.1 ms per
1000 characters. Changed code therefore applies at once, and classes with the same name never mix.

To try things out, for example in a notebook, `game.run_lua` runs code once and returns its result:

```python
game.run_lua("return #arena.surface().find_entities_filtered({ force = 'enemy' })")
```

## Watching the agent

With `render_mode="rgb_array"`, `render()` returns pictures of the games as they are now. This saves
one at the end of every tenth episode of the first game (needs `pip install pillow`):

```python
from pathlib import Path

from PIL import Image

if __name__ == "__main__":
    envs = start_envs(KeepFurnaceBurning, num_envs=4, max_episode_steps=20, render_mode="rgb_array")
    envs.reset(seed=0)
    Path("images").mkdir(exist_ok=True)
    episode = 0
    for step in range(300):
        *_, terminated, truncated, _ = envs.step(envs.action_space.sample())
        if terminated[0] or truncated[0]:
            if episode % 10 == 0:
                Image.fromarray(envs.render()[0]).save(f"images/episode-{episode}-step-{step}.png")
            episode += 1
    envs.close()
```

`envs.render()` returns one picture per game. To save them all, put the number of the game in the
file name too.

For videos of whole episodes, use Gymnasium's wrapper (needs Gymnasium 1.2.1 or later and
`pip install moviepy`):

```python
envs = gymnasium.wrappers.vector.RecordVideo(
    envs, "videos", record_first_only=True, episode_trigger=lambda episode: episode % 10 == 0
)
```

A single `FactorioEnv` also takes `render_mode` and works with `gymnasium.wrappers.RecordVideo`.
With Stable-Baselines3, record only one of the environments or give each its own folder.

- The picture is a map drawn from colored rectangles, not a screenshot, which a server cannot take.
  It shows the whole arena, whatever the task's `view` contains. Arrows show where belts, inserters
  and drills move things, and which way other buildings with a direction face. They are left out in
  arenas larger than 128x128.
- Most colors are those of the game's own map: ore, water, belts, and red for enemies. Furnaces are
  orange, chests brown, inserters green, drills turquoise, labs purple and power poles white.
  Other buildings may share a color, and the contents of buildings are not shown.
- Rendering costs nothing until you call `render()`, and it does not change the game. A picture takes
  a few ms in a small world. In a 256x256 arena, 40,000 ore tiles take about 0.15 s and 40,000 belts
  about 1.7 s. Every game draws one, also when only the first is saved.

## Using Factorio mods

Put the mods in a folder, unpacked or as the `.zip` files from the
[mod portal](https://mods.factorio.com), and pass the folder:

```python
envs = start_envs(MyTask, num_envs=4, mods="./my-mods")
```

`find_num_envs`, `start_servers` and `start_owned_servers` take the same `mods`, and the command line
has `factorio-rl-gym start --mods ./my-mods`. Tasks use the names of a mod's items, entities and
tiles like any other. All servers read the same folder and never change it.

- **What is loaded:** every mod in the folder. If it has a `mod-list.json`, like Factorio's own mods
  folder, mods switched off there stay off. Settings in a `mod-settings.dat` are used.
- **Space Age**, Quality and Elevated Rails are off unless that `mod-list.json` switches them on. A mod
  that needs one of them does not start without it. Playing with them on is untested.
- **Errors:** a mod that fails to load, because it is broken, misses a dependency or is for another
  Factorio version, raises a `ServerError` with Factorio's message. If a mod fails later, during play,
  the server ends and you get a `GameError` about the lost connection, without the reason.
- **Not checked for you:** mods must support Factorio 2.0, and dependencies are not downloaded.
  Factorio skips folders and `.zip` files it does not recognize as mods; their names are then unknown.
- **Files:** other users of the machine must be able to read the folder, because the server runs as
  its own user. Only relative symbolic links that stay inside the folder work.
- **Scripts of mods** are told that an agent placed an entity by the event `script_raised_built`.
  Buildings of a mod that does not listen to it may do nothing. What a mod remembers is not cleared by
  `reset`, so its episodes may depend on earlier ones.
- Every server loads the mods itself, so large ones make starting slower and take memory once per
  server. All servers must be ready within two minutes. In Python, `ready_timeout` changes that; it is
  in seconds.

Only small mods made for the tests have been tried, not mods from the portal.

## Training speed

`envs.timings` (`envs.unwrapped.timings` if you added a wrapper) shows where the time of the last
1000 steps went, here with the numbers rounded:

```
Timings(model_ms=1.9, games_ms=4.8, steps_per_second=590.2)
```

- `model_ms` is the median time between a step returning and the next one starting. It includes
  everything your loop does there, not only the forward pass.
- `games_ms` is the median time inside `step`, so the slowest game and about 1 ms of overhead.
- `steps_per_second` counts the steps of all games and includes training updates, which the medians
  leave out as long as most steps have none. This is the number to maximize. It also counts the
  step that only starts a new episode, which matters if episodes last just a few steps.

GPU work can be asynchronous: PyTorch and JAX return before a result is ready, and the wait shows up
where the result is first used. For a forward pass that is before `step`, when the actions are
converted, so it counts as model time. A training update may still run during the next `step`, and
its remaining time then appears after that step.

**`num_envs`**: all games share one forward pass, so more games are nearly free for the model, but
each needs about one CPU core while it runs. Start with the number of physical cores. On a 4-core
laptop, steps of 60 ticks in a small world run at roughly 300 per second with one game, 650 with four
and 700 with eight.

Or measure it with your model before training, because changing the number later changes the batch
size:

```python
from factorio_rl_gym import find_num_envs

num_envs = find_num_envs(KeepFurnaceBurning, policy, ticks_per_step=60, max_episode_steps=200)
```

`policy` is a function from a batch of observations to a batch of actions, usually the forward pass.
This runs 1, 2, 4 and 8 games in turn, which takes about 15 seconds, and returns the number with the
most steps per second. It does not include training updates. If one of them fails, for example for
lack of memory, the search stops with that error; pass smaller `counts`, such as `counts=(1, 2, 4)`.
Like `start_envs`, it belongs under `if __name__ == "__main__":`.

**`ticks_per_step`** decides how often the agent acts, so it is part of the task: changing it changes
what the agent can learn. In a small world a tick takes about 0.03 ms, so below about 40 ticks a step
is mostly overhead, and longer steps simulate more game time per second.

## One environment, or another library

`start_envs` manages servers for you. To do it yourself, start them and connect an environment to each
port:

```python
from factorio_rl_gym import FactorioEnv, Game, connect


def make_env(port=27000):
    env = FactorioEnv(Game(connect(port)), KeepFurnaceBurning(), ticks_per_step=60)
    return gymnasium.wrappers.TimeLimit(env, max_episode_steps=200)
```

```bash
factorio-rl-gym start -n 4   # ports 27000-27003, reachable from this machine only
factorio-rl-gym list
factorio-rl-gym stop         # removes all servers, including those of a running start_envs
```

`start_servers` and `stop_servers` in `factorio_rl_gym.servers` do the same from Python. These
servers keep running until you stop them, also after the script that started them ends. They run
without the Space Age expansion.

### Stable-Baselines3

[Stable-Baselines3](https://stable-baselines3.readthedocs.io/en/master/guide/vec_envs.html) has its
own vector environments and does not accept Gymnasium's, so it needs `make_env` from above (checked
with version 2.9):

```python
from functools import partial

from stable_baselines3 import PPO
from stable_baselines3.common.vec_env import SubprocVecEnv, VecMonitor

from factorio_rl_gym.servers import start_owned_servers, stop_owned_servers

if __name__ == "__main__":
    servers = start_owned_servers(4)
    envs = VecMonitor(SubprocVecEnv([partial(make_env, server.port) for server in servers]))
    PPO("MlpPolicy", envs).learn(100_000)
    envs.close()
    stop_owned_servers(servers)
```

Like those of `start_envs`, these servers use free ports and stop when the script ends in any way.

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

The built-in actions are in `factorio_rl_gym.game`. Unless the scene has [a character](#a-character),
they reach the whole arena, and they take no game time. `x, y` is any tile of an entity.

| Action | What it does | Rejected, for example |
|---|---|---|
| `Place(name, x, y, direction, replace, type)` | builds with the top-left tile at `x, y`; `replace=True` also upgrades or turns what is there; `type="output"` makes the exit of an underground belt | `blocked`, `outside the arena`, `not in inventory` |
| `Remove(x, y)` | picks up an entity with its contents | `nothing there`, `inventory full` |
| `Rotate(x, y, direction)` | turns an entity | `cannot face there` |
| `Repair(x, y)` | uses repair packs | `not damaged`, `not in inventory` |
| `Insert(item, count, x, y)` | puts in ingredients, fuel, ammunition or modules, as many as fit | `not accepted`, `not in inventory` |
| `Take(x, y, item, count)` | takes the output or what is on a belt; with `item`, that item from anywhere inside | `nothing to take`, `inventory full` |
| `Mine(x, y, count)` | mines ore, a tree or a rock, or picks up an item from the ground | `blocked` by a building, `cannot be mined by hand` |
| `PlaceTile(name, x, y)`, `RemoveTile(x, y)` | one tile of landfill, stone path or concrete | `blocked`, such as landfill on land |
| `SetRecipe(x, y, recipe)` | sets or clears (`None`) the recipe of an assembling machine; its items go to the inventory | `recipe not available`, `inventory full` |
| `SetFilters(x, y, items, blacklist)` | sets the filters of an inserter | `too many filters` |
| `SetSplitter(x, y, input, output, filter)` | sets the preferred sides and the filter of a splitter | `a filter needs an output side` |
| `LimitSlots(x, y, slots)` | limits how many slots of a chest inserters fill | `has no slot limit` |
| `CopySettings(x, y, to_x, to_y)` | copies recipe, filters, slot limit and so on | `not compatible` |
| `SetWire(x, y, to_x, to_y, wire, connected)` | connects or disconnects a `"copper"`, `"red"` or `"green"` wire | `out of reach`, `already connected` |

- **A rejected action changes nothing.** `Insert`, `Take`, `Mine` and `Repair` succeed if they can do
  a part. Unknown names raise `GameError`.
- **Items are never created or lost**, also when the inventory is full: whatever would not fit is
  rejected. The check is on the safe side, so with an almost full inventory `replace` and `SetRecipe`
  can be rejected although the items would just have fitted.
- Some rules of the game remain. Stopping a machine in the middle of a craft returns its ingredients
  as new, even if they were partly used magazines or damaged buildings. Fluids, fuel that is already
  burning and finished rocket parts are lost with their machine. A stack on the ground shrinks to one
  item when a belt is placed on it.
- `Mine` is instant, so limit `count` to keep it from being better than machines. What it mines does
  not appear in `state.produced`.

For anything else, write [actions of your own](#your-own-lua).

### A character

With `Scene(character=(x, y))` the agent gets a body, which starts on that tile. It walks into
things, enemies attack it, and it reaches only what is near:

```python
from factorio_rl_gym.game import Craft, Equip, Shoot, Walk

inventory = {"iron-plate": 20, "submachine-gun": 1, "firearm-magazine": 10}
state = game.reset(Scene(size=32, character=(4, 4), inventory=inventory))
game.step(Equip("submachine-gun"), ticks=0)
game.step(Equip("firearm-magazine"), ticks=0)
game.step(Craft("iron-gear-wheel", 2), ticks=0)
state, rejected = game.step(Walk(Direction.EAST), ticks=60)
print(state.character)  # x=13.4…, health=250, equipment={'submachine-gun': 1, …}
print(state.inventory)  # {'iron-plate': 16, 'iron-gear-wheel': 1}: the second is not done yet
game.step(Shoot(20, 4), ticks=60)  # no enemy in range, so this only waits
```

| Action | What it does | Rejected, for example |
|---|---|---|
| `Walk(direction)` | walks in one of 8 directions, 9 tiles per second | `in a vehicle` |
| `Craft(recipe, count)` | makes items by hand, with the parts they need; takes game time, also during later steps | `not in inventory`, `cannot be made by hand` |
| `Equip(item, count)` | puts on a gun, ammunition or armour; what was there goes to the inventory; `count=0` only takes it off | `no gun`, `does not fit the gun` |
| `Shoot(x, y)` | shoots at the enemy in range that is nearest to `x, y`, also from a vehicle | `no ammunition` |
| `EnterVehicle(x, y)`, `LeaveVehicle()` | gets into a car or tank at most 3 tiles away, or stops it and gets out | `too far away`, `not in a vehicle` |
| `Drive(pedal, steer)` | `"accelerating"`, `"braking"`, `"reversing"` or `"nothing"`, and `"left"`, `"straight"` or `"right"`; the vehicle needs fuel | `not in a vehicle` |

- **One step at a time.** Walking, shooting and driving end with the step, but a vehicle rolls on
  until it stops. A step has one action, so the character cannot walk and shoot in the same step.
- **Directions.** `Direction` has eight values. Only walking and some rails use the diagonals;
  `Place` rejects them for other entities that can be turned, with `cannot face there`.
- **Reach.** All other built-in actions are rejected with `too far away` if the nearest tile
  of the entity is more than 10 tiles from the character, measured to the middle of the tile, and
  `Mine` from 2.7. Your own actions can check `arena.in_reach(x, y)`.
- **Inventory.** The character carries 80 slots, not 200, and more with some armour. What it has
  equipped is in `state.character.equipment` and not in `state.inventory`. The game puts crafted
  guns, ammunition and armour into free equipment slots; `Equip(item, count=0)` moves them to the
  inventory, for example to load a turret.
- **Shooting** with a shotgun or another weapon that hits an area can damage your own buildings.
- **Vehicles get past walls**, because entering and leaving moves the character. Do not hand one out
  in tasks where walls matter.
- **Death.** `state.character` is then `None`, the inventory is empty and every action is rejected
  with `dead`. The items stay in the corpse, and nobody comes back to life. End the episode with
  `terminated`: `return state.character is None`.
- **The edge of the arena** stops the character and the vehicle it drives.
- `View(map=["character"])` shows it on the map, except inside a vehicle.
- `state.produced` does not count what is made by hand.
- A character adds about 0.01 ms per tick, so about 0.6 ms to a step of 60 ticks.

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
