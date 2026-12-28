"""Small image checks. They look only at the pixels in and around one line of text."""

from __future__ import annotations

from collections import deque

from PIL import Image

from .screen import Box

MIN_CONTRAST = 40
MAX_AREA = 1_500_000
PLAIN_BACKGROUND = 0.4  # share of the box in one colour
NOT_BACKGROUND = 1.08
LEAST_LETTERS = 0.0005  # share of the box that the letters' own colour covers, at the very least
LEAST_PIXELS = 10
MAX_DOT = 0.5  # the size of a full stop beside a small letter. In a bold font it is almost half


def ink_mask(image: Image.Image, box: Box) -> list[list[bool]] | None:
    """True where text is drawn in the box, or None when there is nothing to tell apart."""
    x1, y1 = max(0, round(box.x1)), max(0, round(box.y1))
    x2, y2 = min(image.width, round(box.x2)), min(image.height, round(box.y2))
    if x2 - x1 < 3 or y2 - y1 < 5 or (x2 - x1) * (y2 - y1) > MAX_AREA:
        return None
    grey = image.crop((x1, y1, x2, y2)).convert("L")
    histogram = grey.histogram()
    low, high = grey.getextrema()
    if high - low < MIN_CONTRAST:
        return None
    level = _otsu(histogram)
    total = sum(histogram)
    dark = sum(histogram[:level + 1])
    ink_is_dark = dark * 2 <= total
    width = x2 - x1
    data = grey.tobytes()
    return [[(v <= level) == ink_is_dark for v in data[r * width:(r + 1) * width]] for r in range(y2 - y1)]


def _otsu(histogram: list[int]) -> int:
    total = sum(histogram)
    weighted = sum(i * n for i, n in enumerate(histogram))
    best, best_level, count, running = -1.0, 0, 0, 0
    for level, n in enumerate(histogram):
        count += n
        running += level * n
        if count == 0 or count == total:
            continue
        spread = (weighted * count / total - running) ** 2 / (count * (total - count))
        if spread > best:
            best, best_level = spread, level
    return best_level


def components(mask: list[list[bool]]) -> list[Box]:
    height, width = len(mask), len(mask[0])
    seen = [[False] * width for _ in range(height)]
    found = []
    for y in range(height):
        for x in range(width):
            if mask[y][x] and not seen[y][x]:
                found.append(_fill(mask, seen, x, y))
    return found


def _fill(mask, seen, x: int, y: int) -> Box:
    height, width = len(mask), len(mask[0])
    x1 = x2 = x
    y1 = y2 = y
    seen[y][x] = True
    todo = deque([(x, y)])
    while todo:
        cx, cy = todo.popleft()
        x1, x2, y1, y2 = min(x1, cx), max(x2, cx), min(y1, cy), max(y2, cy)
        for nx in (cx - 1, cx, cx + 1):
            for ny in (cy - 1, cy, cy + 1):
                if 0 <= nx < width and 0 <= ny < height and mask[ny][nx] and not seen[ny][nx]:
                    seen[ny][nx] = True
                    todo.append((nx, ny))
    return Box(x1, y1, x2 + 1, y2 + 1)


def ends_in_ellipsis(image: Image.Image, box: Box) -> bool:
    """Whether the last thing drawn in the box is a row of three equal dots at the foot of a line."""
    mask = ink_mask(image, box)
    if mask is None:
        return False
    parts = components(mask)
    letters = [p for p in parts if p.height >= 5]
    if not letters:
        return False
    tall = sorted(p.height for p in letters)[len(letters) // 2]
    dots = sorted((p for p in parts if p.height <= tall * MAX_DOT and p.width <= tall * MAX_DOT
                   and p.width <= p.height * 2 + 1 and p.height <= p.width * 2 + 1), key=lambda p: p.x1)
    for first in dots:
        run = _dot_run(first, dots, tall)
        if len(run) == 3 and _is_line_end(run, letters, tall):
            return True
    return False


def _dot_run(first: Box, dots: list[Box], tall: float) -> list[Box]:
    run = [first]
    for dot in dots:
        last = run[-1]
        gap = dot.x1 - last.x2
        if dot.x1 > last.x1 and 0 < gap <= tall * 0.5 and abs(dot.y2 - last.y2) <= 1.5:
            run.append(dot)
    if len(run) == 3:
        gaps = run[1].x1 - run[0].x1, run[2].x1 - run[1].x1
        if abs(gaps[0] - gaps[1]) > max(2, tall * 0.1):
            return []
    return run


def _is_line_end(run: list[Box], letters: list[Box], tall: float) -> bool:
    foot = run[-1].y2
    same_line = [p for p in letters if p.y1 < foot and p.y2 > foot - tall * 0.5 and p not in run]
    nothing_after = all(p.x1 < run[-1].x2 for p in same_line)
    word_before = any(0 <= run[0].x1 - p.x2 <= tall for p in same_line)
    lines_below = any(p.y1 > foot + tall * 0.6 for p in letters)
    sits_at_foot = any(abs(p.y2 - foot) <= tall * 0.2 for p in same_line)
    return nothing_after and word_before and sits_at_foot and not lines_below


def ink_touches_right(image: Image.Image, box: Box) -> bool:
    """Whether text is drawn right up to the right side of the box, allowing for the gap between two letters."""
    mask = ink_mask(image, box)
    if mask is None:
        return False
    depth = max(3, round(_line_height(mask) * 0.2))
    rows = sum(any(r[-depth:]) for r in mask)
    return 1 <= rows <= len(mask) * 0.75


def drawn_part(image: Image.Image, box: Box) -> Box:
    """The box without the empty space to the right of a left-aligned line of text."""
    mask = ink_mask(image, box)
    if mask is None:
        return box
    columns = [any(row[c] for row in mask) for c in range(len(mask[0]))]
    if not any(columns):
        return box
    start = columns.index(True)
    space = max(8, _line_height(mask) * 1.5)
    if start > space:
        return box
    last, gap = start, 0
    for column in range(start, len(columns)):
        gap = 0 if columns[column] else gap + 1
        if gap > space:
            break
        last = column if columns[column] else last
    return Box(box.x1, box.y1, min(box.x2, max(0, box.x1) + last + 1), box.y2)


def _bands(mask: list[list[bool]]) -> list[tuple[int, int]]:
    """Rows of the picture that hold ink, grouped into lines."""
    bands, start = [], None
    for y, row in enumerate([*mask, [False]]):
        if any(row) and start is None:
            start = y
        elif not any(row) and start is not None:
            bands.append((start, y))
            start = None
    return bands


def _line_height(mask: list[list[bool]]) -> int:
    return max((b - a for a, b in _bands(mask)), default=len(mask))


def _is_one_line(mask: list[list[bool]]) -> bool:
    bands = _bands(mask)
    tallest = max((b - a for a, b in bands), default=0)
    return sum(b - a > tallest * 0.5 for a, b in bands) == 1


def ink_runs_past(image: Image.Image, box: Box) -> Box | None:
    """The part of a line of text drawn beyond the right side of its own box, if any."""
    height = box.height
    inside = ink_mask(image, box)
    if inside is None or not _is_one_line(inside) or drawn_part(image, box).x2 < box.x2 - height * 0.3:
        return None
    reach = Box(max(0, box.x2 - height), box.y1, min(image.width, box.x2 + height * 4), box.y2)
    mask = ink_mask(image, reach)
    if mask is None:
        return None
    rows, columns = len(mask), len(mask[0])
    edge = round(box.x2 - reach.x1)
    if edge < 2 or columns - edge < 3:
        return None
    filled = [sum(mask[r][c] for r in range(rows)) for c in range(columns)]
    if max(filled) >= rows * 0.95 or not any(filled[max(0, edge - round(height * 0.15)):edge]):
        return None
    allowed_gap = max(2, height * 0.25)  # wider than a space between words
    last, gap = edge, 0
    for column in range(edge, columns):
        if filled[column]:
            last, gap = column + 1, 0
        else:
            gap += 1
            if gap > allowed_gap:
                break
    if last - edge < height * 0.25:
        return None
    return Box(box.x2, box.y1, reach.x1 + last, box.y2)


def one_line_height(image: Image.Image, box: Box) -> int | None:
    """Height of the letters in a box that holds one line of text."""
    mask = ink_mask(image.convert("RGB"), box)
    return _line_height(mask) if mask and _is_one_line(mask) else None


def contrast(image: Image.Image, box: Box) -> float | None:
    """The contrast ratio of the text in a box, or None if it is not on a plain background."""
    x1, y1 = max(0, round(box.x1)), max(0, round(box.y1))
    x2, y2 = min(image.width, round(box.x2)), min(image.height, round(box.y2))
    area = (x2 - x1) * (y2 - y1)
    if x2 - x1 < 3 or y2 - y1 < 5 or area > MAX_AREA:
        return None
    colours = sorted(image.crop((x1, y1, x2, y2)).getcolors(area), reverse=True)
    count, back = colours[0]
    if count < area * PLAIN_BACKGROUND:
        return None
    light = _luminance(back)
    ink = sorted(((_ratio(light, _luminance(c)), n) for n, c in colours), reverse=True)
    passed = 0
    for ratio, n in ink:  # the letters' own colour is the strongest, and soft edges, borders and shadows come after it
        passed += n
        if passed >= max(LEAST_PIXELS, area * LEAST_LETTERS):
            return ratio if ratio > NOT_BACKGROUND else None
    return None


def _luminance(colour: tuple[int, int, int]) -> float:
    parts = [v / 255 for v in colour]
    red, green, blue = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in parts)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _ratio(a: float, b: float) -> float:
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)
