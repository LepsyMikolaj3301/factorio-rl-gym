# factorio-rl-gym

[Gymnasium](https://gymnasium.farama.org/) environments for reinforcement learning in
Factorio 2.0. Early development: nothing here is stable yet.

## Servers

Environments talk to headless Factorio servers running in Docker, one server per environment:

```bash
factorio-rl-gym start -n 4   # ports 27000-27003, reachable from this machine only
factorio-rl-gym list
factorio-rl-gym stop         # removes all of them
```

You do not need to own Factorio for this. The servers run without the Space Age expansion.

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

Every commit runs ruff (lint and format), [ty](https://docs.astral.sh/ty/) and the offline
tests, which must cover at least 90% of the package. Run them all by hand with
`uv run pre-commit run --all-files`.

Tests against a real server need Docker: `uv run pytest -m live`.

## License

[MIT](LICENSE). Parts are derived from the Factorio Learning Environment, see
[NOTICE.md](NOTICE.md).
