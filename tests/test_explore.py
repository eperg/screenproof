import re

import pytest
from PIL import Image

from screenproof import android, cli, explore, report, screenmap, written
from screenproof.explore import Exploration, ExploreError
from screenproof.maestro import Device, MaestroError, StepOutcome
from screenproof.runner import Options, run

from .conftest import node, png, tree

PHONE = Device("emulator-1", "Pixel", "android")
APP = "demo.shop"
PICTURE = png(Image.new("RGB", (540, 960), "white"))  # half the size of the phone, as Maestro shrinks its pictures


class FakeApp:
    """A phone with a small app: each page is a list of (words, where the button leads). It taps what is at the point."""

    def __init__(self, pages, start="home"):
        self.pages, self.first = pages, start
        self.stack, self.outside, self.crashes, self.tapped, self.keyboard = [start], False, 0, [], False
        self.pid = 0

    def _items(self):
        return self.pages[self.stack[-1]]

    def inspect(self, _device):
        title = node([50, 100, 900, 160], f"Page {self.stack[-1]}")
        buttons = [node([50, 200 + 150 * n, 900, 320 + 150 * n], words, clickable=True, focused=self.keyboard and lead == "field",
                        cls="android.widget.EditText" if lead == "field" else "android.widget.Button")
                   for n, (words, lead) in enumerate(self._items())]
        return tree(title, *buttons)

    def screenshot(self, _device):
        return PICTURE

    def run(self, _device, yaml_text, _env):
        if "launchApp" in yaml_text:
            self.stack, self.outside, self.keyboard = [self.first], False, False
        elif "back" in yaml_text:
            if self.outside or self.keyboard:
                self.outside = self.keyboard = False
            else:
                self.stack = self.stack[:-1] or [self.first]
        elif point := re.search(r'point: "(\d+),(\d+)"', yaml_text):
            self._tap(int(point[2]))
        return StepOutcome(True, "")

    def _tap(self, y):
        for number, (words, lead) in enumerate(self._items()):
            if 200 + 150 * number <= y <= 320 + 150 * number:
                self.tapped.append(words)
                if lead == "crash":
                    self.crashes += 1
                    self.outside = True
                elif lead == "browser":
                    self.outside = True
                elif lead == "field":
                    self.keyboard = True
                elif lead:
                    self.stack = [*self.stack, lead]


def explore_app(app, tmp_path, monkeypatch, plan=None, personas=()):
    monkeypatch.setattr(android, "app_in_front", lambda _id: "com.browser" if app.outside else APP)
    monkeypatch.setattr(android, "crashes", lambda _id, _app: app.crashes)
    monkeypatch.setattr("screenproof.runner.android_density", lambda _id: 2.625)
    monkeypatch.setattr("screenproof.runner.keyboard_top", lambda _id: 900.0 if app.keyboard else None)
    out = tmp_path / "out"
    out.mkdir()
    return out, run(app, [plan or Exploration(APP)], PHONE, Options(out, {}, "Shop"), lambda _t: None, personas)


SHOP = {
    "home": [("Teas", "teas"), ("Account", "account"), ("Our website", "browser")],
    "teas": [("Green tea", "green"), ("Buy now", "bought")],
    "green": [("Reviews", "reviews")],
    "reviews": [("Send review", "sent")],
    "account": [("Delete account", "gone"), ("Help", "help"), ("", "unknown")],
    "help": [],
}


def pages_seen(results):
    names = {s["id"]: s["texts"][0]["text"] for s in results["screens"]}
    return {names[s["screen"]].removeprefix("Page ") for s in results["tests"][0]["steps"] if s["screen"]}


def test_it_opens_every_page_and_leaves_risky_and_unnamed_buttons_alone(tmp_path, monkeypatch):
    app = FakeApp(SHOP)
    _, results = explore_app(app, tmp_path, monkeypatch)
    test = results["tests"][0]
    assert pages_seen(results) == {"home", "teas", "green", "reviews", "account", "help"}
    assert sorted(app.tapped) == ["Account", "Green tea", "Help", "Our website", "Reviews", "Teas"]
    assert test["ok"] and test["explored"]["why_it_ended"].startswith("Every button")
    assert set(test["explored"]["left_alone"]) == {"Buy now", "Send review", "Delete account"}
    assert test["explored"]["unnamed"] == 1
    assert test["explored"]["opened_other_apps"] == ["Tap Our website"]


def test_screens_of_another_app_are_never_kept(tmp_path, monkeypatch):
    app = FakeApp({"home": [("Our website", "browser")]})
    _, results = explore_app(app, tmp_path, monkeypatch)
    assert len(results["screens"]) == 1


def test_a_crash_is_a_finding_and_the_rest_is_still_explored(tmp_path, monkeypatch):
    app = FakeApp({"home": [("Gifts", "crash"), ("Help", "help")], "help": []})
    _, results = explore_app(app, tmp_path, monkeypatch)
    assert [(f["kind"], f["text"], f["severity"]) for f in results["findings"] if f["kind"] == "crash"] == [("crash", "Tap Gifts", "high")]
    assert not results["tests"][0]["ok"] and results["stopped"] is None
    assert "help" in pages_seen(results)
    assert app.tapped.count("Gifts") == 1


def test_a_field_is_tapped_once_and_the_keyboard_is_closed_again(tmp_path, monkeypatch):
    app = FakeApp({"home": [("Email", "field"), ("Help", "help")], "help": []})
    _, results = explore_app(app, tmp_path, monkeypatch)
    assert app.tapped.count("Email") == 1 and "help" in pages_seen(results)
    assert not [f for f in results["findings"] if f["kind"] == "keyboard-covers"], "the field is above the keyboard"


@pytest.mark.parametrize("plan, words", [(Exploration(APP, max_screens=2), "limit of 2 screens"), (Exploration(APP, minutes=0), "time limit")])
def test_it_stops_at_its_limits(tmp_path, monkeypatch, plan, words):
    _, results = explore_app(FakeApp(SHOP), tmp_path, monkeypatch, plan)
    assert words in results["tests"][0]["explored"]["why_it_ended"]


def test_nothing_is_tapped_if_the_button_has_gone(tmp_path, monkeypatch):
    app = FakeApp({"home": [("Teas", "teas")], "teas": [("Buy now", None)]})
    look = app.inspect
    calls = []

    def changing(device):
        calls.append(1)
        app.pages = {"home": [("Delete account", None)], "teas": []} if len(calls) > 2 else app.pages
        return look(device)

    app.inspect = changing
    explore_app(app, tmp_path, monkeypatch)
    assert app.tapped == []


def test_an_app_that_does_not_open_stops_the_run(tmp_path, monkeypatch):
    app = FakeApp({"home": []})
    app.run = lambda *_a: StepOutcome(False, "no such app")
    app.outside = True
    _, results = explore_app(app, tmp_path, monkeypatch)
    assert "did not open" in results["stopped"] and not results["tests"][0]["ok"]


def test_the_reports_say_what_was_not_tried(tmp_path, monkeypatch):
    out, results = explore_app(FakeApp(SHOP), tmp_path, monkeypatch)
    assert report.build(out, results, out / "r.pdf").read_bytes().startswith(b"%PDF")
    words = written.build(out, results, out / "r.md").read_text()
    assert "Not tapped, because of what they may do" in words and "Delete account" in words
    page = screenmap.build(results, out / "map.html").read_text()
    assert page.count("<img") == len(results["screens"])


@pytest.mark.parametrize("name", [
    "Delete account", "PAY NOW", "Confirm booking", "Sign out", "Konto löschen", "Jetzt bezahlen", "حذف الحساب", "ادفع الآن",
    "Supprimer", "Cerrar sesión", "Finalizar e pagar", "Book tea tasting", "OK", "Yes, please", "Save",
])
def test_risky_buttons_are_known_in_several_languages(name):
    assert Exploration(APP).leaves_alone(name)


@pytest.mark.parametrize("name", ["My account", "Settings", "Help", "Repayments", "Notebook", "Mein Profil", "حسابي", "Einstellungen", "January", "Documents", "Download", "Similar teas", "Done"])
def test_ordinary_buttons_are_not_avoided(name):
    assert not Exploration(APP).leaves_alone(name)


def test_words_can_be_added_and_names_allowed():
    plan = Exploration(APP, avoid=("launch",), allow=("My orders", "Order history"))
    assert plan.leaves_alone("Launch rocket")
    assert not plan.leaves_alone("order history")
    assert plan.leaves_alone("Order now")


def test_a_language_with_no_known_words_is_refused_unless_they_are_given():
    with pytest.raises(ExploreError, match="ja"):
        Exploration(APP).check_languages([None, "de", "ja"])
    with pytest.raises(ExploreError, match="--avoid-covers ja"):
        Exploration(APP, avoid=("削除",)).check_languages(["ja"])
    Exploration(APP, avoid=("削除",), covers=("ja",)).check_languages(["ja-JP"])
    Exploration(APP).check_languages(["pt-BR", None])


@pytest.mark.parametrize("words, message", [
    (["explore", APP], "--test-system"),
    (["explore", "shop", "--test-system"], "not an Android app id"),
    (["explore", APP, "--test-system", "--platform", "ios"], "Android only"),
])
def test_the_command_refuses_what_is_unsafe_or_impossible(words, message, capsys):
    assert cli.main(words) == 2
    assert message in capsys.readouterr().err


@pytest.mark.parametrize("value", ["0", "-1", "nan", "5000"])
def test_limits_must_make_sense(value):
    with pytest.raises(SystemExit):
        cli.main(["explore", APP, "--test-system", "--minutes", value])


def test_reading_facts_from_a_phone(monkeypatch):
    answers = {
        "input_method": "mInputShown=true", "InputMethod": "touchable region=SkRegion((0,1541,1080,2424))",
        "window": "  mCurrentFocus=Window{2f u0 demo.shop/demo.shop.Main}", "density": "Physical density: 420\nOverride density: 320",
        "-d": "Process: demo.shop, PID: 1\nProcess: demo.shop.other, PID: 2\nProcess: demo.shop, PID: 3",
    }
    monkeypatch.setattr(android, "ask", lambda _id, *words: answers[words[-1]])
    assert android.keyboard_top("x") == 1541
    assert android.app_in_front("x") == "demo.shop"
    assert android.density("x") == 2
    assert android.crashes("x", "demo.shop") == 2
    monkeypatch.setattr(android, "ask", lambda *_a: None)
    assert (android.keyboard_top("x"), android.app_in_front("x"), android.density("x"), android.crashes("x", "a.b")) == (None,) * 4


@pytest.mark.parametrize("focus, app", [
    ("Window{1 u0 demo.shop/demo.shop.Main}", "demo.shop"), ("Window{1 u0 PopupWindow:d51d}", "demo.shop"), ("null", "demo.shop"),
    ("Window{1 u0 com.android.permissioncontroller/x.Grant}", "com.android.permissioncontroller"),
    ("Window{1 u0 Application Error: demo.shop}", "Application Error: demo.shop"), ("Window{1 u0 NotificationShade}", "NotificationShade"),
])
def test_a_menu_belongs_to_the_app_under_it_and_nothing_else_does(monkeypatch, focus, app):
    text = f"mCurrentFocus={focus}\nmFocusedApp=ActivityRecord{{15 u0 demo.shop/demo.shop.Main t78}}"
    monkeypatch.setattr(android, "ask", lambda *_a: text)
    assert android.app_in_front("x") == app


def test_adb_that_is_missing_or_fails_gives_no_answer(monkeypatch):
    monkeypatch.setattr(android, "find_adb", lambda: None)
    assert android.ask("x", "wm") is None
    monkeypatch.setattr(android, "find_adb", lambda: "false")
    assert android.ask("x", "wm") is None


def test_the_phone_says_when_an_app_will_not_start(monkeypatch):
    monkeypatch.setattr(android, "crashes", lambda *_a: 0)
    monkeypatch.setattr(android, "app_in_front", lambda _id: "launcher")
    with pytest.raises(MaestroError):
        explore.Phone(FakeApp(SHOP), "x", APP).restart()
