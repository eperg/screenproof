"""Turns what Maestro reports about a screen into a flat list of elements."""

from __future__ import annotations

import re
from dataclasses import dataclass

BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
SYSTEM_ID = "com.android.systemui"
TEXT_VIEW = "TextView"  # on an iPhone, a box of text that may or may not be typed in
FIELD_KINDS = ("TextField", "SecureTextField", "SearchField", TEXT_VIEW)
MIN_FIELD_IN_VIEW = 0.5
IOS_STATUS_BOTTOM = 50  # points
IOS_SCROLL_BARS = ("Vertical scroll bar", "Horizontal scroll bar")


@dataclass(frozen=True)
class Box:
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def width(self) -> float:
        return self.x2 - self.x1

    @property
    def height(self) -> float:
        return self.y2 - self.y1

    def scaled(self, factor: float) -> Box:
        return Box(self.x1 * factor, self.y1 * factor, self.x2 * factor, self.y2 * factor)

    def intersection(self, other: Box) -> Box | None:
        box = Box(max(self.x1, other.x1), max(self.y1, other.y1), min(self.x2, other.x2), min(self.y2, other.y2))
        return box if box.width > 0 and box.height > 0 else None

    def union(self, other: Box) -> Box:
        return Box(min(self.x1, other.x1), min(self.y1, other.y1), max(self.x2, other.x2), max(self.y2, other.y2))


def box_of(node: dict) -> Box | None:
    match = BOUNDS.match(str(node.get("b", "")))
    return Box(*(float(v) for v in match.groups())) if match else None


def is_field(kind: str) -> bool:
    """Whether words can be typed in it. A TextView is a field on an iPhone, but plain words on Android."""
    return kind.endswith("EditText") or kind in FIELD_KINDS


@dataclass(frozen=True)
class Element:
    index: int
    ancestors: tuple[int, ...]
    box: Box
    text: str      # words drawn on the screen, as far as the platform tells
    name: str      # what a screen reader would say
    kind: str
    clickable: bool
    scrollable: bool
    is_leaf: bool
    enabled: bool = True
    focused: bool = False
    rid: str = ""  # the name the developer gave it
    state: tuple[bool, bool] = (False, False)  # ticked, selected
    # Known only when a website is explored:
    point: tuple[int, int] | None = None  # where a press reaches it, or None if something covers it
    is_risky: bool = False  # sends a form, starts a download, or has an address such as /logout
    leads_away: bool = False  # to another site, an email or a phone call
    link: str = ""  # the page it opens

    @property
    def is_field(self) -> bool:
        return is_field(self.kind)


@dataclass(frozen=True)
class Screen:
    platform: str  # android, ios or web
    width: float
    height: float
    elements: tuple[Element, ...]
    ios_scroll_areas: frozenset[int] = frozenset()
    keyboard_top: float | None = None
    has_covered_field: bool = False  # most of a field lies behind the keyboard
    address: str = ""  # of the page, when a website is explored
    language: str = ""  # that the page says it is in, likewise

    @property
    def bottom(self) -> float:
        """The lowest point in view, which is the top of the keyboard when it is open."""
        return self.height if self.keyboard_top is None else min(self.height, self.keyboard_top)


def is_ios_status(e: Element, screen: Screen) -> bool:
    """The clock, signal and battery, which an iPhone lists as if they were part of the app."""
    return screen.platform == "ios" and e.box.y2 <= IOS_STATUS_BOTTOM


def parse(tree: dict, is_web: bool, image_size: tuple[int, int], window_width: float | None = None,
          keyboard_top: float | None = None) -> Screen:
    platform = "web" if is_web else tree.get("ui_schema", {}).get("platform", "android")
    elements: list[Element] = []
    for root in tree.get("elements", []):
        _walk(root, (), elements, keyboard_top)
    width = (window_width or _web_width(elements)) if is_web else _phone_width(elements)
    height = width * image_size[1] / image_size[0]
    areas = _ios_scroll_areas(elements) if platform == "ios" else frozenset()
    is_covered = keyboard_top is not None and any(_has_field_below(root, keyboard_top) for root in tree.get("elements", []))
    return Screen(platform, width, height, tuple(elements), areas, keyboard_top, is_covered)


def _has_field_below(node: dict, top: float) -> bool:
    match = BOUNDS.match(str(node.get("b", "")))
    if match and is_field(str(node.get("cls", ""))):
        y1, y2 = float(match[2]), float(match[4])
        if top - y1 < MIN_FIELD_IN_VIEW * (y2 - y1):
            return True
    return any(_has_field_below(c, top) for c in node.get("c", []))


def _ios_scroll_areas(elements: list[Element]) -> frozenset[int]:
    """Scrolling areas, as marked by the driver, or else found by the scroll bars that are their direct children."""
    marked = frozenset(e.index for e in elements if e.scrollable)
    return marked | frozenset(e.ancestors[-1] for e in elements if e.ancestors and e.name.startswith(IOS_SCROLL_BARS))


def _phone_width(elements: list[Element]) -> float:
    return max((e.box.x2 for e in elements if e.box.x1 == 0 and not e.ancestors[1:]), default=0) \
        or max((e.box.x2 for e in elements), default=0)


def _web_width(elements: list[Element]) -> float:
    """An estimate of the browser window's width, for when the browser itself cannot be asked.

    The first element is the page body, which usually has the same margin on both sides.
    """
    return elements[0].box.x1 + elements[0].box.x2 if elements else 0


def _walk(node: dict, ancestors: tuple[int, ...], out: list[Element], keyboard_top: float | None = None,
          is_enabled: bool = True) -> None:
    if str(node.get("rid", "")).startswith(SYSTEM_ID):
        return
    match = BOUNDS.match(str(node.get("b", "")))
    children = node.get("c", [])
    path = ancestors
    if match and keyboard_top is not None and float(match[2]) >= keyboard_top:
        return  # the keyboard itself, or something wholly behind it
    # The outermost element is a wrapper that is always reported as disabled.
    enabled = is_enabled and (bool(node.get("enabled", True)) or not match)
    if match:
        box = Box(*(float(v) for v in match.groups()))
        text = str(node.get("txt") or "").strip()
        name = str(node.get("a11y") or "").strip()
        out.append(Element(
            index=len(out), ancestors=ancestors, box=box, text=text, name=name or text or str(node.get("hint") or ""),
            kind=str(node.get("cls", "")), clickable=bool(node.get("clickable")),
            scrollable=bool(node.get("scroll")), is_leaf=not children,
            enabled=enabled, focused=bool(node.get("focused")), rid=str(node.get("rid", "")).split("/")[-1],
            state=(bool(node.get("checked")), bool(node.get("selected"))),
        ))
        path = (*ancestors, len(out) - 1)
    for child in children:
        _walk(child, path, out, keyboard_top, enabled)
