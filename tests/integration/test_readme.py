"""The README examples work on a real server."""

import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from gymnasium.utils.env_checker import check_env

from factorio_rl_gym import FactorioEnv, Game, vector

pytestmark = pytest.mark.live


def readme_example(marker: str) -> str:
    readme = Path(__file__).parents[2] / "README.md"
    blocks = re.findall(r"```python\n(.*?)```", readme.read_text(), re.DOTALL)
    [example] = [block for block in blocks if marker in block]
    return example


def test_the_quick_start_runs_as_a_script(tmp_path):
    script = tmp_path / "train.py"
    # Spawned processes import the script again, as on macOS and Windows.
    spawn = "import multiprocessing\nmultiprocessing.set_start_method('spawn', force=True)\n"
    script.write_text(spawn + readme_example("envs.timings"))
    result = subprocess.run(
        [sys.executable, script], capture_output=True, text=True, timeout=120, check=False
    )
    assert result.returncode == 0, result.stderr
    assert "steps_per_second" in result.stdout


def test_the_readme_finds_a_number_of_games(monkeypatch):
    monkeypatch.setattr(vector, "_TRIAL_SECONDS", 0.2)
    namespace: dict[str, Any] = {"policy": lambda observations: [0] * len(observations)}
    exec(readme_example("(Task)"), namespace)
    exec(readme_example("find_num_envs"), namespace)
    assert namespace["num_envs"] in (1, 2, 4, 8)


def test_the_readme_task_follows_the_gymnasium_api_and_is_repeatable(live_server):
    namespace: dict[str, Any] = {}
    exec(readme_example("(Task)"), namespace)
    exec(readme_example("def make_env"), namespace)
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


def test_the_readme_map_task_shows_the_furnace(live_server):
    namespace: dict[str, Any] = {}
    exec(readme_example("(Task)"), namespace)
    exec(readme_example("View("), namespace)
    env = FactorioEnv(Game(live_server.connect()), namespace["SeeTheFurnace"]())
    check_env(env, skip_render_check=True)
    env.reset(seed=3)
    observation, reward, *_ = env.step(1)
    assert reward == 1
    assert np.argwhere(observation).tolist() == [[3, 3], [3, 4], [4, 3], [4, 4]]
    env.close()
