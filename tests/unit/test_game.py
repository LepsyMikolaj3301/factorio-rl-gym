import base64
import json
import zlib
from dataclasses import dataclass

import numpy as np
import pytest
from factorio_rcon import RCONClosed

from factorio_rl_gym import game as game_module
from factorio_rl_gym.game import Action, Character, Game, GameError, Insert, Scene, View

STATE = {
    "tick": 60,
    "inventory": {"coal": 1},
    "produced": {},
    # Lua cannot tell an empty list from an empty object.
    "entities": {},
}


class FakeConnection:
    """Answers with prepared replies and records the requests."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.closed = False

    def send_command(self, command):
        name, request = command.split(" ", 1)
        assert name == "/rl-gym"
        self.requests.append(json.loads(request))
        reply = self.replies.pop(0)
        return reply if reply is None else json.dumps(reply)

    def close(self):
        self.closed = True


def test_step_sends_the_action_and_waits_for_the_result():
    connection = FakeConnection({}, {"pending": True}, {"state": STATE})
    state, rejected = Game(connection).step(Insert("coal", 2, x=3, y=4), ticks=60)
    assert connection.requests[0] == {
        "operation": "step",
        "action": {
            "name": "Insert",
            "lua": None,
            "fields": {"item": "coal", "count": 2, "x": 3, "y": 4},
        },
        "ticks": 60,
    }
    assert rejected is None
    assert (state.tick, state.inventory, state.entities) == (60, {"coal": 1}, [])


def test_rejection_is_returned():
    connection = FakeConnection({"rejected": "blocked"}, {"state": STATE})
    assert Game(connection).step(None, ticks=0)[1] == "blocked"


def test_reset_sends_the_scene_and_the_default_view():
    connection = FakeConnection({}, {"state": STATE})
    Game(connection).reset(Scene(size=8, inventory={"coal": 1}))
    assert connection.requests[0]["view"] == {"map": [], "entities": True, "lua": None}
    assert connection.requests[0]["scene"] == {
        "size": 8,
        "resources": [],
        "inventory": {"coal": 1},
        "character": None,
        "lua": None,
        "lua_args": {},
    }


def test_custom_lua_is_sent_with_its_fields_and_its_result_is_in_the_state():
    @dataclass(frozen=True)
    class Heal(Action):
        name: str
        type: int
        lua = "heal"

    connection = FakeConnection({}, {"state": STATE | {"custom": [1]}}, {}, {"state": STATE})
    game = Game(connection)
    assert game.reset(Scene(8, lua="s", lua_args={"a": 1}), View(lua="v")).custom == [1]
    assert connection.requests[0]["scene"]["lua_args"] == {"a": 1}
    assert game.step(Heal("wall", 2), ticks=0)[0].custom is None
    assert connection.requests[2]["action"] == {
        "name": "Heal",
        "lua": "heal",
        "fields": {"name": "wall", "type": 2},
    }


def test_the_state_describes_the_character():
    body = {"x": 1.5, "y": 2, "health": 250, "equipment": {}, "crafting": {"pipe": 2}}
    connection = FakeConnection({}, {"state": STATE | {"character": body}}, {}, {"state": STATE})
    game = Game(connection)
    assert game.reset(Scene(8, character=(1, 2))).character == Character(
        1.5, 2, 250, {}, {"pipe": 2}
    )
    assert connection.requests[0]["scene"]["character"] == [1, 2]
    assert game.step(None, 0)[0].character is None


def test_an_action_without_lua_is_refused():
    with pytest.raises(TypeError, match="Place needs a class attribute `lua`"):
        type("Place", (Action,), {})


def test_numpy_values_are_sent_as_plain_ones():
    connection = FakeConnection({}, {"state": STATE})
    args = {"a": np.float32(0.5), "b": np.bool_(True), "c": np.arange(2), "d": np.int64(8)}
    Game(connection).reset(Scene(8, lua_args=args))
    sent = connection.requests[0]["scene"]["lua_args"]
    assert sent == {"a": 0.5, "b": True, "c": [0, 1], "d": 8}
    with pytest.raises(TypeError, match=r"cannot send a set to the game: \{1\}"):
        Game(connection).reset(Scene(8, lua_args={"a": {1}}))


def test_run_lua_returns_the_result():
    assert Game(FakeConnection({"result": 2}, {})).run_lua("return 2") == 2


def test_a_map_can_replace_the_entity_list():
    cells = base64.b64encode(zlib.compress(bytes([0, 1, 0, 255]))).decode()
    reply = {key: value for key, value in STATE.items() if key != "entities"} | {"map": cells}
    connection = FakeConnection({}, {"state": reply})
    state = Game(connection).reset(Scene(size=2), View(map=["coal"], entities=False))
    assert connection.requests[0]["view"] == {"map": ["coal"], "entities": False, "lua": None}
    assert state.map is not None
    assert state.map.tolist() == [[0, 1], [0, 255]]
    for use in (list, bool, lambda entities: entities[0]):
        with pytest.raises(GameError, match="not requested"):
            use(state.entities)


def test_render_draws_the_reply():
    cells = base64.b64encode(zlib.compress(bytes([0, 1, 0, 0]))).decode()
    colors = [[200, 200, 200], [1, 2, 3], [9, 9, 9]]
    # Lua cannot tell an empty list from an empty object.
    connection = FakeConnection({"tiles": cells, "colors": colors, "entities": {}})
    image = Game(connection).render()
    assert connection.requests == [{"operation": "render"}]
    assert image[::32, ::32].tolist() == [[colors[0], colors[1]], [colors[0], colors[0]]]


def test_a_map_has_at_most_255_names():
    View(map=["coal"] * 255)
    with pytest.raises(ValueError, match="255"):
        View(map=["coal"] * 256)


@pytest.mark.parametrize(
    ("reply", "message"), [({"error": "boom"}, "boom"), (None, "is the mod loaded")]
)
def test_failures_raise(reply, message):
    with pytest.raises(GameError, match=message):
        Game(FakeConnection(reply)).step(None, ticks=1)


def test_lost_connection_raises():
    class LostConnection(FakeConnection):
        def send_command(self, command):
            raise RCONClosed("closed")

    with pytest.raises(GameError, match="lost the connection"):
        Game(LostConnection()).step(None, ticks=1)


def test_step_timeout(monkeypatch):
    monkeypatch.setattr(game_module, "_POLL_INTERVAL", 0.01)
    connection = FakeConnection({}, *[{"pending": True}] * 5)
    with pytest.raises(GameError, match="in time"):
        Game(connection, step_timeout=0).step(None, ticks=1)


def test_negative_ticks_are_refused():
    with pytest.raises(ValueError, match="negative"):
        Game(FakeConnection()).step(None, ticks=-1)


def test_close():
    connection = FakeConnection()
    Game(connection).close()
    assert connection.closed
