"""Turns what Maestro reports about a screen into a flat list of elements."""

from __future__ import annotations

import re
from dataclasses import dataclass

BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
SYSTEM_ID = "com.android.systemui"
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


@dataclass(frozen=True)
class Screen:
    platform: str  # android, ios or web
    width: float
    height: float
    elements: tuple[Element, ...]
    ios_scroll_areas: frozenset[int] = frozenset()


def parse(tree: dict, is_web: bool, image_size: tuple[int, int], window_width: float | None = None) -> Screen:
    platform = "web" if is_web else tree.get("ui_schema", {}).get("platform", "android")
    elements: list[Element] = []
    for root in tree.get("elements", []):
        _walk(root, (), elements)
    width = (window_width or _web_width(elements)) if is_web else _phone_width(elements)
    height = width * image_size[1] / image_size[0]
    areas = _ios_scroll_areas(elements) if platform == "ios" else frozenset()
    return Screen(platform, width, height, tuple(elements), areas)


def _ios_scroll_areas(elements: list[Element]) -> frozenset[int]:
    """iOS does not mark scrolling areas, but it lists their scroll bars as direct children."""
    return frozenset(e.ancestors[-1] for e in elements if e.ancestors and e.name.startswith(IOS_SCROLL_BARS))


def _phone_width(elements: list[Element]) -> float:
    return max((e.box.x2 for e in elements if e.box.x1 == 0 and not e.ancestors[1:]), default=0) \
        or max((e.box.x2 for e in elements), default=0)


def _web_width(elements: list[Element]) -> float:
    """An estimate of the browser window's width, for when the browser itself cannot be asked.

    The first element is the page body, which usually has the same margin on both sides.
    """
    return elements[0].box.x1 + elements[0].box.x2 if elements else 0


def _walk(node: dict, ancestors: tuple[int, ...], out: list[Element]) -> None:
    if str(node.get("rid", "")).startswith(SYSTEM_ID):
        return
    match = BOUNDS.match(str(node.get("b", "")))
    children = node.get("c", [])
    path = ancestors
    if match:
        box = Box(*(float(v) for v in match.groups()))
        text = str(node.get("txt") or "").strip()
        name = str(node.get("a11y") or "").strip()
        out.append(Element(
            index=len(out), ancestors=ancestors, box=box, text=text, name=name or text or str(node.get("hint") or ""),
            kind=str(node.get("cls", "")), clickable=bool(node.get("clickable")),
            scrollable=bool(node.get("scroll")), is_leaf=not children,
        ))
        path = (*ancestors, len(out) - 1)
    for child in children:
        _walk(child, path, out)
