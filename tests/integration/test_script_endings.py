"""Scripts leave no servers behind, however they end."""

import os
import signal
import subprocess
import sys

import pytest

from factorio_rl_gym.servers import LABEL, _docker

pytestmark = pytest.mark.live

SCRIPT = """
import gymnasium

from factorio_rl_gym import Task, make_vec
from factorio_rl_gym.game import Scene


class Wait(Task):
    observation_space = gymnasium.spaces.Discrete(1)
    action_space = gymnasium.spaces.Discrete(1)

    def scene(self, rng):
        return Scene(size=8)

    def observe(self, state):
        return 0

    def decode(self, choice):
        return None

    def reward(self, before, after, rejected):
        return 0.0


if __name__ == "__main__":
    envs = make_vec(Wait, num_envs=2)
    envs.reset()
    print("ready", flush=True)
"""


def containers() -> set[str]:
    names = _docker("ps", "--all", "--filter", f"label={LABEL}", "--format", "{{.Names}}")
    return set(names.split())


@pytest.mark.parametrize(
    ("ending", "error"),
    [
        ("pass  # no close()", ""),
        ("raise ValueError('a bug')", "ValueError: a bug"),
        ("while True: envs.step([0, 0])", "KeyboardInterrupt"),
    ],
)
def test_servers_stop_when_the_script_ends(live_server, tmp_path, ending, error):
    script = tmp_path / "script.py"
    script.write_text(f"{SCRIPT}    {ending}\n")
    before = containers()
    process = subprocess.Popen(
        [sys.executable, script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    assert process.stdout
    assert process.stdout.readline() == "ready\n"
    if error == "KeyboardInterrupt":
        assert len(containers() - before) == 2
        os.killpg(process.pid, signal.SIGINT)  # a terminal sends Ctrl-C to the workers too
    errors = process.communicate(timeout=60)[1].strip().splitlines()
    assert (errors or [""])[-1] == error
    assert containers() == before  # which includes live_server
