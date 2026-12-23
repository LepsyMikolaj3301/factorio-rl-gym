import numpy as np
import pytest

import factorio_rl_gym
from factorio_rl_gym.game import Direction, Entity, Insert, Place, Remove, State, Take
from factorio_rl_gym.tasks.iron_plates import CHANNELS, COAL, DRILL, FURNACE, VERBS, IronPlates

START = {DRILL: 3, FURNACE: 3, COAL: 50}
SOUTH = 2


def make_state(entities=(), inventory=START, plates=0):
    produced = {"iron-plate": plates} if plates else {}
    return State(tick=0, inventory=inventory, entities=entities, produced=produced)


@pytest.fixture
def task():
    task = IronPlates(size=8)
    task.scene(np.random.default_rng(0))
    return task


def test_ore_patch_stays_inside_and_matches_the_observation(task):
    rng = np.random.default_rng(0)
    for _ in range(50):
        [patch] = task.scene(rng).resources
        assert 0 <= patch.x <= 4 and 0 <= patch.y <= 4
        ore = task.observe(make_state())["grid"][CHANNELS.index("ore")]
        assert ore.sum() == 16
        assert ore[patch.y : patch.y + 4, patch.x : patch.x + 4].all()


def test_observation_shows_entities_at_y_x(task):
    drill = Entity(DRILL, 5, 1, 2, 2, Direction.WEST, {COAL: 1}, {}, "working")
    furnace = Entity(FURNACE, 0, 6, 2, 2, Direction.NORTH, {COAL: 50}, {"iron-plate": 50}, None)
    observation = task.observe(make_state([drill, furnace], {COAL: 25}))
    assert task.observation_space.contains(observation)
    grid = dict(zip(CHANNELS, observation["grid"], strict=True))
    assert np.argwhere(grid["drill"]).tolist() == [[1, 5], [1, 6], [2, 5], [2, 6]]
    assert np.argwhere(grid["furnace"]).tolist() == [[6, 0], [6, 1], [7, 0], [7, 1]]
    assert (grid["facing x"][1, 5], grid["facing y"][1, 5]) == (-1, 0)
    assert grid["fuel"][1, 5] == pytest.approx(0.2)
    assert grid["fuel"][6, 0] == 1
    assert grid["plates"][6, 0] == 0.5
    assert (grid["working"][1, 5], grid["working"][6, 0]) == (1, 0)
    assert observation["inventory"].tolist() == [0, 0, 0.5]


@pytest.mark.parametrize(
    ("verb", "action"),
    [
        ("wait", None),
        ("place drill", Place(DRILL, 1, 2, Direction.SOUTH)),
        ("place furnace", Place(FURNACE, 1, 2)),
        ("insert coal", Insert(COAL, 5, 1, 2)),
        ("take", Take(1, 2)),
        ("remove", Remove(1, 2)),
    ],
)
def test_decode(task, verb, action):
    assert task.decode(np.array([VERBS.index(verb), 1, 2, SOUTH])) == action


def test_reward_counts_new_plates_and_penalises_rejections(task):
    assert task.reward(make_state(plates=2), make_state(plates=5), None) == 3
    assert task.reward(make_state(), make_state(), "blocked") == -0.01


def test_mask(task):
    drill = Entity(DRILL, 0, 0, 2, 2, 0, {}, {})
    mask = task.action_mask(make_state())
    assert mask.shape == (task.action_space.nvec.sum(),)
    assert mask[: len(VERBS)].tolist() == [True, True, True, False, False, False]
    mask = task.action_mask(make_state([drill], {COAL: 1}))
    assert mask[: len(VERBS)].tolist() == [True, False, False, True, True, True]
    assert mask[len(VERBS) :].all()


def test_arena_must_fit_the_ore():
    with pytest.raises(ValueError, match="at least 4"):
        IronPlates(size=3)


def test_factory_passes_options(monkeypatch):
    ports = []
    monkeypatch.setattr(factorio_rl_gym, "connect", ports.append)
    env = factorio_rl_gym.make_iron_plates(port=5, ticks_per_step=30, size=9)
    assert (ports, env.ticks_per_step) == ([5], 30)
    assert env.action_space == IronPlates(size=9).action_space


@pytest.mark.live
def test_a_simple_factory_beats_waiting_and_is_repeatable(live_server):
    env = factorio_rl_gym.make_iron_plates(port=live_server.port)

    def play():
        observation, _ = env.reset(seed=3)
        y, x = np.argwhere(observation["grid"][0])[0]
        # A drill on the ore, dropping into a furnace on the side where there is room.
        furnace_y, facing = (y + 2, SOUTH) if y + 3 < observation["grid"].shape[1] else (y - 2, 0)
        choices = [
            (VERBS.index("place drill"), x, y, facing),
            (VERBS.index("place furnace"), x, furnace_y, 0),
            (VERBS.index("insert coal"), x, y, 0),
            (VERBS.index("insert coal"), x, furnace_y, 0),
            *[(0, 0, 0, 0)] * 40,
        ]
        rewards = []
        for choice in choices:
            observation, reward, _, _, info = env.step(np.array(choice))
            assert info["rejected"] is None
            assert env.observation_space.contains(observation)
            rewards.append(reward)
        return rewards

    rewards = play()
    assert sum(rewards) >= 8
    assert play() == rewards
    env.close()
