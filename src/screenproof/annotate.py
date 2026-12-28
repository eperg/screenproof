"""Draws the rectangles, red round a fault and green where one used to be. The original pictures are never changed."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

RED, GREEN = (224, 0, 0), (0, 140, 70)
WHITE = (255, 255, 255)


def mark(picture: Path, boxes: list[list[int]], target: Path, colour: tuple[int, int, int] = RED) -> Path:
    with Image.open(picture) as original:
        image = original.convert("RGB")
    line = max(3, round(min(image.size) / 230))
    draw = ImageDraw.Draw(image)
    for box in boxes:
        x1, y1, x2, y2 = _around(box, image.size, line)
        draw.rectangle((x1 - 2, y1 - 2, x2 + 2, y2 + 2), outline=WHITE, width=2)
        draw.rectangle((x1, y1, x2, y2), outline=colour, width=line)
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target)
    return target


def _around(box: list[int], size: tuple[int, int], line: int) -> tuple[int, int, int, int]:
    """The box with a little room, kept inside the picture and never inside out."""
    pad = line + 2
    x1 = min(max(2, round(box[0]) - pad), size[0] - 3)
    y1 = min(max(2, round(box[1]) - pad), size[1] - 3)
    x2 = min(max(x1 + 1, round(box[2]) + pad), size[0] - 3)
    y2 = min(max(y1 + 1, round(box[3]) + pad), size[1] - 3)
    return x1, y1, max(x1, x2), max(y1, y2)
