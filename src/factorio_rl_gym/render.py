"""Draws the arena for people."""

from collections.abc import Collection, Sequence

import numpy as np

_BORDER = np.uint8(40)


def draw(
    tiles: np.ndarray, colors: Sequence[Sequence[int]], entities: Collection[Sequence[int]]
) -> np.ndarray:
    """Return an RGB image of what ``server/mod/render.lua`` describes.

    Arenas of up to 512 tiles fit in 1024 pixels. The number of pixels per tile is always even,
    because common video formats need even sizes.
    """
    size = len(tiles)
    scale = 2 * min(16, max(1, 512 // size))
    palette = np.array(colors, np.uint8)
    image = palette[tiles].repeat(scale, axis=0).repeat(scale, axis=1)
    arrows = _arrows(scale)
    # Small entities last: robots and biters can be above or inside the outline of others.
    for color, left, top, width, height, facing in sorted(entities, key=lambda e: -e[3] * e[4]):
        rows = slice(max(0, top) * scale, max(0, top + height) * scale)
        columns = slice(max(0, left) * scale, max(0, left + width) * scale)
        box = image[rows, columns]
        if not box.size:  # the game also finds entities that only touch the arena
            continue
        box[:] = palette[color]
        if scale > 2:
            box[[0, -1]] = _BORDER
            box[:, [0, -1]] = _BORDER
        if facing in arrows:
            y = top * scale + (height - 1) * scale // 2
            x = left * scale + (width - 1) * scale // 2
            if 0 <= y <= len(image) - scale and 0 <= x <= len(image) - scale:
                image[y : y + scale, x : x + scale][arrows[facing]] = _BORDER
    return image


def _arrows(scale: int) -> dict[int, np.ndarray]:
    """Masks of a triangle in one tile, by the game's number for the direction it points in."""
    if scale < 8:
        return {}
    y, x = np.mgrid[:scale, :scale] + 0.5
    quarter = scale / 4
    north = (y > quarter) & (y < 3 * quarter) & (abs(x - scale / 2) <= (y - quarter) / 2)
    return {4 * turns: np.rot90(north, -turns) for turns in range(4)}
