"""Tests of the Lua mod against a real server."""

import pytest

from factorio_rl_gym.game import (
    Direction,
    Game,
    GameError,
    Insert,
    Place,
    Remove,
    ResourcePatch,
    Scene,
    Take,
    View,
)

pytestmark = pytest.mark.live

DRILL = "burner-mining-drill"
FURNACE = "stone-furnace"
SCENE = Scene(
    size=16,
    resources=[ResourcePatch("iron-ore", 2, 2, 6, 6)],
    inventory={DRILL: 2, FURNACE: 1, "transport-belt": 2, "wooden-chest": 1, "coal": 50},
)
SMELTER = [
    Place(DRILL, 3, 3, Direction.SOUTH),
    Place(FURNACE, 3, 5),
    Insert("coal", 5, 3, 3),
    Insert("coal", 5, 3, 5),
]


@pytest.fixture
def game(live_server):
    game = Game(live_server.connect())
    game.reset(SCENE)
    yield game
    game.close()


def test_reset_restores_the_scene(game):
    for action in SMELTER:
        game.step(action, 60)
    state = game.reset(SCENE)
    assert (state.tick, state.entities, state.produced) == (0, [], {})
    assert state.inventory == SCENE.inventory


@pytest.mark.parametrize("ticks", [0, 1, 7, 600])
def test_steps_run_exact_ticks(game, ticks):
    assert game.step(None, ticks)[0].tick == ticks
    assert game.step(None, ticks)[0].tick == 2 * ticks


def test_time_stands_still_between_steps(game, live_server):
    other = Game(live_server.connect())
    for _ in range(20):
        assert other.step(None, 0)[0].tick == 0
    other.close()


def test_smelter_produces_plates(game):
    for action in SMELTER:
        assert game.step(action, 0)[1] is None
    state, _ = game.step(None, 1200)
    assert state.produced["iron-plate"] > 0
    drill, furnace = sorted(state.entities, key=lambda entity: entity.name)
    assert (drill.name, drill.x, drill.y, drill.width, drill.height) == (DRILL, 3, 3, 2, 2)
    assert (drill.direction, drill.status) == (Direction.SOUTH, "working")
    assert drill.fuel["coal"] > 0
    plates = furnace.items["iron-plate"]
    state, rejected = game.step(Take(4, 6), 0)
    assert rejected is None
    assert state.inventory["iron-plate"] == plates


def test_same_actions_give_the_same_result(game):
    def play():
        game.reset(SCENE)
        return [game.step(action, 97)[0] for action in [*SMELTER, *[None] * 20]]

    assert play() == play()


def test_placing_uses_items_and_removing_returns_them(game):
    state, _ = game.step(Place(FURNACE, 10, 10), 0)
    assert FURNACE not in state.inventory
    game.step(Insert("coal", 5, 10, 10), 0)
    state, rejected = game.step(Remove(11, 11), 0)
    assert rejected is None
    assert state.inventory == SCENE.inventory
    assert state.entities == []


def test_belts_carry_what_a_drill_mines(game):
    game.step(Place(DRILL, 3, 3, Direction.SOUTH), 0)
    game.step(Insert("coal", 5, 3, 3), 0)
    for x in (3, 4):
        assert game.step(Place("transport-belt", x, 5, Direction.EAST), 0)[1] is None
    state, _ = game.step(None, 1200)
    belts = [entity for entity in state.entities if entity.name == "transport-belt"]
    assert sum(belt.items.get("iron-ore", 0) for belt in belts) > 0


@pytest.mark.parametrize(
    ("action", "reason"),
    [
        (Place("boiler", 0, 0), "not in inventory"),
        (Place(FURNACE, 15, 0), "outside the arena"),
        (Place(FURNACE, -1, 0), "outside the arena"),
        (Place(DRILL, 12, 12), "blocked"),
        (Remove(0, 0), "nothing there"),
        (Insert("coal", 1, 0, 0), "nothing there"),
        (Take(0, 0), "nothing there"),
    ],
)
def test_impossible_actions_are_rejected_without_side_effects(game, action, reason):
    state, rejected = game.step(action, 0)
    assert rejected == reason
    assert state.inventory == SCENE.inventory
    assert state.entities == []


def test_rejections_that_need_an_entity(game):
    game.step(Place(FURNACE, 3, 3), 0)
    assert game.step(Place(DRILL, 4, 4), 0)[1] == "blocked"
    assert game.step(Insert(DRILL, 1, 3, 3), 0)[1] == "not accepted"
    assert game.step(Insert("iron-ore", 1, 3, 3), 0)[1] == "not in inventory"
    assert game.step(Take(3, 3), 0)[1] == "nothing to take"


def test_entities_the_game_would_move_are_rejected(game):
    game.reset(Scene(size=16, inventory={"rail": 2}))
    state, rejected = game.step(Place("straight-rail", 11, 11), 0)
    assert (rejected, state.entities, state.inventory) == ("not aligned", [], {"rail": 2})
    assert game.step(Place("straight-rail", 12, 12), 0)[1] is None


def test_everything_is_unlocked_without_research_bonuses(game):
    force = "arena.force()"
    query = f"{force}.mining_drill_productivity_bonus, {force}.recipes['rocket-silo'].enabled"
    assert game.run_lua(f"return {{{query}}}") == [0, True]


def test_take_from_a_chest(game):
    game.step(Place("wooden-chest", 0, 0), 0)
    game.step(Insert("coal", 50, 0, 0), 0)
    state, rejected = game.step(Take(0, 0), 0)
    assert rejected is None
    assert state.inventory["coal"] == 50


def test_arena_size_can_change(game):
    game.reset(Scene(size=1000, inventory={FURNACE: 1}))
    assert game.step(Place(FURNACE, 998, 998), 0)[1] is None
    game.reset(Scene(size=8, inventory={FURNACE: 1}))
    assert game.step(Place(FURNACE, 7, 7), 0)[1] == "outside the arena"


def test_mistakes_in_requests_raise(game):
    with pytest.raises(GameError, match="unknown entity"):
        game.step(Place("no-such-thing", 0, 0), 0)
    with pytest.raises(GameError, match="no-such-item"):
        game.reset(Scene(size=8, inventory={"no-such-item": 1}))
    with pytest.raises(GameError, match="unknown entity or tile: no-such-name"):
        game.reset(SCENE, View(map=["iron-ore", "no-such-name"]))


def test_map_shows_entities_ore_water_and_enemies(game):
    names = ["iron-ore", "water", "stone-wall", "boiler", DRILL, "small-biter", "logistic-robot"]
    scene = Scene(
        size=12,
        resources=[ResourcePatch("iron-ore", 0, 0, 3, 3), ResourcePatch("iron-ore", 11, 11, 2, 1)],
        inventory={DRILL: 1, "boiler": 2, "stone-wall": 1, "wooden-chest": 1},
    )
    game.reset(scene, View(map=names, entities=False))
    game.run_lua("""
        local surface = arena.surface()
        for x = 8, 9 do
          surface.set_tiles({{name = "water", position = {x, 0}}})
        end
        for _, position in pairs({{5.9, 9.1}, {-0.1, 5.5}, {12.1, 6.5}}) do
          surface.create_entity({name = "small-biter", position = position, force = "enemy"})
        end
        surface.create_entity({name = "logistic-robot", position = {7.9, 9.9}, force = "player"})
    """)
    for action in [
        Place(DRILL, 2, 2),
        Place("boiler", 4, 0),
        Place("boiler", 5, 3, Direction.EAST),
        Place("stone-wall", 0, 11),
        Place("wooden-chest", 11, 0),  # not in the view
    ]:
        assert game.step(action, 0)[1] is None
    picture = """
        111.444.22..
        111.444.....
        1155........
        ..55.44.....
        .....44.....
        .....44.....
        ............
        ............
        ............
        .....6.7....
        ............
        3..........1
    """
    state, _ = game.step(None, 0)
    expected = picture.replace(".", "0").split()
    assert ["".join(map(str, row)) for row in state.map] == expected
    with pytest.raises(GameError, match="not requested"):
        len(state.entities)


def test_render_shows_the_whole_arena_and_changes_nothing(game):
    scene = Scene(
        size=8,
        resources=[ResourcePatch("coal", 0, 0, 2, 1)],
        inventory={FURNACE: 1, "burner-inserter": 1, "coal": 1},
    )
    game.reset(scene)
    game.run_lua("""
        local surface = arena.surface()
        surface.set_tiles({{name = "water", position = {7, 1}}})
        surface.create_entity({name = "small-biter", position = {1.5, 6.5}, force = "enemy"})
        surface.create_entity({name = "small-biter", position = {-0.1, 6.5}, force = "enemy"})
        for name, position in pairs({["stone-furnace"] = {5, 6}, ["straight-rail"] = {3, 5}}) do
          surface.create_entity({name = name, position = position, force = "player"}).die()
        end
    """)
    game.step(Place(FURNACE, 4, 2), 0)
    before, _ = game.step(Place("burner-inserter", 6, 2, Direction.WEST), 0)
    image = game.render()
    assert game.step(None, 0)[0] == before
    assert image.shape == (256, 256, 3)

    def color(x, y):  # beside the arrow
        return tuple(image[y * 32 + 4, x * 32 + 4].tolist())

    floor, coal, furnace = color(7, 7), (0, 0, 0), (240, 125, 30)
    red, green, blue = color(7, 1)
    assert red < green < blue  # water
    assert color(1, 6)[0] == 255 > 100 > max(color(1, 6)[1:])  # red, an enemy
    assert [color(x, 0) for x in range(3)] == [coal, coal, floor]
    assert [color(x, 3) for x in range(3, 7)] == [floor, furnace, furnace, floor]
    destroyed = [color(x, y) for x in range(2, 6) for y in range(4, 7)]
    assert destroyed == [floor] * 12
    # Facing west, an inserter takes from the west and its arrow points east, where it widens left.
    arrow = (image[64:96, 192:224] == 40).all(axis=2)[1:-1, 1:-1]
    assert arrow[:, :15].sum() > arrow[:, 15:].sum() > 0


def test_render_shows_ore_and_where_belts_and_drills_point(game):
    inventory = {"transport-belt": 1, DRILL: 1}
    ore = [ResourcePatch("iron-ore", 0, 0, 1, 1), ResourcePatch("iron-ore", 4, 4, 2, 2)]
    game.reset(Scene(8, ore, inventory))
    assert game.step(Place("transport-belt", 2, 2, Direction.EAST), 0)[1] is None
    assert game.step(Place(DRILL, 4, 4, Direction.EAST), 0)[1] is None
    image = game.render()
    red, green, blue = image[16, 16].tolist()
    assert red < green < blue  # the map shows iron ore in a light blue
    for middle_x, middle_y in [(80, 80), (160, 160)]:
        area = image[middle_y - 14 : middle_y + 14, middle_x - 14 : middle_x + 14]
        arrow = (area == 40).all(axis=2)
        assert arrow[:, :14].sum() > arrow[:, 14:].sum() > 0  # wide on the left: points east


def test_render_shows_a_building_above_the_oil_it_covers(game):
    oil = [ResourcePatch("crude-oil", 3, 3, 1, 1), ResourcePatch("crude-oil", 7, 7, 1, 1)]
    game.reset(Scene(size=8, resources=oil, inventory={"pumpjack": 1}))
    bare = game.render()[4::32, 4::32]
    assert (bare[2:5, 2:5] == bare[7, 7]).all()
    assert (bare[6:, 6:] == bare[7, 7]).all()  # cut off by the edge
    _, rejected = game.step(Place("pumpjack", 2, 2), 0)
    assert rejected is None
    covered = game.render()[4::32, 4::32]
    assert (covered[2:5, 2:5] != bare[7, 7]).any(axis=2).all()


def test_map_keeps_an_entity_that_is_partly_outside(game):
    game.reset(Scene(size=4), View(map=["biter-spawner"]))
    game.run_lua('arena.surface().create_entity({name = "biter-spawner", position = {-0.5, 4.5}})')
    state, _ = game.step(None, 0)
    assert state.map.tolist() == [[0, 0, 0, 0], [0, 0, 0, 0], [1, 1, 0, 0], [1, 1, 0, 0]]
    assert state.entities == []


def test_the_last_name_wins_a_shared_tile(game):
    for names, value in [(["iron-ore", DRILL], 2), ([DRILL, "iron-ore"], 2)]:
        game.reset(SCENE, View(map=names))
        state, _ = game.step(Place(DRILL, 3, 3), 0)
        assert state.map[3, 3] == value


def test_a_view_lasts_until_the_next_reset(game):
    assert game.reset(SCENE, View(map=["iron-ore"])).map.sum() == 36
    assert game.step(None, 1)[0].map.sum() == 36
    assert game.reset(SCENE).map is None


def test_reset_recovers_from_an_interrupted_step(game, live_server):
    game._call("step", action=None, ticks=1_000_000)
    other = Game(live_server.connect())
    assert other.reset(SCENE).tick == 0
    assert other.step(None, 10)[0].tick == 10
    other.close()
