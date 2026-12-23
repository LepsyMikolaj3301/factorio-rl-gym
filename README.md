# factorio-rl-gym

[Gymnasium](https://gymnasium.farama.org/) environments for reinforcement learning in
Factorio 2.0. Early development: nothing here is stable yet.

## Development

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pre-commit install
```

Every commit runs ruff (lint and format), [ty](https://docs.astral.sh/ty/) and the offline
tests, which must cover at least 90% of the package. Run them all by hand with
`uv run pre-commit run --all-files`.
