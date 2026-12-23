"""iOS lists items that are scrolled away or covered by a bar, so these checks work out what is in view."""

import pytest
from PIL import Image

from screenproof.checks import check_screen
from screenproof.screen import parse

from .conftest import node, tree

SIZE = (400, 800)
BARS = [{**node((370, 100, 398, 700)), "a11y": "Vertical scroll bar, 1 page", "c": [node((395, 100, 398, 300))]},
        {**node((0, 670, 400, 698)), "a11y": "Horizontal scroll bar, 1 page", "c": [node((0, 695, 390, 698))]}]
TAB_BAR = node((0, 700, 400, 800), c=[node((10, 710, 90, 750), a11y="Training")])


def kinds(*children):
    screen = parse(tree(*children, platform="ios", root=(0, 0, *SIZE)), False, SIZE)
    return [f.kind for f in check_screen(screen, Image.new("RGB", SIZE, "white"))]


def page(*items, content=(0, 100, 400, 1200)):
    return node((0, 100, 400, 700), c=[node(content, c=list(items)), *BARS])


@pytest.mark.parametrize("box", [(10, 705, 200, 745), (10, 690, 200, 730), (10, 20, 200, 60)])
def test_items_scrolled_behind_a_bar_are_not_overlaps(box):
    header = node((0, 0, 400, 100), c=[node((10, 20, 150, 60), a11y="Manage booking")])
    assert kinds(header, page(node(box, a11y="Total: 49 pounds")), TAB_BAR) == []


def test_items_that_collide_inside_a_scrolling_page_are_still_reported():
    assert kinds(page(node((20, 300, 100, 330), a11y="7.25"), node((60, 300, 150, 330), a11y="Was 9.00"))) == ["overlap"]


def test_items_that_collide_on_a_flat_screen_are_still_reported():
    assert kinds(node((20, 300, 100, 330), a11y="7.25"), node((60, 300, 150, 330), a11y="Was 9.00")) == ["overlap"]


def test_a_group_does_not_overlap_what_it_holds():
    assert kinds(node((10, 100, 390, 150), a11y="Sections"), node((14, 104, 100, 146), a11y="Upcoming")) == []


def test_a_message_over_the_page_is_not_an_overlap():
    message = node((0, 40, 400, 90), c=[node((60, 45, 300, 85), a11y="Your certificate is ready")])
    header = node((0, 0, 400, 100), c=[node((60, 50, 280, 80), a11y="Certificate of attendance")])
    assert kinds(header, message) == []


def test_a_sideways_list_may_run_off_the_edge_but_the_page_may_not():
    card = node((300, 300, 480, 340), a11y="Next workshop")
    row = node((0, 280, 400, 400), c=[node((0, 280, 900, 400), c=[card]), *BARS])
    assert kinds(page(row)) == []
    assert kinds(page(card)) == ["off-screen"]


def test_a_group_is_judged_by_its_full_size_not_by_the_letters_seen_in_it():
    children = node((10, 100, 390, 150), a11y="Sections"), node((14, 104, 100, 146), a11y="Upcoming")
    screen = parse(tree(*children, platform="ios", root=(0, 0, *SIZE)), False, SIZE)
    image = Image.new("RGB", SIZE, "white")
    image.paste("black", (20, 115, 95, 130))
    assert check_screen(screen, image) == []
