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
