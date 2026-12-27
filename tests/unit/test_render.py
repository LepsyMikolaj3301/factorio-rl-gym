import numpy as np
import pytest

from factorio_rl_gym.render import draw

COLORS = [[200, 200, 200], [250, 0, 0], [0, 0, 250]]
BORDER = [40, 40, 40]


@pytest.mark.parametrize(("size", "pixels"), [(8, 256), (33, 990), (128, 1024), (600, 1200)])
def test_the_image_has_a_watchable_size(size, pixels):
    image = draw(np.zeros((size, size), np.uint8), COLORS, [[1, 0, 0, 1, 1, 0]])
    assert (image.shape, image.dtype) == ((pixels, pixels, 3), np.uint8)


def test_entities_have_a_border_and_small_ones_are_on_top():
    entities = [[1, 2, 1, 1, 1, -1], [2, 1, 1, 3, 2, -1]]
    image = draw(np.zeros((8, 8), np.uint8), COLORS, entities)
    assert image[32, 32:128].tolist() == [BORDER] * 96
    assert image[50, 50].tolist() == COLORS[2]
    assert image[50, 80].tolist() == COLORS[1]
    assert image[80, 80].tolist() == COLORS[2]
    assert image[50, 130].tolist() == COLORS[0]


@pytest.mark.parametrize(("facing", "turns"), [(0, 0), (4, 1), (8, 2), (12, 3)])
def test_an_arrow_points_where_the_entity_faces(facing, turns):
    image = draw(np.zeros((8, 8), np.uint8), COLORS, [[1, 0, 0, 1, 1, facing]])
    arrow = (image[1:31, 1:31] == BORDER).all(axis=2)
    widths = np.rot90(arrow, turns).sum(axis=1)  # turned back to the north, from the tip down
    widths = widths[widths > 0]
    assert widths[0] < widths[-1]
    assert (np.diff(widths) >= 0).all()


def test_an_arrow_is_in_the_middle_of_a_large_entity():
    image = draw(np.zeros((8, 8), np.uint8), COLORS, [[1, 1, 2, 3, 2, 0]])
    inside = (image[65:127, 33:127] == BORDER).all(axis=2)
    rows, columns = np.nonzero(inside)
    assert (rows.min() + rows.max()) / 2 == pytest.approx(30.5, abs=1)
    assert (columns.min() + columns.max()) / 2 == pytest.approx(46.5, abs=1)


def test_entities_of_two_pixels_have_no_border():
    image = draw(np.zeros((512, 512), np.uint8), COLORS, [[1, 0, 0, 1, 1, -1]])
    assert (image[:2, :2] == COLORS[1]).all()


def test_entities_across_the_edge_are_cut_off():
    entities = [[1, -1, -1, 2, 2, 0], [2, 7, 7, 3, 3, 0], [2, -1, 3, 1, 1, 0], [2, 8, 3, 1, 1, 0]]
    image = draw(np.zeros((8, 8), np.uint8), COLORS, entities)
    centers = image[4::32, 4::32]
    assert centers[0, 0].tolist() == COLORS[1]
    assert centers[7, 7].tolist() == COLORS[2]
    assert (centers == 200).all(axis=2).sum() == 62
