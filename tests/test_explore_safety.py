"""Each of these was a way for the explorer to do harm or to keep what it should not."""

import json

import pytest

from screenproof import android, report
from screenproof.explore import Exploration, Explorer
from screenproof.flows import _app_id
from screenproof.runner import Options, run
from screenproof.screen import parse

from .conftest import node, tree
from .test_explore import APP, PHONE, SHOP, FakeApp, explore_app

SIZE = (1080, 1920)


class StillPhone:
    """A phone that shows one screen and notes where it is tapped."""

    app, start_label, elsewhere = APP, "Start the app", "another app"

    def __init__(self):
        self.acts = []

    def restart(self):
        pass

    def act(self, action):
        self.acts.append(action)

    def back(self):
        pass

    def is_in_app(self):
        return True

    def has_crashed(self):
        return False


def explorer_on(*nodes, plan=None):
    screen = parse(tree(node([50, 60, 900, 120], "A page of the shop"), *nodes), False, SIZE)
    phone = StillPhone()
    explorer = Explorer(plan or Exploration(APP), phone, lambda _label: ("s001", screen), lambda: screen, lambda _t: None)
    explorer.run()
    return explorer, [a.label for a in phone.acts if a.kind == "tap"], phone


def button(box, words="", **extra):
    return node(box, words, clickable=True, **extra)


@pytest.mark.parametrize("risky", [
    button([50, 200, 900, 320], "Pay £49", a11y="Continue"),
    button([50, 200, 900, 320], "", c=[node([60, 210, 400, 300], "Continue"), node([410, 210, 800, 300], "Pay £49")]),
    button([50, 200, 900, 320], "Continue", rid="demo.shop:id/deleteAccount"),
    button([50, 200, 900, 320], "A long and harmless name " * 4 + "Pay £49"),
])
def test_every_word_on_a_button_is_read(risky):
    assert explorer_on(risky)[1] == []


def test_a_harmless_button_is_tapped_so_the_tests_above_mean_something():
    assert explorer_on(button([50, 200, 900, 320], "Continue", rid="demo.shop:id/next"))[1] == ["Tap Continue"]


def test_a_row_is_not_tapped_where_another_button_lies_over_it():
    _, taps, phone = explorer_on(button([0, 200, 1000, 320], "View trip"), button([300, 200, 700, 320], "Delete"))
    assert taps == ["Tap View trip"]
    x, _y = phone.acts[0].point
    assert not 300 <= x <= 700


def test_a_row_wholly_under_another_button_is_left_and_counted():
    explorer, taps, _ = explorer_on(button([0, 200, 1000, 320], "View trip"), button([0, 190, 1000, 330], "Delete"))
    assert taps == [] and len(explorer.covered) == 1 and list(explorer.left_alone) == ["Delete"]


@pytest.mark.parametrize("name", ["Top up", "Add funds", "Upgrade", "Sofortkauf", "Verwijderen", "删除", "Удалить"])
def test_more_risky_names_are_known_or_refused(name):
    assert Exploration(APP).leaves_alone(name)


def test_a_phone_in_an_unknown_language_is_not_explored(tmp_path, monkeypatch):
    app = FakeApp(SHOP)
    monkeypatch.setattr("screenproof.runner.android_language", lambda _id, _app: "zh-CN")
    _, results = explore_app(app, tmp_path, monkeypatch)
    assert app.tapped == [] and "zh-CN" in results["stopped"]


def test_a_picture_is_not_kept_if_another_app_opened_late(tmp_path, monkeypatch):
    app = FakeApp({"home": [("Chat", "chat")], "chat": [("Private chat with Sam", None)]})
    answers = iter([True] * 200)
    out = tmp_path / "out"
    out.mkdir()
    checks = []

    def front(_id):
        next(answers)
        if app.stack[-1] == "chat":
            checks.append(1)
            return APP if len(checks) == 1 else "com.chat"  # still ours just after the tap, but not after the picture
        return APP

    monkeypatch.setattr(android, "app_in_front", front)
    monkeypatch.setattr(android, "crashes", lambda _id, _app: 0)
    monkeypatch.setattr("screenproof.runner.android_density", lambda _id: 2.625)
    results = run(app, [Exploration(APP)], PHONE, Options(out, {}, "Shop"), lambda _t: None, ())
    assert len(checks) >= 2
    assert "Sam" not in json.dumps(results) and len(list((out / "screens").glob("*.png"))) == 1


def test_a_field_with_no_keyboard_does_not_lead_off_the_page(tmp_path, monkeypatch):
    app = FakeApp({"home": [("Form", "form"), ("Next", "wrong")], "form": [("Email", "field"), ("Next", "right")],
                   "wrong": [], "right": []})
    tap = app._tap

    def tap_without_keyboard(y):
        tap(y)
        app.keyboard = False

    app._tap = tap_without_keyboard
    backs = []
    act = app.run

    def acting(device, text, env):
        if "back" in text:
            backs.append(app.stack[-1])
        return act(device, text, env)

    app.run = acting
    explore_app(app, tmp_path, monkeypatch)
    after_field = app.tapped[app.tapped.index("Email") + 1]
    assert after_field == "Next" and "right" in backs, "the form's own Next was tapped, not the one on the home page"


def test_an_unanswered_question_does_not_invent_a_crash(tmp_path, monkeypatch):
    answers = iter([3, None, 3, None])
    app = FakeApp({"home": [("Teas", "teas"), ("Help", "help")], "teas": [], "help": []})
    monkeypatch.setattr(FakeApp, "crashes", property(lambda _s: next(answers, 3), lambda _s, _v: None), raising=False)
    _, results = explore_app(app, tmp_path, monkeypatch)
    assert not [f for f in results["findings"] if f["kind"] == "crash"]


def test_native_crashes_are_counted(monkeypatch):
    monkeypatch.setattr(android, "ask", lambda *_a: "pid: 1, tid: 1, name: x  >>> demo.shop <<<\n>>> demo.shop.other <<<")
    assert android.crashes("x", APP) == 1


@pytest.mark.parametrize("own, phone, expected", [
    ("Locales for a for user 0 are [ar]", "en-GB", "ar"), ("Locales for a for user 0 are []", "nl-NL,en-GB", "nl-NL"),
    (None, "null", "en-US"),
])
def test_the_language_in_use_is_read(monkeypatch, own, phone, expected):
    monkeypatch.setattr(android, "ask", lambda _id, *words: {"cmd": own, "settings": phone, "getprop": "en-US\n"}[words[0]])
    assert android.language("x", APP) == expected


@pytest.mark.parametrize("app", ["com.x; reboot", "com.x $(id)", "${APP}", "x"])
def test_only_a_real_app_id_is_used(app):
    assert _app_id({"appId": app}) is None


def test_arabic_is_joined_and_ordered_in_the_pdf(tmp_path, monkeypatch):
    app = FakeApp({"home": [("حذف الحساب", None)]})
    out, results = explore_app(app, tmp_path, monkeypatch)
    pdfs = []
    output = report.FPDF.output
    monkeypatch.setattr(report.FPDF, "output", lambda self, *a, **k: (pdfs.append(self), output(self, *a, **k))[1])
    report.build(out, results, out / "r.pdf")
    assert pdfs[0].text_shaping and "حذف الحساب" in results["tests"][0]["explored"]["left_alone"]


def test_ticked_and_selected_make_another_screen():
    screens = [parse(tree(node([0, 0, 90, 90], "News", checked=ticked)), False, SIZE) for ticked in (False, True)]
    assert screens[0].elements != screens[1].elements
