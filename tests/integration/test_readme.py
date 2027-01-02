"""The README examples work on a real server."""

import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import gymnasium
import numpy as np
import pytest
from gymnasium.utils.env_checker import check_env

from factorio_rl_gym import FactorioEnv, Game, start_envs
from factorio_rl_gym.game import Direction, Scene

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


def test_the_readme_saves_images_between_episodes(tmp_path):
    script = tmp_path / "watch.py"
    task = readme_example("class KeepFurnaceBurning").split("if __name__")[0]
    script.write_text(task + readme_example("Image.fromarray"))
    result = subprocess.run(
        [sys.executable, script],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=tmp_path,
    )
    assert result.returncode == 0, result.stderr
    # An episode is 20 steps, and the step after it only starts the next one.
    names = {"episode-0-step-19.png", "episode-10-step-229.png"}
    assert {path.name for path in (tmp_path / "images").iterdir()} == names


def test_the_readme_records_a_video(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    namespace: dict[str, Any] = {"gymnasium": gymnasium}
    exec(readme_example("class KeepFurnaceBurning").split("if __name__")[0], namespace)
    namespace["envs"] = start_envs(
        namespace["KeepFurnaceBurning"], num_envs=2, max_episode_steps=3, render_mode="rgb_array"
    )
    exec(readme_example("RecordVideo("), namespace)
    envs = namespace["envs"]
    envs.reset(seed=0)
    for _ in range(5):
        envs.step(envs.action_space.sample())
    envs.close()
    [video] = (tmp_path / "videos").glob("*.mp4")
    assert video.stat().st_size > 0


def test_the_readme_task_follows_the_gymnasium_api_and_is_repeatable(live_server):
    namespace: dict[str, Any] = {}
    exec(readme_example("class KeepFurnaceBurning"), namespace)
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
    exec(readme_example("class KeepFurnaceBurning"), namespace)
    exec(readme_example("class SeeTheFurnace"), namespace)
    game = Game(live_server.connect())
    env = FactorioEnv(game, namespace["SeeTheFurnace"](), render_mode="rgb_array")
    check_env(env)
    env.reset(seed=3)
    observation, reward, *_ = env.step(1)
    assert reward == 1
    assert np.argwhere(observation).tolist() == [[3, 3], [3, 4], [4, 3], [4, 4]]
    env.close()


def test_the_readme_defense_is_lost_by_waiting_and_held_by_striking(live_server):
    namespace: dict[str, Any] = {"__name__": "readme"}
    exec(readme_example("class Strike"), namespace)
    env = FactorioEnv(Game(live_server.connect()), namespace["DefendTheChest"]())

    def play(strike):
        observation, _ = env.reset(seed=3)
        steps = 0
        terminated = False
        while steps < 100 and not terminated:
            observation, _, terminated, _, info = env.step(observation[1:] * strike)
            assert info["rejected"] in (None, "missed")
            steps += 1
        return observation[0], steps

    health, steps = play(strike=False)
    assert (health, steps < 100) == (0, True)
    assert play(strike=True) == (350, 100)
    exec(readme_example("game.run_lua"), {"game": env.game})
    env.close()


def test_the_readme_character_walks_and_crafts(live_server):
    game = Game(live_server.connect())
    namespace: dict[str, Any] = {"game": game, "Scene": Scene, "Direction": Direction}
    exec(readme_example("Craft("), namespace)
    state = namespace["state"]
    assert state.inventory == {"iron-plate": 16, "iron-gear-wheel": 1}
    assert state.character.equipment == {"submachine-gun": 1, "firearm-magazine": 10}
    assert int(state.character.x) == 13
    assert namespace["rejected"] is None
    game.close()
