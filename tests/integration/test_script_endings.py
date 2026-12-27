"""Scripts leave no servers behind, however they end."""

import os
import signal
import subprocess
import sys
import time

import pytest

from factorio_rl_gym.servers import LABEL, _docker

pytestmark = pytest.mark.live

SCRIPT = """
import gymnasium

from factorio_rl_gym import Task, start_envs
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
    envs = start_envs(Wait, num_envs=1)
    envs.reset()
    print(envs._servers[0].name, flush=True)
"""


def containers() -> set[str]:
    names = _docker("ps", "--all", "--filter", f"label={LABEL}", "--format", "{{.Names}}")
    return set(names.split())


STEP_FOREVER = "while True: envs.step([0])"


def test_servers_stop_when_their_script_ends(live_server, tmp_path):
    endings = {
        "no_close": ("pass", None, ""),
        "exception": ("raise ValueError('a bug')", None, "ValueError: a bug"),
        "ctrl_c": (STEP_FOREVER, signal.SIGINT, "KeyboardInterrupt"),
        "kill": (STEP_FOREVER, signal.SIGKILL, None),  # only its workers can still write errors
    }
    scripts = {}
    names = set()
    try:
        for name, (ending, _, _) in endings.items():
            script = tmp_path / f"{name}.py"
            script.write_text(f"{SCRIPT}    {ending}\n")
            scripts[name] = subprocess.Popen(
                [sys.executable, script],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
        for name, (_, stop, error) in endings.items():
            script = scripts[name]
            assert script.stdout
            server = script.stdout.readline().strip()
            assert server, script.communicate()[1]
            names.add(server)
            if stop:
                assert server in containers()
            if stop == signal.SIGINT:
                os.killpg(script.pid, stop)  # a terminal sends Ctrl-C to the workers too
            elif stop:
                script.send_signal(stop)
            errors = script.communicate(timeout=30)[1].strip().splitlines()
            if error is not None:
                assert (errors or [""])[-1] == error, name
    finally:
        for script in scripts.values():
            script.kill()
    deadline = time.monotonic() + 10
    while names & containers() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not names & containers()
    assert live_server.name in containers()
