"""Works out which screens a reviewer still has to look at, so that an unchanged screen is not reviewed twice."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageChops

from .review import ReviewError, load_results

REVIEW_NAME, PLAN_NAME = "review.json", "to-review.json"
COMPARED_WIDTH = 360
STATUS_BAR = 0.06  # the top of a phone screen, where the clock changes
VISIBLE_CHANGE = 28  # in any one of red, green and blue
MOST_PIXELS_CHANGED = 8  # a small tick box is more than this


def last_reviewed(folder: Path, app: str) -> Path | None:
    """The newest other run of this app, in the same parent folder, that has a review."""
    runs = []
    for path in folder.resolve().parent.glob(f"*/{REVIEW_NAME}"):
        if path.parent != folder.resolve() and (path.parent / "results.json").is_file():
            results = load_results(path.parent)
            if results["app"] == app:
                runs.append((results["date"], path.parent))
    return max(runs)[1] if runs else None


def plan(folder: Path, since: Path | None = None) -> dict:
    """What to look at, and what an earlier review said about the rest. Also written to to-review.json."""
    results = load_results(folder)
    earlier = since or last_reviewed(folder, results["app"])
    old, review = (load_results(earlier), _review(earlier)) if earlier else ({"screens": [], "findings": []}, {})
    people = {p["id"]: p for p in results.get("personas", [])}
    same = {}
    for screen in results["screens"]:
        match = next((o for o in old["screens"] if _is_same(folder, screen, earlier, o)), None)
        if match:
            same[screen["id"]] = match["id"]
    result = {
        "since": str(earlier) if earlier else None,
        "look_at": [{"screen": s["id"], "file": s["file"], "after": s["step"], **_reader(people.get(s.get("persona")))}
                    for s in results["screens"] if s["id"] not in same],
        "unchanged": sorted(same),
        "dismiss": _dismissed_before(results, old, review, same),
        "add": [{**item, "screen": new} for new, was in same.items()
                for item in review.get("add", []) if item.get("screen") == was],
    }
    (folder / PLAN_NAME).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def _review(folder: Path) -> dict:
    path = folder / REVIEW_NAME
    if not path.is_file():
        raise ReviewError(f"{folder} has no {REVIEW_NAME}, so there is no earlier review to compare with.")
    try:
        review = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ReviewError(f"{path} is not valid JSON: {error}") from error
    if not isinstance(review, dict):
        raise ReviewError(f"{path} must be a JSON object.")
    return review


def _reader(person: dict | None) -> dict:
    return {"as": person["name"], "about": person["about"], "settings": person["settings"]} if person else {}


def _dismissed_before(results: dict, old: dict, review: dict, same: dict) -> list[dict]:
    """Findings dismissed last time that are here again, on a screen that has not changed."""
    before = {f["id"]: f for f in old["findings"]}
    found = []
    for item in review.get("dismiss", []):
        was = before.get(item.get("id"))
        now = was and next((f for f in results["findings"] if (f["kind"], f["text"], same.get(f["screen"]))
                            == (was["kind"], was["text"], was["screen"])), None)
        if now:
            found.append({"id": now["id"], "reason": item.get("reason", "")})
    return found


def _is_same(folder: Path, new: dict, old_folder: Path | None, old: dict) -> bool:
    if old_folder is None or "texts" not in old or "texts" not in new:
        return False
    if any(new.get(k) != old.get(k) for k in ("persona", "platform", "width", "height")):
        return False
    if [t["text"] for t in new["texts"]] != [t["text"] for t in old["texts"]]:
        return False
    a, b = _reduced(folder / new["file"], new), _reduced(old_folder / old["file"], old)
    if a is None or b is None:
        return False
    red, green, blue = ImageChops.difference(a, b).split()
    largest = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    return sum(largest.histogram()[VISIBLE_CHANGE:]) <= MOST_PIXELS_CHANGED


def _reduced(path: Path, screen: dict) -> Image.Image | None:
    if not path.is_file():
        return None
    with Image.open(path) as image:
        top = round(image.height * STATUS_BAR) if screen["platform"] != "web" else 0
        small = image.convert("RGB").crop((0, top, image.width, image.height))
    return small.resize((COMPARED_WIDTH, max(1, round(small.height * COMPARED_WIDTH / small.width))), Image.Resampling.BOX)
