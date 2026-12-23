import json
import re

import pytest

from screenproof import cli, personas, report, screenmap, written
from screenproof.flows import load_flow
from screenproof.maestro import Device
from screenproof.personas import BUILT_IN, Persona, PersonaError, applied, choose, ios_text_size
from screenproof.review import apply_review
from screenproof.runner import Options, run

from .conftest import FakeMaestro, node, tree

PHONE = Device("emulator-1", "Pixel", "android")
SIMULATOR = Device("sim-1", "iPhone", "ios")
ALEX, MARGARET, SAM, JOAN, LAYLA, GRETA = BUILT_IN
EVERYDAY = [ALEX, MARGARET, SAM, JOAN]


class FakePhone:
    """Remembers its settings, and answers adb and simctl commands."""

    def __init__(self, refuse=None):
        self.font, self.night, self.size, self.density = "1.15", "auto", "", ""
        self.ios = {"content_size": "medium", "appearance": "dark"}
        self.refuse, self.commands = refuse, []

    def __call__(self, command):
        self.commands.append(command)
        if self.refuse and self.refuse in " ".join(command):
            raise PersonaError("The phone refused a setting: no")
        if command[0] == "xcrun":
            if len(command) == 6:
                self.ios[command[4]] = command[5]
            return self.ios[command[4]] + "\n"
        return self._android(command[4:])

    def _android(self, words):
        if words[:2] == ["settings", "get"]:
            return self.font + "\n"
        if words[0] == "settings":
            self.font = words[4] if words[1] == "put" else "null"
        elif words[0] == "cmd":
            self.night = words[3] if len(words) == 4 else self.night
            return f"Night mode: {self.night}\n"
        elif len(words) == 3:
            setattr(self, words[1], "" if words[2] == "reset" else words[2])
        else:
            override = getattr(self, words[1])
            return "Physical size: 1080x2424\n" + (f"Override {words[1]}: {override}\n" if override else "")
        return ""

    @property
    def state(self):
        return self.font, self.night, self.size, self.density, dict(self.ios)


@pytest.fixture
def phone(monkeypatch):
    fake = FakePhone()
    monkeypatch.setattr(personas, "_run", fake)
    monkeypatch.setattr(personas, "find_adb", lambda: "adb")
    monkeypatch.setattr("screenproof.runner.android_density", lambda _id: 2.625)
    return fake


@pytest.mark.parametrize("changes", [{}, {"font": "null"}, {"size": "720x1600", "density": "300", "night": "yes"}])
def test_android_settings_are_changed_then_put_back(phone, changes):
    for name, value in changes.items():
        setattr(phone, name, value)
    before = phone.state
    with applied(PHONE, MARGARET) as notes:
        assert (phone.font, phone.night, phone.size, phone.density) == ("1.3", "no", "720x1280", "320")
        assert notes == []
    assert phone.state == before


def test_settings_are_put_back_after_an_error(phone):
    before = phone.state
    with pytest.raises(KeyboardInterrupt), applied(PHONE, MARGARET):
        raise KeyboardInterrupt
    assert phone.state == before


def test_settings_are_put_back_when_the_phone_refuses_one_halfway(phone):
    before = phone.state
    phone.refuse = "font_scale 1.3"
    with pytest.raises(PersonaError, match="refused"), applied(PHONE, MARGARET):
        pass
    assert phone.state == before


def test_one_failure_to_put_back_does_not_stop_the_others_and_is_explained(phone):
    with pytest.raises(PersonaError, match="wm size reset"), applied(PHONE, MARGARET):
        phone.refuse = "wm size reset"
    assert (phone.font, phone.night, phone.density) == ("1.15", "auto", "")


def test_ios_settings_are_changed_then_put_back_and_the_screen_is_noted(phone):
    before = phone.state
    with applied(SIMULATOR, MARGARET) as notes:
        assert phone.ios == {"content_size": "extra-extra-extra-large", "appearance": "light"}
        assert "screen cannot be changed" in notes[0]
    assert phone.state == before


def test_a_simulator_without_these_settings_is_refused(phone):
    phone.ios["content_size"] = "unsupported"
    with pytest.raises(PersonaError, match="does not support"), applied(SIMULATOR, SAM):
        pass


def test_a_browser_cannot_be_a_persona_phone():
    with pytest.raises(PersonaError), applied(Device("chromium", "Chromium", "web"), ALEX):
        pass


@pytest.mark.parametrize("scale, name", [(1.0, "large"), (1.3, "extra-extra-extra-large"), (2.0, "accessibility-large")])
def test_ios_text_size_is_the_nearest(scale, name):
    assert ios_text_size(scale) == name


def test_a_command_that_fails_gives_a_clear_error():
    with pytest.raises(PersonaError, match="Could not change"):
        personas._run(["/no/such/program"])
    with pytest.raises(PersonaError, match="refused"):
        personas._run(["false"])


def test_choosing_personas(tmp_path):
    file = tmp_path / "people.yaml"
    file.write_text("- id: omar\n  text_size: 1.5\n  screen: [400, 800]\n- id: alex\n  theme: dark\n")
    assert choose([]) == []
    assert [p.id for p in choose(["sam", "alex", "sam"])] == ["sam", "alex"]
    assert choose(["all"]) == EVERYDAY, "personas with another language are asked for by name"
    assert choose([], file) == [Persona("omar", "Omar", "", 1.5, "light", (400, 800)), Persona("alex", "Alex", "", 1.0, "dark")]
    assert choose(["alex"], file)[0].theme == "dark", "your own persona replaces a built-in one"
    assert len(choose(["all"], file)) == len(EVERYDAY) + 1
    with pytest.raises(PersonaError, match="nobody"):
        choose(["nobody"])


@pytest.mark.parametrize("text", [
    "", "id: x", "- just text", "- id: Bad Name", "- id: all", "- name: No id", "- id: a\n- id: a", "- id: a\n  age: 70",
    "- id: a\n  text_size: 9", "- id: a\n  text_size: big", "- id: a\n  text_size: true", "- id: a\n  theme: blue",
    "- id: a\n  screen: small", "- id: a\n  screen: [1, 2]", "- id: a\n  screen: [400]", "- id: [", "- id: a\n  text_size: .nan",
])
def test_a_wrong_personas_file_is_refused(tmp_path, text):
    file = tmp_path / "people.yaml"
    file.write_text(text)
    with pytest.raises(PersonaError):
        choose([], file)


def _flow(folder, name, body, header="appId: demo"):
    path = folder / (re.sub(r"\W", "", name) + ".yaml")
    path.write_text(f"{header}\nname: {name}\n---\n{body}")
    return load_flow(path)


@pytest.fixture
def two_people(tmp_path, canvas, phone):
    """Alex sees a clean screen. Margaret sees the same words cut short, and both see a small button."""
    image, write = canvas
    clean, cut = image.copy(), image
    box = write(100, 300, "Confirm b...")
    small = node([500, 900, 560, 960], "Go", clickable=True)
    clean_tree = tree(node([100, 300, 400, 340], "Confirm booking"), small)
    cut_tree = tree(node(box, "Confirm booking"), node([500, 1000, 560, 1060], "Go", clickable=True))
    out = tmp_path / "out"
    out.mkdir()
    maestro = FakeMaestro([(clean_tree, clean), (cut_tree, cut)])
    results = run(maestro, [_flow(tmp_path, "Book <b>*now*</b>", "- launchApp\n")], PHONE, Options(out, {}, "Demo"),
                  lambda _t: None, [ALEX, MARGARET])
    return out, results


def test_each_persona_runs_every_test_and_keeps_their_own_screens(two_people):
    _, results = two_people
    assert [t["persona"] for t in results["tests"]] == ["alex", "margaret"]
    assert [s["persona"] for s in results["screens"]] == ["alex", "margaret"]
    assert [p["id"] for p in results["personas"]] == ["alex", "margaret"]


def test_a_fault_is_listed_once_with_everyone_who_met_it(two_people):
    _, results = two_people
    by_kind = {f["kind"]: f for f in results["findings"]}
    assert len(results["findings"]) == 2
    assert personas.seen_as(by_kind["cut-off"], results) == "Seen as Margaret. Not seen as Alex."
    assert personas.seen_as(by_kind["small-target"], results) == "Seen as Alex, Margaret."
    assert by_kind["small-target"]["seen_by"]["margaret"]["screen"] == "s002"


def test_two_faults_that_look_alike_stay_two(tmp_path, canvas, phone):
    image, _ = canvas
    one = tree(node([500, 900, 560, 960], "Go", clickable=True))
    two = tree(node([500, 900, 560, 960], "Go", clickable=True), node([100, 1500, 160, 1560], "Go", clickable=True))
    (tmp_path / "out").mkdir()
    results = run(FakeMaestro([(one, image), (two, image)]), [_flow(tmp_path, "a", "- launchApp\n")], PHONE,
                  Options(tmp_path / "out", {}, "Demo"), lambda _t: None, [ALEX, MARGARET])
    assert [sorted(f["seen_by"]) for f in results["findings"]] == [["alex", "margaret"], ["margaret"]]


def test_all_three_reports_are_built(two_people):
    out, results = two_people
    assert report.build(out, results, out / "r.pdf").read_bytes().startswith(b"%PDF")
    words = written.build(out, results, out / "r.md").read_text()
    page = screenmap.build(results, out / "map.html").read_text()
    assert "Completed 1 of 1 tests." in words and "Not seen as Alex" in words
    assert personas.STATE_WARNING in words
    assert "<b>" not in words.replace("\\<", ""), "text from a flow cannot add its own mark-up"
    assert "<b>" not in page and "&lt;b&gt;" in page
    assert "Alex" in page and "Margaret" in page
    for link in [*re.findall(r"\]\(([^)]+)\)", words), *re.findall(r'(?:src|href)="([^"]+)"', page)]:
        assert f'id="{link[1:]}"' in page if link.startswith("#") else (out / link).exists(), link
    assert len(set(ids := re.findall(r' id="([^"]+)"', page))) == len(ids)


def test_the_larger_view_of_a_screen_has_the_same_marks_as_the_small_one(two_people):
    out, results = two_people
    page = screenmap.build(results, out / "map.html").read_text()
    marked = [f for f in results["findings"] if f["box"]]
    assert marked
    for finding in marked:
        small = re.search(rf'<a class=shot[^>]* href="#{finding["screen"]}">(.*?)</a>', page).group(1)
        large = re.search(rf'<section class=full id="{finding["screen"]}">(.*?)</section>', page).group(1)
        marks = re.findall(r"<i .*?</i>", small)
        assert marks and marks == re.findall(r"<i .*?</i>", large)
        assert finding["title"] in large


def test_the_reports_still_build_from_results_made_before_personas(two_people):
    out, results = two_people
    old = {k: v for k, v in results.items() if k != "personas"}
    for key in ("tests", "screens", "findings"):
        old[key] = [{k: v for k, v in item.items() if k not in ("persona", "seen_by")} for item in old[key]]
    report.build(out, old, out / "r.pdf")
    assert "All tests" in written.build(out, old, out / "r.md").read_text()
    assert " found<" in screenmap.build(old, out / "map.html").read_text()


def test_a_reviewers_finding_belongs_to_the_persona_of_its_screen(two_people, tmp_path):
    review = tmp_path / "review.json"
    review.write_text(json.dumps({"add": [{"screen": "s002", "title": "Wrong date", "severity": "high"}]}))
    results = apply_review(two_people[1], review)
    assert personas.seen_as(results["findings"][-1], results) == "Seen as Margaret. Not seen as Alex."


def test_a_phone_that_refuses_a_persona_stops_the_run_but_keeps_earlier_results(tmp_path, canvas, phone):
    phone.refuse = "font_scale 1.3"
    (tmp_path / "out").mkdir()
    results = run(FakeMaestro([(tree(), canvas[0])]), [_flow(tmp_path, "a", "- launchApp\n")], PHONE,
                  Options(tmp_path / "out", {}, "Demo"), lambda _t: None, [ALEX, MARGARET, SAM])
    assert [t["ok"] for t in results["tests"]] == [True, False, False]
    assert "refused" in results["stopped"]
    screenmap.build(results, tmp_path / "map.html")
    assert "stopped early" in written.build(tmp_path, results, tmp_path / "r.md").read_text()


def test_web_flows_run_as_each_persona_too(tmp_path, canvas, phone, monkeypatch):
    monkeypatch.setattr("screenproof.browser.Browser.window_width", lambda _self: 1080)
    dressed = []
    monkeypatch.setattr("screenproof.web.Page.prepare", lambda _self, person, _site=None: dressed.append(person.id))
    flows = [_flow(tmp_path, "site", "- launchApp\n", "url: https://example.com"), _flow(tmp_path, "app", "- launchApp\n")]
    (tmp_path / "out").mkdir()
    results = run(FakeMaestro([(tree(), canvas[0])]), flows, PHONE, Options(tmp_path / "out", {}, "Demo"),
                  lambda _t: None, [ALEX, SAM])
    assert [(t["name"], t["persona"]) for t in results["tests"]] == [("site", "alex"), ("app", "alex"), ("site", "sam"), ("app", "sam")]
    assert dressed == ["alex", "sam"]
    assert "Web tests" not in written.build(tmp_path, results, tmp_path / "r.md").read_text()


def test_the_command_lists_personas(capsys):
    assert cli.main(["personas"]) == 0
    assert "margaret" in capsys.readouterr().out


def test_a_request_to_end_the_program_counts_as_stopping():
    with pytest.raises(KeyboardInterrupt):
        cli._interrupt()


class FakeLanguages:
    """The language settings of the apps on a phone, as adb gives them."""

    def __init__(self, monkeypatch, phone, now, answer="Locales for {} for user 0 are [{}]\n"):
        self.now, self.answer = now, answer
        monkeypatch.setattr(personas, "ask", lambda _id, *words: self.answer.format(words[-1], self.now) if self.answer else None)
        monkeypatch.setattr(personas, "_run", lambda command: self._set(command) if "locale" in command else phone(command))

    def _set(self, command):
        self.now = command[-1] if "--locales" in command else ""
        return ""


@pytest.mark.parametrize("before", ["", "en-GB"])
def test_the_language_is_set_for_the_app_kept_and_put_back(monkeypatch, phone, before):
    languages = FakeLanguages(monkeypatch, phone, before)
    with applied(PHONE, LAYLA, ["demo"]) as notes:
        assert (languages.now, notes) == ("ar", [])
        languages.now = ""  # as after clearState
        assert personas.keep_language(PHONE, LAYLA, ["demo"]) and languages.now == "ar"
        assert not personas.keep_language(PHONE, LAYLA, ["demo"]), "set only when it was lost"
    assert languages.now == before


def test_a_language_that_cannot_be_set_is_noted(monkeypatch, phone):
    FakeLanguages(monkeypatch, phone, "", answer=None)
    for device, apps, words in ((PHONE, ["demo"], "older than Android 13"), (PHONE, [], "app's id"), (SIMULATOR, ["demo"], "on an iPhone simulator")):
        with applied(device, GRETA, apps) as notes:
            assert words in notes[0]


@pytest.mark.parametrize("text", ["- id: a\n  language: Arabic!", "- id: a\n  language: 5"])
def test_a_wrong_language_is_refused(tmp_path, text):
    file = tmp_path / "people.yaml"
    file.write_text(text)
    with pytest.raises(PersonaError, match="language"):
        choose([], file)
