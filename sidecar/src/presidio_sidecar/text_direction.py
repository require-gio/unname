"""Text that does not run from left to right on the unrotated page.

Margin notes and vertical column headings run up or down, and many landscape pages are
stored sideways. Whatever works line by line – the next word, the space beside it, the
baseline – would mistake the length of such a line for its height. So its ``turn`` goes
along with the text: how far the line is turned clockwise, in steps of 90 degrees. Seen
from there (:func:`turned`), it runs from left to right like any other line.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

Box = tuple[float, float, float, float]

#: From this :func:`slant` on (one degree), a line leaves the box of its first word.
SLANTED: Final = 0.02


def quarter_turn(direction: Sequence[float]) -> int:
    """The ``turn`` closest to the direction of a line (``dir`` in PyMuPDF)."""

    x, y = direction
    if abs(x) >= abs(y):
        return 0 if x >= 0 else 180
    return 90 if y > 0 else 270


def slant(direction: Sequence[float]) -> float:
    """How far a line deviates from the closest ``turn``: 0 is straight, 0.7 diagonal."""

    return min(abs(direction[0]), abs(direction[1]))


def turned(box: Sequence[float], turn: int) -> Box:
    """A box of the page as seen from a line with this ``turn``.

    Swapping the coordinates keeps them exact, unlike a ``fitz.Matrix``, which rounds.
    """

    x0, y0, x1, y1 = box
    if turn == 90:
        return (y0, -x1, y1, -x0)
    if turn == 180:
        return (-x1, -y1, -x0, -y0)
    if turn == 270:
        return (-y1, x0, -y0, x1)
    return (x0, y0, x1, y1)


def turned_back(box: Sequence[float], turn: int) -> Box:
    """The box on the page: the inverse of :func:`turned`."""

    return turned(box, -turn % 360)


__all__ = ["SLANTED", "Box", "quarter_turn", "slant", "turned", "turned_back"]
