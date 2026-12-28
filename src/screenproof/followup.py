"""Compares a run with an earlier one: which faults are still there, which are new, and which can no longer be seen.

A fault that is missing from the new run is not proof of a fix. It counts as "not seen" only if the new run reached the
same place, on a screen of the same size, with the same settings. Only a reviewer can say that it is fixed."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path

from .changes import REVIEW_NAME
from .review import ReviewError, apply_review, load_results

ROWS_NAME = "follow-up.json"
STILL, NEW, LOOK, UNCHECKED, GONE, FIXED, DISMISSED = "still", "new", "look", "not-checked", "not-seen", "fixed", "false-alarm"
ORDER = (STILL, NEW, LOOK, UNCHECKED, FIXED, GONE, DISMISSED)
REVIEWER_STATUSES = (FIXED, STILL, UNCHECKED)
ON_SCREEN_TEXT = ("cut-off", "off-screen", "spill", "overlap", "low-contrast")  # their words can be looked for again
SAME_WORDS = 0.8  # share of the words that two screens the explorer opened must have in common
LONGEST_NAME = 70


@dataclass(frozen=True)
class Shot:
    screen: str
    box: list[int] | None = None


@dataclass(frozen=True)
class Row:
    status: str
    problem: str
    before: str
    now: str
    id: str | None = None  # of the finding in the earlier run, or in this run if it is new
    severity: str = "medium"
    before_shot: Shot | None = None
    now_shot: Shot | None = None


@dataclass(frozen=True)
class TestRow:
    __test__ = False  # not a test for pytest

    name: str
    tested: str
    before: str
    now: str
    note: str


@dataclass(frozen=True)
class FollowUp:
    earlier: Path
    old: dict
    tests: list[TestRow]
    rows: list[Row]
    small: dict[str, int]  # how many smaller points have each status
    notes: list[str]


def compare(folder: Path, new: dict, earlier: Path) -> FollowUp:
    """What changed since the earlier run. The rows are also written to follow-up.json, for a reviewer to add to."""
    old = _earlier_run(folder, new, earlier)
    given = _checked(new.get("follow_up", {}))
    match = _Match(old, new)
    before = [f for f in old["findings"] if f["kind"] != "failed-step"]
    pairs = match.faults(before)
    rows = [_row(match, finding, found) for finding, found in pairs]
    matched = {f["id"] for _, found in pairs for f in found}
    rows += [_new_row(match, f) for f in new["findings"] if f["kind"] != "failed-step" and f["id"] not in matched]
    shown = [r for r in rows if r.severity != "low" or _is_named(r, given)]
    small = Counter(r.status for r in rows if r not in shown)
    shown = _with_review(shown, given.get("issues", []), old, new)
    result = FollowUp(earlier, old, _tests(old, new, given.get("tests", [])),
                      sorted(shown, key=lambda r: ORDER.index(r.status)), dict(small), _notes(old, new))
    written = {"since": str(earlier), "tests": [asdict(t) for t in result.tests], "issues": [asdict(r) for r in result.rows],
               "smaller_points": result.small, "notes": result.notes}
    (folder / ROWS_NAME).write_text(json.dumps(written, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def _earlier_run(folder: Path, new: dict, earlier: Path) -> dict:
    if earlier.resolve() == folder.resolve():
        raise ReviewError("--since must name another run, not the same one.")
    old = load_results(earlier)
    if datetime.fromisoformat(old["date"]) >= datetime.fromisoformat(new["date"]):
        raise ReviewError(f"{earlier} is not earlier than {folder}. Give the newer run first.")
    review = earlier / REVIEW_NAME
    return apply_review(old, review) if review.is_file() else old


class _Match:
    """Finds the screens and the faults of the earlier run in the new one."""

    def __init__(self, old: dict, new: dict):
        self.old, self.new = old, new
        self.old_screens = {s["id"]: s for s in old["screens"]}
        self.new_screens = {s["id"]: s for s in new["screens"]}
        # The notes say which settings the phone refused, so other notes mean other settings.
        settings = [{p["id"]: (p["settings"], p.get("notes", [])) for p in run.get("personas", [])} for run in (old, new)]
        self._changed_people = {p for p, how in settings[0].items() if settings[1].get(p) != how}
        self.partners = self._by_step()
        self.partners = {**self._by_words(), **self.partners}
        self.origin = {now: was for was, found in reversed(self.partners.items()) for now in found}
        self._steps_done = {(self._place_of(before), step["label"]) for test in new["tests"]
                            for before, step in zip([None, *test["steps"]], test["steps"], strict=False) if step["ok"]}

    @staticmethod
    def _place_of(step: dict | None) -> str | None:
        return step["screen"] if step else None

    def _by_step(self) -> dict[str, list[str]]:
        """The screens that the same steps of a flow led to. One screen can have become two."""
        found: dict[str, list[str]] = {}
        places = _places(self.new, only_ok=True)
        for place, screen in _places(self.old, only_ok=False).items():
            other = places.get(place)
            if other and other not in found.get(screen, []) and self._is_comparable(screen, other):
                found[screen] = [*found.get(screen, []), other]
        return found

    def _by_words(self) -> dict[str, list[str]]:
        """The explorer can take another way each time, so its screens are known by their words and not by the step."""
        found = {}
        explored = [{(_test_key(t), step["screen"]) for t in run["tests"] if t.get("explored") for step in t["steps"]
                     if step["screen"]} for run in (self.old, self.new)]
        for key, screen in sorted(explored[0], key=str):
            alike = [(share, now) for new_key, now in explored[1] if new_key == key and self._is_comparable(screen, now)
                     and (share := _shared_words(self.old_screens[screen], self.new_screens[now])) >= SAME_WORDS]
            if alike:
                found[screen] = [max(alike)[1]]
        return found

    def _is_comparable(self, old_id: str, new_id: str) -> bool:
        a, b = self.old_screens[old_id], self.new_screens[new_id]
        same = ("platform", "width", "density") if a["platform"] == "web" else ("platform", "width", "height", "density")
        return a.get("persona") not in self._changed_people and all(a.get(k) == b.get(k) for k in same)

    def faults(self, before: list[dict]) -> list[tuple[dict, list[dict]]]:
        """Each earlier fault, with the same fault in the new run if it is still there."""
        pairs, taken = [], set()
        for finding in before:
            found = [f for f in self.new["findings"] if self._is_same(finding, f)]
            if _has_words(finding):  # the same words can have a second, new fault on another screen
                found = [f for f in found if self._is_in_same_place(finding, f)] or found
            else:  # faults with no words of their own are told apart only by number
                found = [f for f in found if f["id"] not in taken][:1]
            taken.update(f["id"] for f in found)
            pairs.append((finding, found))
        return pairs

    def dismissed(self, finding: dict) -> dict | None:
        return next((f for f in self.new.get("dismissed", []) if self._is_same(finding, f)), None)

    def _is_same(self, old: dict, new: dict) -> bool:
        if old["kind"] != new["kind"]:
            return False
        if old["kind"] == "review":
            return old["title"].casefold() == new["title"].casefold()
        if old["kind"] == "untranslated" and not (old["text"] and new["text"]):  # one of them stands for the whole app
            return bool(set(old.get("seen_by", {})) & set(new.get("seen_by", {})))
        if _has_words(old):
            return old["text"] == new["text"]
        return self._is_in_same_place(old, new)

    def _is_in_same_place(self, old: dict, new: dict) -> bool:
        return bool({now for s in screens_of(old) for now in self.partners.get(s, [])} & set(screens_of(new)))

    def status(self, old: dict) -> tuple[str, str]:
        """What can be said about an earlier fault that the new run did not report."""
        kind, text, places = old["kind"], old["text"], screens_of(old)
        if kind == "review":
            return LOOK, "Found by a reviewer, so the checks cannot tell"
        if kind == "crash" or (kind == "broken-page" and not text.startswith("/")):
            is_done = places and all(any((now, text) in self._steps_done for now in self.partners.get(s, [])) for s in places)
            return (GONE, "The same step worked") if is_done else (UNCHECKED, "This step was not reached from the same screen")
        if kind == "values-differ" and not self._compared(text):
            return UNCHECKED, "These values were not compared"
        if kind == "untranslated" and not self._can_compare_languages(old):
            return UNCHECKED, "Not run in the same way with the same personas"
        reached = [s for s in places if s in self.partners]
        if not reached:
            return UNCHECKED, "This run did not reach the same screen"
        if len(reached) < len(places):
            return UNCHECKED, f"Not seen on {len(reached)} of {_count(len(places))}. The rest were not reached"
        if kind == "fixed-text":
            return LOOK, "The check needs several texts to compare, so it cannot tell"
        now = [(self.old_screens[s], self.new_screens[n]) for s in reached for n in self.partners[s]]
        if kind == "overlap" and any(new.get("overlaps_unsure", True) for _, new in now):
            return LOOK, "Too many items overlap there for the check to tell"
        if kind in ON_SCREEN_TEXT and any(_lost_words(text, *both) for both in now):
            return LOOK, "These words are no longer on the screen"
        return GONE, "Not on the same screen" if len(places) == 1 else f"Not on any of the same {_count(len(places))}"

    def _compared(self, name: str) -> bool:
        return name in self.new.get("values", []) and not any(f'"{name}"' in n for n in self.new.get("value_notes", []))

    def _can_compare_languages(self, old: dict) -> bool:
        """Whether the first persona, whose words the others are compared with, saw all the same screens again."""
        people = self.new.get("personas", [])
        before = self.old.get("personas", [])
        if not people or not before or people[0]["id"] != before[0]["id"]:
            return False
        if any(p.get("notes") for p in people if p["id"] in old.get("seen_by", {})):  # their language was not set
            return False
        return all(s["id"] in self.partners for s in self.old["screens"] if s.get("persona") == before[0]["id"])


def _shared_words(a: dict, b: dict) -> float:
    one, other = ({t["text"] for t in s.get("texts", [])} for s in (a, b))
    return len(one & other) / len(one | other) if one and other else 0


def _lost_words(text: str, old: dict, new: dict) -> bool:
    before, now = ({t["text"] for t in s.get("texts", [])} for s in (old, new))
    return any(part in before and part not in now for part in {text, *text.split(" / ")})


def _places(results: dict, only_ok: bool) -> dict[tuple, str]:
    """Which screen each step led to. A step that appears twice in a test is told apart by its number."""
    found = {}
    for test in (t for t in results["tests"] if not t.get("explored")):
        seen: Counter = Counter()
        for step in test["steps"]:
            seen[step["label"]] += 1
            if step["screen"] and (step["ok"] or not only_ok):
                found[(*_test_key(test), step["label"], seen[step["label"]])] = step["screen"]
    return found


def _test_key(test: dict) -> tuple:
    return test.get("persona"), test.get("file"), test["name"]


def _has_words(finding: dict) -> bool:
    return bool(finding["text"]) and finding["kind"] != "fixed-text"  # which names a different text each time


def screens_of(finding: dict) -> list[str]:
    places = [finding, *finding.get("seen_by", {}).values()]
    return list(dict.fromkeys(s for p in places for s in (p["screen"], *p["also_on"]) if s))


def _row(match: _Match, old: dict, found: list[dict]) -> Row:
    places = screens_of(old)
    before = f"On {_count(len(places))}" if places else "Reported"
    row = Row(STILL, _problem(old), before, "", old["id"], old["severity"])
    if found:
        spots = list(dict.fromkeys(s for f in found for s in screens_of(f)))
        row = replace(row, now=f"On {_count(len(spots))}" if spots else "Reported again")
        same = [(s, n) for s in places for n in match.partners.get(s, []) if n in spots]
        was, now = same[0] if same else (next(iter(places), None), next(iter(spots), None))
        return replace(row, before_shot=_shot(old, was, match.old_screens), now_shot=_shot(found[0], now, match.new_screens))
    dismissed = match.dismissed(old)
    if dismissed:
        return replace(row, status=DISMISSED, now=dismissed["reason"])
    status, now = match.status(old)
    row = replace(row, status=status, now=now)
    was = next((s for s in places if s in match.partners), None)
    if status not in (GONE, LOOK) or was is None:
        return row
    screen = match.new_screens[match.partners[was][0]]
    return replace(row, before_shot=_shot(old, was, match.old_screens),
                   now_shot=Shot(screen["id"], _box_of(old["text"], screen)))


def _new_row(match: _Match, finding: dict) -> Row:
    places = screens_of(finding)
    now = next((s for s in places if s in match.origin), next(iter(places), None))
    was = match.origin.get(now)
    return Row(NEW, _problem(finding), "Not reported" if was else "Screen not seen before",
               f"On {_count(len(places))}" if places else "Reported", finding["id"], finding["severity"],
               Shot(was) if was else None, _shot(finding, now, match.new_screens))


def _shot(finding: dict, screen_id: str | None, screens: dict) -> Shot | None:
    if screen_id not in screens:
        return None
    places = [finding, *finding.get("seen_by", {}).values()]
    box = next((p["box"] for p in places if p["screen"] == screen_id and p["box"]), None)
    return Shot(screen_id, box or _box_of(finding["text"], screens[screen_id]))


def _box_of(text: str, screen: dict) -> list[int] | None:
    return next((t["box"] for t in screen.get("texts", []) if text and t["text"] == text), None)


def _problem(finding: dict) -> str:
    name = finding["text"]
    if len(name) > LONGEST_NAME:
        name = name[:LONGEST_NAME].rstrip() + "…"
    return f"{finding['title']}: “{name}”" if name else finding["title"]


def _count(number: int) -> str:
    return f"{number} screen{'' if number == 1 else 's'}"


def _tests(old: dict, new: dict, given: list[dict]) -> list[TestRow]:
    before = {_test_key(t): t for t in old["tests"]}
    now = {_test_key(t): t for t in new["tests"]}
    people = {p["id"]: p["name"] for run in (old, new) for p in run.get("personas", [])}
    names = {key[2] for key in {**now, **before}}
    for item in given:
        if item.get("test") not in names:
            raise ReviewError(f"follow_up: there is no test called {item.get('test')}.")
    rows = []
    for key in {**now, **before}:
        said = [g for g in given if g["test"] == key[2] and g.get("persona", key[0]) == key[0]]
        failure = (now[key]["failure"] or "") if key in now else ""
        note = next((str(g["note"]) for g in said if g.get("note")), failure)
        rows.append(TestRow(f"{key[2]}, as {people.get(key[0], key[0])}" if key[0] else key[2],
                            next((str(g["tested"]) for g in said if g.get("tested")), ""),
                            _result(before.get(key)), _result(now.get(key)), note))
    return rows


def _result(test: dict | None) -> str:
    if test is None or (not test["ok"] and not test["steps"]):
        return "Not run"
    return "Passed" if test["ok"] else "Failed"


def _notes(old: dict, new: dict) -> list[str]:
    """Differences between the runs that can explain a change without the app being any better or worse."""
    notes = []
    if old["app"] != new["app"]:
        notes.append(f"The earlier report calls the app {old['app']}.")
    for key, words in (("tool", "The earlier run used {}, and this one {}. The checks may differ."),
                       ("devices", "The earlier run was on {}, and this one on {}.")):
        was, now = (r.get(key) or "an unknown version or device" for r in (old, new))
        if was != now:
            notes.append(words.format(*(", ".join(v) if isinstance(v, list) else v for v in (was, now))))
    if new.get("stopped"):
        notes.append(f"This run stopped early: {new['stopped']}")
    return notes


def _checked(given: object) -> dict:
    if not isinstance(given, dict) or set(given) - {"tests", "issues"}:
        raise ReviewError("'follow_up' must be an object with only 'tests' and 'issues'.")
    for key in ("tests", "issues"):
        if not isinstance(given.get(key, []), list) or not all(isinstance(i, dict) for i in given.get(key, [])):
            raise ReviewError(f"follow_up: '{key}' must be a list of objects.")
        if any(not isinstance(i[k], str) for i in given.get(key, []) for k in ("id", "test", "persona", "status") if k in i):
            raise ReviewError(f"follow_up: 'id', 'test', 'persona' and 'status' in '{key}' must be text in quotes.")
    return given


def _is_named(row: Row, given: dict) -> bool:
    return row.status != NEW and any(i.get("id") == row.id for i in given.get("issues", []))


def _with_review(rows: list[Row], given: list[dict], old: dict, new: dict) -> list[Row]:
    """The rows with what the reviewer said about them, and any the reviewer adds."""
    by_id = {r.id: r for r in rows if r.status != NEW}
    changed, added = {}, []
    for number, item in enumerate(given, 1):
        where = f"follow_up, issue {number}"
        status = item.get("status")
        if status not in (*REVIEWER_STATUSES, None):
            raise ReviewError(f"{where}: 'status' must be one of {', '.join(REVIEWER_STATUSES)}.")
        row = by_id.get(item["id"]) if "id" in item else Row(status or "", "", "", "")
        if row is None:
            raise ReviewError(f"{where}: the earlier run has no fault {item['id']}.")
        if status == FIXED and row.status == STILL:
            raise ReviewError(f"{where}: {row.id} is still in this run, so it cannot be fixed. "
                              "If the check is wrong, dismiss it with a reason.")
        if status == FIXED and not str(item.get("now", "")).strip():
            raise ReviewError(f"{where}: a fixed fault needs 'now', saying how that is known.")
        words = {field: str(item[key]) for field, key in (("problem", "title"), ("before", "before"), ("now", "now"))
                 if str(item.get(key, "")).strip()}
        if "id" not in item and (len(words) < 3 or not status):
            raise ReviewError(f"{where}: without an 'id' it needs 'title', 'status', 'before' and 'now'.")
        row = replace(row, status=status or row.status, **words, **_shots(item.get("pictures", {}), where, old, new))
        if "id" in item:
            changed[row.id] = row
        else:
            added.append(row)
    return [changed.get(r.id, r) if r.status != NEW else r for r in rows] + added


def _shots(given: object, where: str, old: dict, new: dict) -> dict[str, Shot]:
    if not isinstance(given, dict) or set(given) - {"before", "now"}:
        raise ReviewError(f"{where}: 'pictures' must be an object with 'before' and 'now'.")
    found = {}
    for key, run in (("before", old), ("now", new)):
        if key not in given:
            continue
        item = given[key] if isinstance(given[key], dict) else {"screen": given[key]}
        screen = next((s for s in run["screens"] if s["id"] == item.get("screen")), None)
        if screen is None:
            raise ReviewError(f"{where}: there is no screen {item.get('screen')} for '{key}'.")
        found[f"{key}_shot"] = Shot(screen["id"], _box(item.get("box"), screen, where))
    return found


def _box(box: object, screen: dict, where: str) -> list[int] | None:
    if box is None:
        return None
    is_box = isinstance(box, list) and len(box) == 4 and all(type(v) in (int, float) for v in box)
    if not is_box or not (0 <= box[0] < box[2] <= screen["width"] and 0 <= box[1] < box[3] <= screen["height"]):
        raise ReviewError(f"{where}: 'box' must be [left, top, right, bottom] inside {screen['width']} x {screen['height']}.")
    return box
