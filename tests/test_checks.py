import pytest
from PIL import Image, ImageDraw

from screenproof import pixels, screen
from screenproof.checks import MAX_OVERLAPS, check_screen, check_with_doubt
from screenproof.checks import words_on as screen_words

from .conftest import node, tree


def found(image, *children, platform="android", density=2.625, root=(0, 0, 1080, 1920)):
    parsed = screen.parse(tree(*children, platform=platform, root=root), platform == "web", image.size)
    return [(f.kind, f.text) for f in check_screen(parsed, image, density)]


def test_reports_text_that_ends_in_dots_the_app_did_not_write(canvas):
    image, write = canvas
    box = write(100, 300, "Confirm b...")
    assert found(image, node(box, "Confirm booking")) == [("cut-off", "Confirm booking")]


@pytest.mark.parametrize("shown, full", [
    ("Loading...", "Loading..."),
    ("Confirm booking.", "Confirm booking."),
    ("iii iii", "iii iii"),
    ("Mr. A. N. Other", "Mr. A. N. Other"),
])
def test_leaves_complete_text_alone(canvas, shown, full):
    image, write = canvas
    box = write(100, 300, shown)
    assert found(image, node(box, full)) == []


def test_light_text_on_a_dark_background_is_read_too(canvas):
    image, write = canvas
    image.paste("navy", (0, 0, 1080, 1920))
    box = write(100, 300, "Manage b...", "white")
    assert found(image, node(box, "Manage booking")) == [("cut-off", "Manage booking")]


def test_reports_text_that_runs_off_the_right_edge(canvas):
    image, write = canvas
    box = write(900, 300, "Signed-in members only")
    assert found(image, node([900, 300, 1080, box[3]], "Signed-in members only")) == [("off-screen", "Signed-in members only")]


def test_a_sideways_list_may_run_off_the_edge(canvas):
    image, write = canvas
    box = write(900, 300, "Signed-in members only")
    row = node([0, 280, 1080, 360], cls="android.widget.HorizontalScrollView",
               c=[node([900, 300, 1080, box[3]], "Signed-in members only")])
    assert found(image, row) == []


def test_reports_text_drawn_past_its_own_box(canvas):
    image, write = canvas
    x1, y1, x2, y2 = write(200, 300, "4.8 (101 reviews)")
    assert found(image, node([x1, y1, x2 - 70, y2], "4.8 (101 reviews)")) == [("spill", "4.8 (101 reviews)")]


def test_a_neighbour_is_not_mistaken_for_spilling_text(canvas):
    image, write = canvas
    first = write(200, 300, "Earl Grey")
    second = write(first[2] + 2, 300, "Green")
    assert found(image, node(first, "Earl Grey"), node(second, "Green")) == []


def test_reports_two_labels_in_the_same_place(canvas):
    image, write = canvas
    a, b = write(200, 300, "£7.25"), write(240, 300, "Was £9.00")
    assert ("overlap", "£7.25 / Was £9.00") in found(image, node(a, "£7.25"), node(b, "Was £9.00"))


def test_empty_space_beside_a_label_is_not_an_overlap(canvas):
    image, write = canvas
    write(100, 300, "Main sponsor")
    badge = write(800, 300, "Advert")
    assert found(image, node([100, 300, 1000, 340], "Main sponsor"), node(badge, "Advert")) == []


def test_many_overlaps_are_treated_as_stacked_layers(canvas):
    image, _ = canvas
    boxes = [node([100, 300 + n, 400, 340 + n], f"Row {n}") for n in range(8)]
    assert found(image, *boxes) == []


def test_reports_small_and_unnamed_android_buttons(canvas):
    image, _ = canvas
    small = node([100, 300, 160, 360], a11y="Close", clickable=True)
    unnamed = node([100, 600, 300, 800], clickable=True)
    assert found(image, small, unnamed) == [("small-target", "Close"), ("no-name", "")]


def test_a_button_takes_its_name_from_the_text_inside(canvas):
    image, _ = canvas
    assert found(image, node([100, 600, 400, 800], clickable=True, c=[node([110, 620, 390, 780], "Pay")])) == []


def test_ignores_pop_up_backdrops_and_half_scrolled_buttons(canvas):
    image, _ = canvas
    backdrop = node([10, 10, 1070, 1900], clickable=True)
    listing = node([0, 200, 1080, 1000], scroll=True, c=[node([100, 200, 400, 230], "Row", clickable=True)])
    assert found(image, backdrop, listing) == []


def test_button_size_is_not_judged_on_ios(canvas):
    image, _ = canvas
    assert found(image, node([100, 300, 120, 320], clickable=True), platform="ios") == []


def test_web_scale_follows_the_browser_window_when_it_changes(canvas):
    image, write = canvas
    write(400, 600, "Confirm b...")
    half = [v / 2 for v in (400, 600, 640, 640)]
    # The body has a 20 px margin each side of a 540 px window.
    assert found(image, node(half, "Confirm booking"), platform="web", root=(20, 0, 520, 900)) \
        == [("cut-off", "Confirm booking")]


def test_an_empty_screen_has_no_findings():
    parsed = screen.parse({"elements": []}, False, (100, 200))
    assert check_screen(parsed, Image.new("RGB", (100, 200))) == []


def test_pale_text_is_found_but_not_on_a_disabled_button(canvas):
    image, write = canvas
    pale, off, dark = write(100, 300, "Credit lasts", "#c4c8cc"), write(100, 500, "Not yet", "#c4c8cc"), write(100, 700, "Credit")
    parsed = screen.parse(tree(node(pale, "Credit lasts"), node(off, "Not yet", enabled=False), node(dark, "Credit")), False, image.size)
    assert [(f.kind, f.text) for f in check_screen(parsed, image, 2.625)] == [("low-contrast", "Credit lasts")]


@pytest.mark.parametrize("top, is_shown, is_fault", [(300, True, False), (1480, True, True), (1700, False, True)])
def test_a_field_behind_the_keyboard_is_found(canvas, top, is_shown, is_fault):
    image, _ = canvas
    fields = [node([50, top, 1000, top + 130], cls="android.widget.EditText", hint="Email", focused=True)] if is_shown else []
    keys = node([5, 1600, 112, 1750], "q", clickable=True)
    parsed = screen.parse(tree(*fields, keys), False, image.size, keyboard_top=1500)
    assert [f.kind for f in check_screen(parsed, image, 2.625)] == (["keyboard-covers"] if is_fault else []), "the keys are not checked"


def test_the_iphone_status_bar_is_not_checked_as_part_of_the_app(canvas):
    image, write = canvas
    status, own = write(100, 2, "No signal", "#c4c8cc"), write(100, 300, "Credit lasts", "#c4c8cc")
    for platform, expected in (("ios", ["Credit lasts"]), ("android", ["No signal", "Credit lasts"])):
        parsed = screen.parse(tree(node(status, "No signal"), node(own, "Credit lasts"), platform=platform), False, image.size)
        assert [w["text"] for w in screen_words(parsed, image.width)] == expected
        assert [f.text for f in check_screen(parsed, image, 1) if f.kind == "low-contrast"] == expected


@pytest.mark.parametrize("pairs, is_unsure", [(1, False), (MAX_OVERLAPS + 1, True)])
def test_says_when_too_many_overlaps_were_left_out(canvas, pairs, is_unsure):
    image, write = canvas
    items = []
    for n in range(pairs):
        items += [node(write(100, 200 + 150 * n, f"First {n} words"), f"First {n} words"), node(write(160, 205 + 150 * n, f"Other {n} text"), f"Other {n} text")]
    parsed = screen.parse(tree(*items), False, image.size)
    findings, unsure = check_with_doubt(parsed, image, 2.625)
    assert unsure is is_unsure
    assert ("overlap" in {f.kind for f in findings}) is not is_unsure


def test_heavy_dots_of_a_bold_font_are_seen(canvas):
    image, write = canvas
    box = write(100, 300, "norma se")
    draw = ImageDraw.Draw(image)
    small = max(p.height for p in pixels.components(pixels.ink_mask(image, screen.Box(*box))))
    size, foot = round(small * 0.46), 300 + max(p.y2 for p in pixels.components(pixels.ink_mask(image, screen.Box(*box))))
    for n in range(3):
        left = box[2] + 6 + n * (size + 4)
        draw.ellipse((left, foot - size, left + size - 1, foot - 1), fill="black")
    assert found(image, node([*box[:2], box[2] + 60, box[3]], "norma sees more")) == [("cut-off", "norma sees more")]
