import json

import pytest
from PIL import Image

from screenproof import annotate, cli, followup, followup_pdf
from screenproof.review import ReviewError, apply_review, load_results

BOX = [20, 100, 200, 140]
JOAN = {"id": "joan", "name": "Joan", "about": "", "settings": "text size 2", "notes": [], "language": "", "text_size": 2}


def fault(key, on, text="Confirm booking", kind="cut-off", severity="medium", also_on=(), box=BOX, title="Text is cut short"):
    return {"id": key, "kind": kind, "title": title, "severity": severity, "text": text, "detail": "", "screen": on,
            "box": box, "also_on": list(also_on), "seen_by": {}, "source": "check"}


def run_of(parent, name, steps, findings=(), day=1, size=(360, 640), words=("Confirm booking",), review=None, persona=None, **extra):
    """steps: the label of each step -> whether it worked. Every step has its own screen: s1, s2 and so on."""
    folder = parent / name
    (folder / "screens").mkdir(parents=True)
    screens = []
    for number, label in enumerate(steps, 1):
        Image.new("RGB", size, "white").save(folder / f"screens/s{number}.png")
        screens.append({"id": f"s{number}", "file": f"screens/s{number}.png", "test": "Book", "step": label, "persona": persona,
                        "platform": "android", "width": size[0], "height": size[1], "density": 1.0,
                        "texts": [{"text": w, "box": [20, 100 + 80 * n, 200, 140 + 80 * n]} for n, w in enumerate(words)]})
    ok = all(steps.values())
    test = {"name": "Book", "file": "book.yaml", "device": "Pixel", "ok": ok, "failure": None if ok else "Not visible", "seconds": 3,
            "steps": [{"label": label, "ok": fine, "screen": f"s{n}"} for n, (label, fine) in enumerate(steps.items(), 1)],
            "steps_total": len(steps), "checked_every_step": True, "persona": persona}
    results = {"tool": "ScreenProof 1", "app": "Shop", "date": f"2026-12-{day:02d}T10:00:00+00:00", "devices": ["Pixel"], "stopped": None,
               "personas": [], "value_notes": [], "tests": [test], "screens": screens, "findings": list(findings), **extra}
    (folder / "results.json").write_text(json.dumps(results))
    if review is not None:
        (folder / "review.json").write_text(json.dumps(review))
    return folder


STEPS = {"launch": True, "tap": True}


def rows(new, old, review=None):
    results = load_results(new)
    if review is not None:
        (new / "given.json").write_text(json.dumps(review))
        results = apply_review(results, new / "given.json")
    return followup.compare(new, results, old).rows


def statuses(new, old, review=None):
    return [r.status for r in rows(new, old, review)]


def test_a_fault_is_still_there_gone_or_new(tmp_path):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1"), fault("f2", "s2", "Pay now")], words=("Confirm booking", "Pay now", "Cancel"))
    new = run_of(tmp_path, "new", STEPS, [fault("f1", "s1", "Pay now"), fault("f2", "s2", "Cancel")], day=2, words=("Confirm booking", "Pay now", "Cancel"))
    found = {r.problem: r.status for r in rows(new, old)}
    assert found == {"Text is cut short: “Pay now”": "still", "Text is cut short: “Cancel”": "new",
                     "Text is cut short: “Confirm booking”": "not-seen"}
    assert json.loads((new / "follow-up.json").read_text())["issues"][0]["id"] == "f2", "the id in the earlier run"


@pytest.mark.parametrize("change", [
    {"steps": {"launch": True}},
    {"steps": {"launch": True, "tap": False}},
    {"size": (400, 640)},
])
def test_a_screen_that_was_not_reached_in_the_same_way_is_not_checked(tmp_path, change):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s2")])
    assert statuses(run_of(tmp_path, "new", **{"steps": STEPS, "day": 2, **change}), old) == ["not-checked"]


def test_a_fault_on_two_screens_is_gone_only_if_both_were_reached(tmp_path):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1", also_on=["s2"])])
    assert statuses(run_of(tmp_path, "half", {"launch": True}, day=2), old) == ["not-checked"]
    assert statuses(run_of(tmp_path, "both", STEPS, day=2), old) == ["not-seen"]


def test_a_persona_with_other_settings_is_not_compared(tmp_path):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1")], persona="joan", personas=[JOAN])
    same = run_of(tmp_path, "same", STEPS, day=2, persona="joan", personas=[JOAN])
    other = run_of(tmp_path, "other", STEPS, day=2, persona="joan", personas=[{**JOAN, "settings": "text size 1"}])
    assert statuses(same, old) == ["not-seen"]
    assert statuses(other, old) == ["not-checked"]


def test_a_fault_whose_words_are_gone_needs_a_look(tmp_path):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1")])
    assert statuses(run_of(tmp_path, "new", STEPS, day=2, words=("Book",)), old) == ["look"]


def test_a_fault_only_a_reviewer_could_see_is_never_called_gone(tmp_path):
    review = {"add": [{"screen": "s1", "title": "Wrong date", "severity": "high"}]}
    old = run_of(tmp_path, "old", STEPS, review=review)
    new = run_of(tmp_path, "new", STEPS, day=2)
    assert statuses(new, old) == ["look"]
    assert statuses(new, old, {"add": [{"screen": "s2", "title": "wrong date", "severity": "high"}]}) == ["still"]


@pytest.mark.parametrize("extra, expected", [
    ({}, "not-checked"),
    ({"values": ["Balance"]}, "not-seen"),
    ({"values": ["Balance"], "value_notes": ['The value "Balance" was not on any screen, so it was not checked.']}, "not-checked"),
])
def test_values_are_gone_only_if_they_were_compared_again(tmp_path, extra, expected):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1", "Balance", "values-differ", "high")])
    assert statuses(run_of(tmp_path, "new", STEPS, day=2, **extra), old) == [expected]


@pytest.mark.parametrize("kind, together", [("fixed-text", "look"), ("untranslated", "not-seen")])
def test_a_fault_found_by_comparing_personas_is_judged_with_care(tmp_path, kind, together):
    alex = {**JOAN, "id": "alex", "name": "Alex"}
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1", kind=kind)], persona="joan", personas=[alex, JOAN])
    assert statuses(run_of(tmp_path, "one", STEPS, day=2, persona="joan", personas=[JOAN]), old) == [together if kind == "fixed-text" else "not-checked"]
    assert statuses(run_of(tmp_path, "all", STEPS, day=2, persona="joan", personas=[alex, JOAN]), old) == [together]


@pytest.mark.parametrize("kind, steps, expected", [
    ("crash", STEPS, "not-seen"), ("crash", {"launch": True, "tap": False}, "not-checked"), ("crash", {"launch": True}, "not-checked"),
    ("broken-page", STEPS, "not-seen"), ("broken-page", {"launch": True}, "not-checked"),
])
def test_a_crash_or_an_empty_page_is_gone_only_if_the_same_step_worked(tmp_path, kind, steps, expected):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1", "tap", kind, "high", box=None)])
    assert statuses(run_of(tmp_path, "new", steps, day=2), old) == [expected]


def test_buttons_with_no_name_are_counted_one_for_one(tmp_path):
    nameless = [fault(f"f{n}", "s1", "", "no-name") for n in range(3)]
    old = run_of(tmp_path, "old", STEPS, nameless[:1])
    assert statuses(run_of(tmp_path, "new", STEPS, nameless, day=2), old) == ["still", "new", "new"]
    fewer = run_of(tmp_path, "fewer", STEPS, nameless[:1], day=3)
    assert statuses(fewer, tmp_path / "new") == ["still", "not-seen", "not-seen"]


def test_false_alarms_are_left_out_or_named(tmp_path):
    dismiss = {"dismiss": [{"id": "f1", "reason": "Under a bar"}]}
    faults = [fault("f1", "s1")]
    reviewed = run_of(tmp_path, "reviewed", STEPS, review=dismiss, findings=faults)
    plain = run_of(tmp_path, "plain", STEPS, findings=faults)
    new = run_of(tmp_path, "new", STEPS, findings=faults, day=2)
    assert statuses(new, reviewed, dismiss) == [], "it was dismissed both times"
    row, = rows(new, plain, dismiss)
    assert (row.status, row.now) == ("false-alarm", "Under a bar"), "not presented as gone"


def test_smaller_points_are_only_counted(tmp_path):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1", kind="small-target", severity="low")])
    new = run_of(tmp_path, "new", STEPS, day=2)
    found = followup.compare(new, load_results(new), old)
    assert found.rows == [] and found.small == {"not-seen": 1}


def test_failed_and_missing_tests_are_told_apart(tmp_path):
    old = run_of(tmp_path, "old", {"launch": True, "tap": False}, [fault("f1", "s2", kind="failed-step", severity="high")])
    new = run_of(tmp_path, "new", STEPS, day=2)
    found = followup.compare(new, load_results(new), old)
    assert [(t.before, t.now) for t in found.tests] == [("Failed", "Passed")]
    assert found.rows == [], "a failed step belongs to the table of tests"
    path = new / "results.json"
    results = json.loads(path.read_text())
    path.write_text(json.dumps({**results, "tests": [{**results["tests"][0], "name": "Other"}]}))
    found = followup.compare(new, load_results(new), old)
    assert [(t.name, t.before, t.now) for t in found.tests] == [("Other", "Not run", "Passed"), ("Book", "Failed", "Not run")]


def test_a_reviewer_can_settle_and_add_rows(tmp_path):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1")])
    new = run_of(tmp_path, "new", STEPS, day=2)
    review = {"follow_up": {
        "tests": [{"test": "Book", "tested": "Paying", "note": "Quicker"}],
        "issues": [{"id": "f1", "status": "fixed", "now": "The full words show"},
                   {"title": "Car screen", "status": "fixed", "before": "Hidden", "now": "Shown", "pictures": {"before": "s1", "now": {"screen": "s2", "box": BOX}}}]}}
    first, second = rows(new, old, review)
    assert (first.status, first.now, first.before) == ("fixed", "The full words show", "On 1 screen")
    assert second.problem == "Car screen" and second.now_shot.box == BOX


@pytest.mark.parametrize("given, message", [
    ([], "must be an object"),
    ({"extra": []}, "must be an object"),
    ({"issues": ["f1"]}, "list of objects"),
    ({"issues": [{"id": ["f1"]}]}, "text in quotes"),
    ({"tests": [{"test": ["Book"]}]}, "text in quotes"),
    ({"tests": [{"test": "Nothing"}]}, "no test called"),
    ({"issues": [{"id": "f9", "status": "fixed", "now": "x"}]}, "no fault f9"),
    ({"issues": [{"id": "f1", "status": "gone"}]}, "must be one of"),
    ({"issues": [{"id": "f1", "status": "fixed"}]}, "needs 'now'"),
    ({"issues": [{"id": "f2", "status": "fixed", "now": "x"}]}, "cannot be fixed"),
    ({"issues": [{"title": "x", "status": "still"}]}, "without an 'id'"),
    ({"issues": [{"id": "f1", "pictures": ["s1"]}]}, "'pictures' must"),
    ({"issues": [{"id": "f1", "pictures": {"now": "s9"}}]}, "no screen s9"),
    ({"issues": [{"id": "f1", "pictures": {"now": {"screen": "s1", "box": [0, 0, 9999, 1]}}}]}, "'box' must"),
])
def test_a_wrong_follow_up_is_refused(tmp_path, given, message):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1"), fault("f2", "s2", "Pay")])
    new = run_of(tmp_path, "new", STEPS, [fault("f7", "s2", "Pay")], day=2)
    with pytest.raises(ReviewError, match=message):
        rows(new, old, {"follow_up": given})


def test_the_runs_must_be_two_and_in_order(tmp_path, capsys):
    old, new = run_of(tmp_path, "old", STEPS), run_of(tmp_path, "new", STEPS, day=2)
    assert cli.main(["report", str(new), "--since", str(new)]) == 2
    assert cli.main(["report", str(old), "--since", str(new)]) == 2
    assert "not earlier" in capsys.readouterr().err
    assert not (old / "report.pdf").exists(), "nothing is written when the runs cannot be compared"


def test_other_versions_and_devices_are_pointed_out(tmp_path):
    old = run_of(tmp_path, "old", STEPS, tool="ScreenProof 0", devices=["iPhone"], app="Store")
    new = run_of(tmp_path, "new", STEPS, day=2, stopped="Phone lost.")
    assert len(followup.compare(new, load_results(new), old).notes) == 4


def test_the_command_writes_the_follow_up_and_leaves_the_earlier_run_alone(tmp_path, capsys):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1"), fault("f2", "s1", "Pay")], words=("Confirm booking", "Pay"))
    new = run_of(tmp_path, "new", STEPS, [fault("f1", "s1", "Pay", box=[20, 180, 200, 220])], day=2, words=("Confirm booking", "Pay"))
    before = {p: p.read_bytes() for p in old.rglob("*") if p.is_file()}
    review = new / "review.json"
    review.write_text(json.dumps({"reviewer": "Sam", "summary": ["One is fixed.", "One is not."], "also_checked": ["A real phone"],
                                  "next_steps": ["Release it"], "not_tested": ["Refunds"]}))
    assert cli.main(["report", str(new), "--since", str(old), "--review", str(review)]) == 0
    assert "follow-up.pdf" in capsys.readouterr().out
    assert (new / "follow-up.pdf").read_bytes().startswith(b"%PDF") and (new / "report.pdf").exists()
    assert {p: p.read_bytes() for p in old.rglob("*") if p.is_file()} == before
    colours = {c for _, c in Image.open(new / "compared/01-s1-s1-now.png").getcolors(1_000_000)}
    assert {annotate.RED, annotate.GREEN} <= colours, "the one still there in red, and where the other was in green"
    words = (new / "report.md").read_text()
    assert "One is fixed.\n\nOne is not." in words


@pytest.mark.parametrize("size", [(360, 640), (1200, 700)])
def test_many_faults_long_words_and_missing_pictures_still_make_a_pdf(tmp_path, size):
    steps = {f"step {n}": True for n in range(15)}
    faults = [fault(f"f{n}", f"s{n + 1}", f"{'Long name ' * 12}{n}") for n in range(15)]
    old, new = run_of(tmp_path, "old", steps, faults, size=size), run_of(tmp_path, "new", steps, faults, day=2, size=size)
    (old / "screens/s1.png").unlink()
    results = {**load_results(new), "summary": "word " * 2000}
    found = followup.compare(new, results, old)
    assert len(followup_pdf.pairs(found, results)) == 15
    assert followup_pdf.build(new, results, found, new / "f.pdf").stat().st_size > 10_000


def test_two_runs_with_no_faults_on_the_same_day(tmp_path):
    old = run_of(tmp_path, "old", STEPS)
    new = run_of(tmp_path, "new", STEPS, date="2026-12-01T15:00:00+00:00")
    assert cli.main(["report", str(new), "--since", str(old)]) == 0


@pytest.mark.parametrize("size, expected", [((360, 640), [(1, 2)]), ((1200, 700), [(1,), (2,)])])
def test_faults_share_a_picture_on_a_phone_but_not_on_a_wide_screen(tmp_path, size, expected):
    faults = [fault("f1", "s1"), fault("f2", "s1", "Pay")]
    old, new = run_of(tmp_path, "old", STEPS, faults, size=size), run_of(tmp_path, "new", STEPS, faults, day=2, size=size)
    results = load_results(new)
    assert [p.numbers for p in followup_pdf.pairs(followup.compare(new, results, old), results)] == expected


def edit(folder, change):
    path = folder / "results.json"
    path.write_text(json.dumps(change(json.loads(path.read_text()))))
    return folder


def test_the_same_step_in_another_test_does_not_clear_a_crash(tmp_path):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1", "tap", "crash", "high", box=None)])
    new = run_of(tmp_path, "new", {"launch": True, "tap": False}, day=2)
    edit(new, lambda r: {**r, "tests": [*r["tests"], {**r["tests"][0], "name": "Other", "steps": [
        {"label": "launch", "ok": True, "screen": "s2"}, {"label": "tap", "ok": True, "screen": "s2"}]}]})
    assert statuses(new, old) == ["not-checked"]


@pytest.mark.parametrize("kind", ["untranslated", "cut-off"])
def test_a_setting_that_the_phone_refused_is_not_the_same_setting(tmp_path, kind):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1", kind=kind)], persona="joan", personas=[JOAN])
    refused = [{**JOAN, "notes": ["Could not set the language."]}]
    assert statuses(run_of(tmp_path, "new", STEPS, day=2, persona="joan", personas=refused), old) == ["not-checked"]


@pytest.mark.parametrize("before, now", [("Confirm booking", ""), ("", "Confirm booking")])
def test_an_app_that_is_mostly_untranslated_still_has_the_fault(tmp_path, before, now):
    def seen(text, on):
        return {**fault("f1", on, text, "untranslated"), "seen_by": {"joan": {"screen": on, "box": BOX, "also_on": []}}}
    old = run_of(tmp_path, "old", STEPS, [seen(before, "s1")], persona="joan", personas=[JOAN])
    new = run_of(tmp_path, "new", STEPS, [seen(now, "s2")], day=2, persona="joan", personas=[JOAN])
    assert statuses(new, old) == ["still"]


def test_translation_is_not_judged_if_the_first_persona_did_not_get_as_far(tmp_path):
    alex = {**JOAN, "id": "alex"}
    def both(results, steps):
        test = {**results["tests"][0], "persona": "alex", "steps": [{**s, "screen": "a" + s["screen"]} for s in results["tests"][0]["steps"][:steps]]}
        own = [{**s, "id": "a" + s["id"], "persona": "alex"} for s in results["screens"][:steps]]
        return {**results, "tests": [test, *results["tests"]], "screens": [*own, *results["screens"]]}
    people = {"persona": "joan", "personas": [alex, JOAN]}
    old = edit(run_of(tmp_path, "old", STEPS, [fault("f1", "s2", kind="untranslated")], **people), lambda r: both(r, 2))
    assert statuses(edit(run_of(tmp_path, "all", STEPS, day=2, **people), lambda r: both(r, 2)), old) == ["not-seen"]
    assert statuses(edit(run_of(tmp_path, "part", STEPS, day=2, **people), lambda r: both(r, 1)), old) == ["not-checked"]


@pytest.mark.parametrize("flag, expected", [({}, "look"), ({"overlaps_unsure": True}, "look"), ({"overlaps_unsure": False}, "not-seen")])
def test_overlaps_that_the_check_left_out_are_not_gone(tmp_path, flag, expected):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1", kind="overlap")])
    new = edit(run_of(tmp_path, "new", STEPS, day=2), lambda r: {**r, "screens": [{**s, **flag} for s in r["screens"]]})
    assert statuses(new, old) == [expected]


@pytest.mark.parametrize("words, expected", [(("Settings", "Confirm booking"), "not-seen"), (("Profile", "Your name"), "not-checked")])
def test_a_screen_the_explorer_opened_is_known_by_its_words(tmp_path, words, expected):
    def explored(results):
        return {**results, "tests": [{**t, "explored": {"taps": 1}} for t in results["tests"]]}
    old = edit(run_of(tmp_path, "old", {"Tap Save": True}, [fault("f1", "s1")], words=("Settings", "Confirm booking")), explored)
    new = edit(run_of(tmp_path, "new", {"Tap Save": True}, day=2, words=words), explored)
    assert followup._Match(load_results(old), load_results(new)).partners == ({"s1": ["s1"]} if expected == "not-seen" else {})
    match = followup._Match(load_results(old), load_results(new))
    assert match.status(load_results(old)["findings"][0])[0] == expected


def test_a_screen_that_became_two_is_looked_at_twice(tmp_path):
    old = edit(run_of(tmp_path, "old", STEPS, [fault("f1", "s1", "", "no-name")]), lambda r: {
        **r, "tests": [{**r["tests"][0], "steps": [{**s, "screen": "s1"} for s in r["tests"][0]["steps"]]}]})
    assert statuses(run_of(tmp_path, "new", STEPS, [fault("f1", "s2", "", "no-name")], day=2), old) == ["still"]


def test_a_second_fault_with_the_same_words_is_new(tmp_path):
    old = run_of(tmp_path, "old", STEPS, [fault("f1", "s1")])
    new = run_of(tmp_path, "new", STEPS, [fault("f1", "s1"), fault("f2", "s2", box=[200, 100, 300, 140])], day=2)
    assert statuses(new, old) == ["still", "new"]
