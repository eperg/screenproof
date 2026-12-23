import http.client
import json
import plistlib

import pytest
from PIL import Image

from screenproof import explore, iphone, personas
from screenproof.checks import check_screen
from screenproof.explore import Exploration, Explorer, IPhone, _back_point, _scroll
from screenproof.maestro import Device, MaestroError, StepOutcome
from screenproof.runner import Options, run
from screenproof.screen import parse

from .conftest import node, png, tree

SIZE = (402, 874)
SIMULATOR = Device("SIM", "iPhone", "ios")
APP = "demo.shop"
BUTTON, CELL, TEXT, FIELD, SCROLL, KEYBOARD = 9, 75, 48, 49, 46, 19


def item(kind, box, label="", rid="", **extra):
    """The same thing as the driver and as Maestro give it."""
    x1, y1, x2, y2 = box
    raw = {"elementType": kind, "label": label, "identifier": rid, "enabled": True,
           "frame": {"X": x1 + (0.4 if x1 > 0 else 0), "Y": y1 + 0.3, "Width": x2 - x1, "Height": y2 - y1}}
    return raw, node(box, "", a11y=label, rid=rid, **extra)


def marked(*pairs):
    return iphone.with_kinds(tree(*(n for _, n in pairs), platform="ios", root=(0, 0, *SIZE)), [r for r, _ in pairs])


def on_screen(*pairs):
    found = marked(*pairs)
    return parse(found, False, SIZE, None, found["keyboard_top"])


def test_only_what_the_driver_calls_a_button_can_be_tapped():
    screen = on_screen(item(BUTTON, (20, 200, 380, 250), "Teas"), item(TEXT, (20, 300, 380, 330), "Available credit"),
                       item(FIELD, (20, 400, 380, 444), "Email"), item(1, (20, 500, 380, 550), "Help"))
    assert [(e.name, e.is_field) for e in screen.elements if e.clickable] == [("Teas", False), ("Email", True), ("Help", False)]


def test_an_item_that_moved_between_the_two_readings_is_not_a_button():
    (raw, _), (_, elsewhere) = item(BUTTON, (20, 200, 380, 250), "Teas"), item(BUTTON, (20, 300, 380, 350), "Teas")
    found = iphone.with_kinds(tree(elsewhere, platform="ios"), [raw])
    assert not any(e.clickable for e in parse(found, False, SIZE).elements)


def test_a_row_that_holds_a_button_is_left_to_the_button():
    (row, shown_row), (inner, shown_inner) = item(CELL, (0, 200, 402, 260), "Order 1"), item(BUTTON, (300, 210, 390, 250), "Open")
    found = iphone.with_kinds(tree({**shown_row, "c": [shown_inner]}, platform="ios"), [row, inner])
    assert [e.name for e in parse(found, False, SIZE).elements if e.clickable] == ["Open"]


@pytest.mark.parametrize("value, place", [("0%", (369, 116, 399, 812)), ("٠٪", (369, 116, 399, 812)), ("100%", (62, 841, 340, 871)),
                                          ("\u200f0\u200e%\u200e", (-24, 116, 6, 812))])
def test_scroll_bars_are_dropped_in_any_language(value, place):
    (area, shown), bar = item(SCROLL, (0, 0, *SIZE)), item(1, place, "Scroll bar", val=value)
    content = item(1, (20, 200, 380, 260), "Storage used", val="80%")
    found = iphone.with_kinds(tree({**shown, "c": [bar[1], content[1]]}, platform="ios"), [area, bar[0], content[0]])
    assert [e.name for e in parse(found, False, SIZE).elements if e.name] == ["Storage used"], "a percentage in the app is kept"


def test_without_the_driver_nothing_changes():
    before = tree(node((0, 0, 10, 10), "x"), platform="ios")
    assert iphone.with_kinds(before, None) is before


@pytest.mark.parametrize("field, is_fault", [((20, 624, 380, 668), True), ((20, 540, 380, 584), True), ((20, 300, 380, 344), False), (None, False)])
def test_a_field_behind_the_iphone_keyboard_is_found(field, is_fault):
    fields = [item(FIELD, field, "Email")] if field else []
    screen = on_screen(item(TEXT, (20, 100, 200, 130), "Sign in"), *fields, item(1, (0, 546, 402, 874), rid="inputView"),
                       item(KEYBOARD, (0, 590, 402, 816)), item(20, (4, 597, 44, 651), "Q"))
    assert int(screen.keyboard_top) == 546
    found = check_screen(screen, Image.new("RGB", SIZE, "white"))
    assert [f.kind for f in found if f.kind == "keyboard-covers"] == (["keyboard-covers"] if is_fault else [])


@pytest.mark.parametrize("content_ends, scrolls", [(1266, True), (700, False)])
def test_only_a_page_that_runs_on_is_scrolled(content_ends, scrolls):
    (area, shown_area), (content, shown_content) = item(SCROLL, (0, 0, *SIZE)), item(1, (20, 132, 380, content_ends))
    found = iphone.with_kinds(tree({**shown_area, "c": [shown_content]}, platform="ios", root=(0, 0, *SIZE)), [area, content])
    assert bool(_scroll(parse(found, False, SIZE))) is scrolls


class FakeSimulator:
    """Answers both Maestro's questions and the driver's, for a small app with a Back button."""

    PAGES = {"Home": ["Teas", "Gifts", "Website", "Email", "Delete account"], "Teas": ["Green tea"], "Green tea": []}

    def __init__(self):
        self.stack, self.front, self.is_running, self.keyboard, self.tapped, self.starts = ["Home"], APP, True, False, [], 0

    def _pairs(self):
        page = self.stack[-1]
        back = [item(BUTTON, (16, 62, 60, 106), self.stack[-2], "BackButton")] if len(self.stack) > 1 else []
        kinds = [FIELD if name == "Email" else BUTTON for name in self.PAGES[page]]
        buttons = [item(k, (20, 200 + 60 * i, 380, 250 + 60 * i), n) for i, (n, k) in enumerate(zip(self.PAGES[page], kinds, strict=True))]
        keys = [item(KEYBOARD, (0, 590, 402, 816))] if self.keyboard else []
        return [item(TEXT, (100, 120, 300, 150), f"Page {page}"), *back, *buttons, *keys]

    def items(self, _id):
        return [r for r, _ in self._pairs()]

    def inspect(self, _id):
        return tree(*(n for _, n in self._pairs()), platform="ios", root=(0, 0, *SIZE))

    def screenshot(self, _id):
        return png(Image.new("RGB", SIZE, "white"))

    def run(self, _id, text, _env):
        if "launchApp" in text:
            self.stack, self.front, self.is_running, self.keyboard = ["Home"], APP, True, False
            self.starts += 1
        elif "hideKeyboard" in text:
            return StepOutcome(False, "no way to hide it")
        elif "point" in text:
            y = int(text.split('point: "')[1].split('"')[0].split(",")[1])
            if y < 110:
                self.stack.pop()
                self.tapped.append("Back")
            elif (name := next((n for i, n in enumerate(self.PAGES[self.stack[-1]]) if 200 + 60 * i <= y <= 250 + 60 * i), None)):
                self._tap(name)
        return StepOutcome(True, "")

    def _tap(self, name):
        self.tapped.append(name)
        if name == "Gifts":
            self.front, self.is_running = "com.apple.springboard", False
        elif name == "Website":
            self.front = "com.apple.mobilesafari"
        elif name == "Email":
            self.keyboard = True
        elif name in self.PAGES:
            self.stack.append(name)


@pytest.fixture
def simulator(monkeypatch):
    fake = FakeSimulator()
    fake.pid = 0
    monkeypatch.setattr(iphone, "items", fake.items)
    monkeypatch.setattr(iphone, "is_in_front", lambda _id, app: fake.front == app)
    monkeypatch.setattr(iphone, "has_closed", lambda _id, _app: not fake.is_running)
    monkeypatch.setattr(iphone, "language", lambda _id, _app: "en-GB")
    return fake


def test_an_iphone_app_is_explored_with_its_own_back_button(simulator, tmp_path):
    results = run(simulator, [Exploration(APP)], SIMULATOR, Options(tmp_path, {}, "Shop"), lambda _t: None, ())
    explored = results["tests"][0]["explored"]
    assert sorted(simulator.tapped) == ["Back", "Back", "Email", "Gifts", "Green tea", "Teas", "Website"]
    assert explored["why_it_ended"].startswith("Every button") and explored["left_alone"] == ["Delete account"]
    assert explored["opened_other_apps"] == ["Tap Website"]
    assert [f["text"] for f in results["findings"] if f["kind"] == "crash"] == ["Tap Gifts"]


def test_with_no_back_button_the_app_is_started_again(simulator, monkeypatch, tmp_path):
    monkeypatch.setattr(explore, "_back_point", lambda _screen: None)
    results = run(simulator, [Exploration(APP)], SIMULATOR, Options(tmp_path, {}, "Shop"), lambda _t: None, ())
    assert "Back" not in simulator.tapped and "Green tea" in simulator.tapped
    assert "Back" not in [s["label"] for s in results["tests"][0]["steps"]]


def test_a_real_iphone_is_refused(simulator, monkeypatch):
    monkeypatch.setattr(iphone, "is_in_front", lambda _id, _app: None)
    phone = IPhone(simulator, "PHONE", APP)
    with pytest.raises(MaestroError, match="simulator"):
        Explorer(Exploration(APP), phone, None, None, lambda _t: None).run()
    assert simulator.tapped == []


LISTED = "PID\tStatus\tLabel\n900\t0\tUIKitApplication:dev.mobile.maestro-driver-iosUITests.xctrunner[eb][rb]\n-\t0\tUIKitApplication:demo.shop.other[1][rb]\n"


class Answer:
    def __init__(self, body):
        self._body = json.dumps(body).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


@pytest.fixture
def driver(monkeypatch):
    """The simulator's own commands, and a driver that moved from port 1 to port 22087."""
    asked = []

    def opened(request, timeout):
        asked.append(request.full_url)
        if ":1/" in request.full_url:
            raise ConnectionRefusedError
        if "runningApp" in request.full_url:
            return Answer({"runningAppBundleId": APP})
        return Answer({"axElement": {"elementType": 0, "children": [item(BUTTON, (16, 62, 60, 106), "Home", "BackButton")[0]]}})

    answers = {"launchctl": LISTED + "901\t0\tUIKitApplication:demo.shop[2][rb]\n", "lsof": "x TCP 127.0.0.1:22087 (LISTEN)"}
    monkeypatch.setattr(iphone, "_out", lambda command: next((v for k, v in answers.items() if k in command), None))
    monkeypatch.setattr(iphone, "_open", opened)
    monkeypatch.setattr(iphone, "_drivers", {"SIM": (1, 1)})
    monkeypatch.setattr(iphone, "_is_alive", lambda _process: True)
    monkeypatch.setattr(iphone, "CRASH_WAIT", 0)
    return answers, asked


def test_the_driver_is_found_again_when_its_port_changes(driver):
    assert iphone.items("SIM")[1]["label"] == "Home"
    assert iphone.is_in_front("SIM", APP) is True and iphone.is_in_front("SIM", "demo.other") is False
    assert all(url.startswith("http://127.0.0.1:") for url in driver[1])


def test_an_app_has_closed_only_when_it_is_known_not_to_run(driver):
    assert not iphone.has_closed("SIM", APP)
    driver[0]["launchctl"] = LISTED
    assert iphone.has_closed("SIM", APP), "another app with a longer name does not count"
    del driver[0]["launchctl"]
    assert not iphone.has_closed("SIM", APP), "no answer says nothing about the app"


def test_no_simulator_gives_no_answers():
    assert (iphone.items("X"), iphone.language("X", APP), iphone.is_in_front("X", APP), iphone.languages("X")) == (None,) * 4


def test_the_apps_own_language_comes_before_the_simulators(monkeypatch, tmp_path):
    answers = {"get_app_container": f"{tmp_path}\n", "launchctl": LISTED, "defaults": '(\n    "en-PH",\n    fil\n)\n'}
    monkeypatch.setattr(iphone, "_out", lambda command: next((v for k, v in answers.items() if k in command), None))
    assert iphone.languages("SIM") == ["en-PH", "fil"] and iphone.language("SIM", APP) == "en-PH"
    folder = tmp_path / "Library/Preferences"
    folder.mkdir(parents=True)
    (folder / f"{APP}.plist").write_bytes(plistlib.dumps({"AppleLanguages": ["ja"]}))
    assert iphone.language("SIM", APP) == "ja"


@pytest.mark.parametrize("before, back", [(["en-PH", "fil-PH"], ["write", "-g", "AppleLanguages", "-array", "en-PH", "fil-PH"]),
                                          ([], ["delete", "-g", "AppleLanguages"])])
def test_the_simulators_language_is_set_and_put_back_even_after_an_error(monkeypatch, before, back):
    ran = []
    monkeypatch.setattr(personas, "ios_languages", lambda _id: before)
    monkeypatch.setattr(personas, "_run", lambda command: ran.append(command) or "large")
    layla = personas.choose(["layla"])[0]
    with pytest.raises(ZeroDivisionError), personas.applied(SIMULATOR, layla, []) as notes:
        assert notes == [] and ran[-1][-5:] == ["write", "-g", "AppleLanguages", "-array", "ar"]
        raise ZeroDivisionError
    assert [c[5:] for c in ran if "defaults" in c][-1] == back


def test_a_stopped_driver_is_not_asked_as_another_may_have_its_port(driver, monkeypatch):
    monkeypatch.setattr(iphone, "_is_alive", lambda _process: False)
    iphone.items("SIM")
    assert not [url for url in driver[1] if ":1/" in url]


def test_a_driver_that_breaks_off_gives_no_answer(driver, monkeypatch):
    def broken(*_a, **_k):
        raise http.client.IncompleteRead(b"")
    monkeypatch.setattr(iphone, "_open", broken)
    assert iphone.items("SIM") is None


@pytest.mark.parametrize("everything, expected", [("{ AppleLocale = x; }", []), ("{ AppleLanguages = x; }", None), (None, None)])
def test_no_answer_about_the_language_is_not_taken_for_none_set(monkeypatch, everything, expected):
    monkeypatch.setattr(iphone, "simctl", lambda _id, *words: None if words[-1] == "AppleLanguages" else everything)
    assert iphone.languages("SIM") == expected


def actions(*pairs):
    screen = on_screen(item(TEXT, (20, 120, 200, 150), "Page"), *pairs)
    phone = type("Phone", (), {"start_label": "Start the app", "restart": lambda _s: None, "is_in_app": lambda _s: True, "has_crashed": lambda _s: False,
                               "act": lambda s, a: s.done.append(a.label), "close_keyboard": lambda _s: True})()
    phone.done = []
    Explorer(Exploration(APP), phone, lambda _l: ("s001", screen), lambda: screen, lambda _t: None).run()
    return phone.done


def test_text_that_may_hold_a_risky_link_is_left_alone_but_a_password_is_a_field():
    box = (20, 200, 380, 250)
    assert actions(item(52, box, "Delete my account here")) == []
    assert actions(item(52, box, "Your notes")) == ["Tap the field Your notes"]
    assert actions(item(50, box, "Password")) == ["Tap the field Password"]


def test_a_phone_number_is_left_alone():
    assert actions(item(BUTTON, (20, 200, 380, 250), "mobile, (020) 7946-0018")) == []
    assert actions(item(BUTTON, (20, 200, 380, 250), "Ticket 1234567")) == ["Tap Ticket 1234567"]


BACK = item(BUTTON, (16, 62, 60, 106), "Home", "BackButton")
BAR = item(21, (0, 62, 402, 116), rid="Teas")


@pytest.mark.parametrize("others, is_safe", [
    ([], True), ([item(21, (0, 60, 402, 110), rid="Filter")], False), ([item(7, (60, 300, 340, 500), "Sure?")], False),
    ([item(BUTTON, (0, 50, 402, 120), "Reset")], False),
])
def test_back_is_pressed_only_when_nothing_can_lie_over_it(others, is_safe):
    assert (_back_point(on_screen(BAR, BACK, *others)) is not None) is is_safe
