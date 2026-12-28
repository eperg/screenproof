"""The layout checks. Each one takes a screen and its picture and returns findings."""

from __future__ import annotations

from dataclasses import dataclass, replace

from PIL import Image

from . import pixels
from .layers import are_separate_layers, is_in_sideways_list, scroll_areas, visible_box
from .screen import MIN_FIELD_IN_VIEW, TEXT_VIEW, Box, Element, Screen, is_ios_status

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
# The least the accessibility guidelines (WCAG) allow for large text. Small text needs 4.5, but smooth edges make
# thin letters measure paler than they are.
MIN_CONTRAST_RATIO = 3.0

TITLES = {
    "cut-off": "Text is cut short",
    "off-screen": "Text runs off the screen",
    "spill": "Text spills out of its box",
    "overlap": "Items overlap",
    "small-target": "Button is too small to tap easily",
    "no-name": "Button has no name for screen readers",
    "failed-step": "Test step failed",
    "low-contrast": "Text is hard to read against its background",
    "keyboard-covers": "The keyboard covers the field",
    "crash": "The app closed unexpectedly",
    "broken-page": "The page did not load properly",
    "broken-image": "A picture did not load",
    "page-error": "The page has a script error",
    "values-differ": "Two screens show different values",
    "fixed-text": "Text ignores the reader's text size",
    "untranslated": "Text is not translated",
}
SEVERITIES = {
    "failed-step": "high", "overlap": "medium", "off-screen": "medium", "cut-off": "medium",
    "spill": "medium", "no-name": "medium", "small-target": "low",
    "low-contrast": "medium", "keyboard-covers": "high", "crash": "high", "values-differ": "high",
    "fixed-text": "medium", "untranslated": "medium", "broken-page": "high", "broken-image": "medium", "page-error": "medium",
}


@dataclass(frozen=True)
class Finding:
    kind: str
    text: str
    detail: str
    box: Box  # in picture pixels


def check_screen(screen: Screen, image: Image.Image, density: float | None = None) -> list[Finding]:
    return check_with_doubt(screen, image, density)[0]


def check_with_doubt(screen: Screen, image: Image.Image, density: float | None = None) -> tuple[list[Finding], bool]:
    """The findings, and whether overlaps were left out because there were too many to be labels that collide."""
    if not screen.width:
        return [], False
    scale = image.width / screen.width
    texts = _visible_texts(screen)
    found = [f for t in texts for f in _check_text(t, screen, image, scale)]
    overlaps = _overlaps(screen, texts, image, scale)
    is_unsure = len(overlaps) > MAX_OVERLAPS
    found += [] if is_unsure else overlaps
    found += [f for t in texts if (f := _contrast(t, screen, image, scale))]
    found += _keyboard(screen, image, scale)
    if screen.platform == "android":
        found += _targets(screen, scale, density or screen.width / DEFAULT_ANDROID_WIDTH_DP)
    return found, is_unsure


def words_on(screen: Screen, image_width: int) -> list[dict]:
    """Every piece of text in view, in reading order of the app, with its place in the picture."""
    scale = image_width / screen.width if screen.width else 1
    return [{"text": _words(e), "box": [round(v) for v in (b.x1, b.y1, b.x2, b.y2)]}
            for e in _visible_texts(screen) if not is_ios_status(e, screen) for b in [e.box.scaled(scale)]]


def _contrast(e: Element, screen: Screen, image: Image.Image, scale: float) -> Finding | None:
    if not e.enabled or (e.is_field and e.kind != TEXT_VIEW) or _is_clipped(e, screen) or is_ios_status(e, screen):
        return None
    ratio = pixels.contrast(image, e.box.scaled(scale))
    if ratio is None or ratio >= MIN_CONTRAST_RATIO:
        return None
    detail = f'"{_words(e)}" has a contrast of about {ratio:.1f} to 1. It should be at least 4.5, or 3 for large text.'
    return Finding("low-contrast", _words(e), detail, e.box.scaled(scale))


def _keyboard(screen: Screen, image: Image.Image, scale: float) -> list[Finding]:
    """A field behind the keyboard is not among the elements, so it shows as no field in use at all."""
    if screen.keyboard_top is None:
        return []
    if screen.platform == "ios" and not screen.has_covered_field:
        return []
    # An iPhone does not say which field is in use, so any field in view is taken to be the one.
    fields = [e for e in screen.elements if (e.is_field if screen.platform == "ios" else e.focused)]
    if any(screen.keyboard_top - e.box.y1 >= MIN_FIELD_IN_VIEW * e.box.height for e in fields):
        return []
    name = fields[0].name if fields else ""
    box = fields[0].box.scaled(scale) if fields else Box(0, screen.keyboard_top * scale, image.width, image.height)
    return [Finding("keyboard-covers", name, "The keyboard is open, but the field being typed in is not in view.", box)]


def _visible_texts(screen: Screen) -> list[Element]:
    def is_text(e: Element) -> bool:
        words = e.text or (e.name if screen.platform == "ios" else "")
        return bool(words) and e.is_leaf and e.box.width >= MIN_TEXT_SIZE and e.box.height >= MIN_TEXT_SIZE \
            and visible_box(e, screen) is not None
    return [e for e in screen.elements if is_text(e)]


def _words(e: Element) -> str:
    return e.text or e.name


def _check_text(e: Element, screen: Screen, image: Image.Image, scale: float) -> list[Finding]:
    words, box = _words(e), e.box.scaled(scale)
    is_cut_by_scroll = _is_clipped(e, screen)
    if not is_cut_by_scroll and not words.endswith(("…", "...")) and pixels.ends_in_ellipsis(image, box):
        return [Finding("cut-off", words, f'The full text is "{words}", but the screen shows it ending in dots.', box)]
    if is_in_sideways_list(e, screen):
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


def _has_neighbour(e: Element, screen: Screen) -> bool:
    """Whether something else is drawn just to the right, so ink there is not this text."""
    zone = Box(e.box.x2 - 1, e.box.y1, e.box.x2 + e.box.height, e.box.y2)
    return any(o.is_leaf and o.index != e.index and o.box.x1 > e.box.x1 and o.box.intersection(zone)
               for o in screen.elements)


def _overlaps(screen: Screen, texts: list[Element], image: Image.Image, scale: float) -> list[Finding]:
    buttons = [e for e in screen.elements if e.clickable and screen.platform != "ios"]
    drawn = [replace(e, box=pixels.drawn_part(image, box.scaled(scale)).scaled(1 / scale))
             for e in texts if (box := visible_box(e, screen))]
    pairs = [(a, b, MIN_TEXT_OVERLAP) for i, a in enumerate(drawn) for b in drawn[i + 1:]]
    pairs += [(a, b, MIN_BUTTON_OVERLAP) for i, a in enumerate(buttons) for b in buttons[i + 1:]]
    return [f for a, b, least in pairs if (f := _overlap(a, b, least, screen, scale))]


def _overlap(a: Element, b: Element, least: float, screen: Screen, scale: float) -> Finding | None:
    if a.index in b.ancestors or b.index in a.ancestors or are_separate_layers(a, b, screen):
        return None
    common = a.box.intersection(b.box)
    names = _label(a, screen), _label(b, screen)
    if common is None or names[0] in names[1] or names[1] in names[0]:
        return None
    if common.height < least * min(a.box.height, b.box.height) or common.width < 0.1 * min(a.box.width, b.box.width):
        return None
    detail = f'"{names[0]}" and "{names[1]}" take up the same space, so one may cover the other.'
    return Finding("overlap", " / ".join(names), detail, a.box.union(b.box).scaled(scale))


def is_running_text(finding: Finding, texts: list[dict]) -> bool:
    """Whether a fault is only words in the middle of a sentence, such as a bold one, or a link that wraps to a new line.

    A browser says where each line of text is. Without that, nothing is ruled out."""
    lines: dict[str, list[Box]] = {}
    for t in texts:
        lines[t["text"]] = [*lines.get(t["text"], []), *(Box(*line) for line in t.get("lines", []))]
    if finding.kind == "spill":  # what is drawn past the box is the text that follows it on the line
        middle = (finding.box.y1 + finding.box.y2) / 2
        own = [line for line in lines.get(finding.text, []) if line.y1 < middle < line.y2 and line.intersection(finding.box)]
        after = [line for text, places in lines.items() if text != finding.text for line in places
                 if line.y1 < middle < line.y2 and finding.box.x1 < line.x1 < finding.box.x2]
        # In a sentence the next words start where these end. Where they start sooner, one is drawn over the other.
        return bool(own and after) and min(a.x1 for a in after) >= max(o.x2 for o in own) - 1
    if finding.kind == "overlap":
        one, _, other = finding.text.partition(" / ")
        if not lines.get(one) or not lines.get(other):
            return False
        return not any(_covers(a, b) for a in lines[one] for b in lines[other])
    return False


def _covers(a: Box, b: Box) -> bool:
    common = a.intersection(b)
    return common is not None and common.width > 1 and common.height >= MIN_TEXT_OVERLAP * min(a.height, b.height)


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
    frames = [Box(0, 0, screen.width, screen.bottom)]
    frames += [f.box for f in scroll_areas(e, screen)]
    return any(e.box.y1 <= f.y1 or e.box.y2 >= f.y2 - 1 or e.box.x1 < f.x1 or e.box.x2 > f.x2 for f in frames)
