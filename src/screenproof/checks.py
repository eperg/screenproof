"""The layout checks. Each one takes a screen and its picture and returns findings."""

from __future__ import annotations

from dataclasses import dataclass, replace

from PIL import Image

from . import pixels
from .screen import Box, Element, Screen

ANDROID_TARGET_DP = 48
# Rounding can make a 48 dp button measure slightly less.
TARGET_TOLERANCE_DP = 1
MIN_TEXT_OVERLAP = 0.35
MIN_BUTTON_OVERLAP = 0.25
# More than this on one screen means whole layers are stacked, not that labels collide.
MAX_OVERLAPS = 6
MIN_TEXT_SIZE = 5
# Anything larger is the backdrop behind a pop-up, not a button.
MAX_BUTTON_SHARE = 0.3
DEFAULT_ANDROID_WIDTH_DP = 411

TITLES = {
    "cut-off": "Text is cut short",
    "off-screen": "Text runs off the screen",
    "spill": "Text spills out of its box",
    "overlap": "Items overlap",
    "small-target": "Button is too small to tap easily",
    "no-name": "Button has no name for screen readers",
    "failed-step": "Test step failed",
}
SEVERITIES = {
    "failed-step": "high", "overlap": "medium", "off-screen": "medium", "cut-off": "medium",
    "spill": "medium", "no-name": "medium", "small-target": "low",
}


@dataclass(frozen=True)
class Finding:
    kind: str
    text: str
    detail: str
    box: Box  # in picture pixels


def check_screen(screen: Screen, image: Image.Image, density: float | None = None) -> list[Finding]:
    if not screen.width:
        return []
    scale = image.width / screen.width
    texts = _visible_texts(screen)
    found = [f for t in texts for f in _check_text(t, screen, image, scale)]
    found += _overlaps(screen, texts, image, scale)
    if screen.platform == "android":
        found += _targets(screen, scale, density or screen.width / DEFAULT_ANDROID_WIDTH_DP)
    return found


def _visible_texts(screen: Screen) -> list[Element]:
    def is_text(e: Element) -> bool:
        words = e.text or (e.name if screen.platform == "ios" else "")
        return bool(words) and e.is_leaf and e.box.width >= MIN_TEXT_SIZE and e.box.height >= MIN_TEXT_SIZE \
            and e.box.x1 < screen.width and e.box.x2 > 0 and e.box.y1 < screen.height and e.box.y2 > 0
    return [e for e in screen.elements if is_text(e)]


def _words(e: Element) -> str:
    return e.text or e.name


def _check_text(e: Element, screen: Screen, image: Image.Image, scale: float) -> list[Finding]:
    words, box = _words(e), e.box.scaled(scale)
    is_cut_by_scroll = _is_clipped(e, screen)
    if not is_cut_by_scroll and not words.endswith(("…", "...")) and pixels.ends_in_ellipsis(image, box):
        return [Finding("cut-off", words, f'The full text is "{words}", but the screen shows it ending in dots.', box)]
    if _in_sideways_list(e, screen):
        return []
    side = _off_side(e, screen, image, box)
    if side:
        shown = Box(max(0, box.x1), box.y1, min(image.width, box.x2), box.y2)
        return [Finding("off-screen", words, f'"{words}" goes past the {side} edge of the screen.', shown)]
    spill = None if is_cut_by_scroll or _has_neighbour(e, screen) else pixels.ink_runs_past(image, box)
    if spill:
        return [Finding("spill", words, f'"{words}" is wider than the space it was given.', box.union(spill))]
    return []


def _off_side(e: Element, screen: Screen, image: Image.Image, box: Box) -> str | None:
    if e.box.x2 > screen.width + 2:
        return "right"
    if e.box.x1 < -2:
        return "left"
    if e.box.x2 >= screen.width - 1 and e.box.x1 > 0 and pixels.ink_touches_right(image, box):
        return "right"
    return None


def _in_sideways_list(e: Element, screen: Screen) -> bool:
    kinds = (screen.elements[i].kind for i in e.ancestors)
    return any("HorizontalScroll" in k or "ViewPager" in k for k in kinds)


def _has_neighbour(e: Element, screen: Screen) -> bool:
    """Whether something else is drawn just to the right, so ink there is not this text."""
    zone = Box(e.box.x2 - 1, e.box.y1, e.box.x2 + e.box.height, e.box.y2)
    return any(o.is_leaf and o.index != e.index and o.box.x1 > e.box.x1 and o.box.intersection(zone)
               for o in screen.elements)


def _overlaps(screen: Screen, texts: list[Element], image: Image.Image, scale: float) -> list[Finding]:
    buttons = [e for e in screen.elements if e.clickable]
    drawn = [replace(e, box=pixels.drawn_part(image, e.box.scaled(scale)).scaled(1 / scale)) for e in texts]
    pairs = [(a, b, MIN_TEXT_OVERLAP) for i, a in enumerate(drawn) for b in drawn[i + 1:]]
    pairs += [(a, b, MIN_BUTTON_OVERLAP) for i, a in enumerate(buttons) for b in buttons[i + 1:]]
    found = [f for a, b, least in pairs if (f := _overlap(a, b, least, screen, scale))]
    return found if len(found) <= MAX_OVERLAPS else []


def _overlap(a: Element, b: Element, least: float, screen: Screen, scale: float) -> Finding | None:
    if a.index in b.ancestors or b.index in a.ancestors:
        return None
    common = a.box.intersection(b.box)
    names = _label(a, screen), _label(b, screen)
    if common is None or names[0] in names[1] or names[1] in names[0]:
        return None
    if common.height < least * min(a.box.height, b.box.height) or common.width < 0.1 * min(a.box.width, b.box.width):
        return None
    detail = f'"{names[0]}" and "{names[1]}" take up the same space, so one may cover the other.'
    return Finding("overlap", " / ".join(names), detail, a.box.union(b.box).scaled(scale))


def _label(e: Element, screen: Screen) -> str:
    if e.name:
        return e.name
    inside = [o.name for o in screen.elements if e.index in o.ancestors and o.name]
    return " ".join(inside)


def _targets(screen: Screen, scale: float, density: float) -> list[Finding]:
    found = []
    for e in screen.elements:
        if not e.clickable or e.box.width <= 0 or e.box.height <= 0 or _is_clipped(e, screen):
            continue
        name = _label(e, screen)
        is_backdrop = e.box.width * e.box.height > MAX_BUTTON_SHARE * screen.width * screen.height
        if not name and not is_backdrop:
            found.append(Finding("no-name", "", "A screen reader has nothing to say for this button.",
                                 e.box.scaled(scale)))
        width, height = e.box.width / density, e.box.height / density
        if min(width, height) < ANDROID_TARGET_DP - TARGET_TOLERANCE_DP:
            size = f"{width:.0f} x {height:.0f} dp"
            found.append(Finding("small-target", name, f"It is {size}. Android advises at least "
                                 f"{ANDROID_TARGET_DP} x {ANDROID_TARGET_DP} dp.", e.box.scaled(scale)))
    return found


def _is_clipped(e: Element, screen: Screen) -> bool:
    """Whether the edge of the screen or of a scrolling area hides part of the button."""
    frames = [Box(0, 0, screen.width, screen.height)]
    frames += [screen.elements[i].box for i in e.ancestors if screen.elements[i].scrollable]
    return any(e.box.y1 <= f.y1 or e.box.y2 >= f.y2 - 1 or e.box.x1 < f.x1 or e.box.x2 > f.x2 for f in frames)
