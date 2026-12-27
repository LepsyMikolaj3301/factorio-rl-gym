"""The README example works on a real server."""

import re
from pathlib import Path
from typing import Any

import pytest
from gymnasium.utils.env_checker import check_env

pytestmark = pytest.mark.live


def test_the_readme_task_follows_the_gymnasium_api_and_is_repeatable(live_server):
    readme = Path(__file__).parents[2] / "README.md"
    [example] = [
        block
        for block in re.findall(r"```python\n(.*?)```", readme.read_text(), re.DOTALL)
        if "(Task)" in block
    ]
    namespace: dict[str, Any] = {}
    exec(example, namespace)
    env = namespace["make_env"](live_server.port)
    check_env(env.unwrapped, skip_render_check=True)

    def play():
        observation, _ = env.reset(seed=3)
        steps = [env.step(choice) for choice in [2, 1, 2] + [0] * 197]
        return observation.tolist(), [(s[0].tolist(), *s[1:]) for s in steps]

    first = play()
    assert play() == first
    rewards = [step[1] for step in first[1]]
    assert rewards[:3] == [-1, 0, 1]
    assert [step[3] for step in first[1]] == [False] * 199 + [True]
    env.close()
