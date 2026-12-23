import json

import pytest
from PIL import Image, ImageDraw

from screenproof import changes, cli
from screenproof.review import ReviewError


def make_run(parent, name, screens, findings=(), review=None, date="2026-12-01T10:00:00+00:00", app="Shop"):
    """screens: id -> (words, shade of a block on the picture, text of the clock)"""
    folder = parent / name
    (folder / "screens").mkdir(parents=True)
    records = []
    for key, (words, shade, clock) in screens.items():
        image = Image.new("RGB", (360, 640), "white")
        draw = ImageDraw.Draw(image)
        draw.text((10, 10), clock, fill="black")
        draw.rectangle((50, 200, 300, 400), fill=shade)
        image.save(folder / f"screens/{key}.png")
        records.append({"id": key, "file": f"screens/{key}.png", "step": "tap", "test": "T", "persona": "joan", "platform": "android",
                        "width": 360, "height": 640, "texts": [{"text": words, "box": [0, 0, 1, 1]}]})
    people = [{"id": "joan", "name": "Joan", "about": "Large text.", "settings": "text size 2"}]
    results = {"app": app, "date": date, "screens": records, "findings": list(findings), "personas": people}
    (folder / "results.json").write_text(json.dumps(results))
    if review is not None:
        (folder / "review.json").write_text(json.dumps(review))
    return folder


def finding(key, on, text="Go"):
    return {"id": key, "kind": "overlap", "text": text, "screen": on}


@pytest.fixture
def two_runs(tmp_path):
    review = {"dismiss": [{"id": "f1", "reason": "Meant"}, {"id": "f2", "reason": "Also"}],
              "add": [{"screen": "s1", "title": "Odd words", "severity": "low"}, {"screen": "s2", "title": "Old", "severity": "low"}]}
    make_run(tmp_path, "old", {"s1": ("Home", "navy", "9:01"), "s2": ("Credit £5", "red", "9:02")},
             [finding("f1", "s1"), finding("f2", "s2")], review)
    new = make_run(tmp_path, "new", {"s5": ("Home", "navy", "18:45"), "s6": ("Credit £9", "red", "18:46"), "s7": ("Home", "yellow", "1:00")},
                   [finding("f8", "s5"), finding("f9", "s6")], date="2026-12-02T10:00:00+00:00")
    return new


def test_only_new_and_changed_screens_are_listed_with_who_to_read_them_as(two_runs):
    plan = changes.plan(two_runs)
    assert [i["screen"] for i in plan["look_at"]] == ["s6", "s7"], "new words on one, new colours on the other"
    assert plan["look_at"][0]["as"] == "Joan"
    assert plan["unchanged"] == ["s5"], "a different clock is not a change"
    assert json.loads((two_runs / "to-review.json").read_text()) == plan


def test_what_was_said_about_an_unchanged_screen_is_kept(two_runs):
    plan = changes.plan(two_runs)
    assert plan["dismiss"] == [{"id": "f8", "reason": "Meant"}], "a dismissal on a changed screen must be judged again"
    assert plan["add"] == [{"screen": "s5", "title": "Odd words", "severity": "low"}]


def test_the_first_run_lists_every_screen(tmp_path):
    folder = make_run(tmp_path, "one", {"s1": ("Home", "navy", "9:01")})
    plan = changes.plan(folder)
    assert plan["since"] is None and len(plan["look_at"]) == 1


def test_the_newest_reviewed_run_of_the_same_app_is_used(tmp_path):
    shot = {"s1": ("Home", "navy", "9:01")}
    make_run(tmp_path, "a", shot, review={}, date="2026-12-01T10:00:00+00:00")
    wanted = make_run(tmp_path, "b", shot, review={}, date="2026-12-03T10:00:00+00:00")
    make_run(tmp_path, "c", shot, date="2026-12-04T10:00:00+00:00")
    make_run(tmp_path, "d", shot, review={}, date="2026-12-05T10:00:00+00:00", app="Other")
    assert changes.last_reviewed(make_run(tmp_path, "e", shot, review={}), "Shop") == wanted


def test_a_run_from_before_texts_were_kept_counts_as_changed(two_runs):
    path = two_runs.parent / "old/results.json"
    old = json.loads(path.read_text())
    old["screens"] = [{k: v for k, v in s.items() if k != "texts"} for s in old["screens"]]
    path.write_text(json.dumps(old))
    assert len(changes.plan(two_runs)["look_at"]) == 3


@pytest.mark.parametrize("content", [None, "{", "[]"])
def test_an_earlier_run_without_a_usable_review_is_refused(two_runs, content):
    old = two_runs.parent / "old"
    (old / "review.json").unlink()
    if content is not None:
        (old / "review.json").write_text(content)
    with pytest.raises(ReviewError):
        changes.plan(two_runs, old)


def test_the_command_lists_them_and_warns_about_a_key(two_runs, capsys, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret-value")
    assert cli.main(["changed", str(two_runs)]) == 0
    said = capsys.readouterr().out
    assert "2 to look at, 1 unchanged" in said and "ANTHROPIC_API_KEY is set" in said
    assert "secret-value" not in said


@pytest.mark.parametrize("box, before, after", [((300, 500, 324, 524), "white", "black"), ((50, 200, 300, 400), "#c00000", "#006600")])
def test_a_small_tick_or_a_change_of_colour_is_a_change(tmp_path, box, before, after):
    folders = [make_run(tmp_path, name, {"s1": ("Home", "navy", "9:01")}, review={} if name == "old" else None) for name in ("old", "new")]
    for folder, colour in zip(folders, (before, after), strict=True):
        path = folder / "screens/s1.png"
        image = Image.open(path).convert("RGB")
        ImageDraw.Draw(image).rectangle(box, fill=colour)
        image.save(path)
    assert len(changes.plan(folders[1], folders[0])["look_at"]) == 1
