"""Works out what is really in view: items scrolled out of sight, sideways lists, and layers drawn over each other."""

from __future__ import annotations

from .screen import IOS_SCROLL_BARS, Box, Element, Screen

# How far, in screen units, a list must run past its frame to count as scrolling sideways.
SIDEWAYS_MARGIN = 2


def scroll_areas(e: Element, screen: Screen) -> list[Element]:
    """The scrolling areas around an element, outermost first."""
    return [screen.elements[i] for i in e.ancestors if screen.elements[i].scrollable or i in screen.ios_scroll_areas]


def visible_box(e: Element, screen: Screen) -> Box | None:
    """The part of the element that the screen and its scrolling areas leave in view, or None."""
    box: Box | None = Box(0, 0, screen.width, screen.bottom).intersection(e.box)
    for area in scroll_areas(e, screen):
        box = box and box.intersection(area.box)
    return box


def is_in_sideways_list(e: Element, screen: Screen) -> bool:
    for i in e.ancestors:
        area = screen.elements[i]
        if "HorizontalScroll" in area.kind or "ViewPager" in area.kind:
            return True
        if i in screen.ios_scroll_areas and any(_is_child(c, area) and c.box.width > area.box.width + SIDEWAYS_MARGIN
                                                for c in screen.elements):
            return True
    return False


def are_separate_layers(a: Element, b: Element, screen: Screen) -> bool:
    """Whether iOS drew these in different layers, such as a message over a page, or one is a group holding the other."""
    if screen.platform != "ios":
        return False
    # The boxes passed in may be trimmed to the drawn letters, so compare the full ones.
    full_a, full_b = screen.elements[a.index].box, screen.elements[b.index].box
    if _holds(full_a, full_b) or _holds(full_b, full_a):
        return True
    shared = [i for i, j in zip(a.ancestors, b.ancestors, strict=False) if i == j]
    if not shared:
        return True
    is_whole_screen = screen.elements[shared[-1]].box.height >= screen.height - 1
    is_wrapped = max(len(a.ancestors), len(b.ancestors)) > len(shared)
    return is_whole_screen and is_wrapped


def _holds(outer: Box, inner: Box) -> bool:
    return outer.intersection(inner) == inner and outer.width * outer.height >= 2 * inner.width * inner.height


def _is_child(e: Element, parent: Element) -> bool:
    return bool(e.ancestors) and e.ancestors[-1] == parent.index and not e.name.startswith(IOS_SCROLL_BARS)

