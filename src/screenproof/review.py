"""Adds a reviewer's findings to a run, and leaves out the ones they dismiss."""

from __future__ import annotations

import json
from pathlib import Path

LEVELS = ("high", "medium", "low")
LINES = ("not_tested", "also_checked", "next_steps")  # each a list of sentences


class ReviewError(ValueError):
    """A review file that does not match the run."""


def load_results(folder: Path) -> dict:
    path = folder / "results.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ReviewError(f"No results.json in {folder}. Run 'screenproof test' first.") from error
    except ValueError as error:
        raise ReviewError(f"{path} is not valid JSON: {error}") from error


def apply_review(results: dict, path: Path) -> dict:
    """New results with the review applied. The originals are not changed."""
    try:
        review = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ReviewError(f"Cannot read {path}: {error}") from error
    if not isinstance(review, dict):
        raise ReviewError("The review must be a JSON object with 'add' and 'dismiss' lists.")
    for key in ("add", "dismiss", *LINES):
        if not isinstance(review.get(key, []), list):
            raise ReviewError(f"'{key}' must be a list.")
    if not all(isinstance(item, dict) for item in [*review.get("add", []), *review.get("dismiss", [])]):
        raise ReviewError("Each entry in 'add' and 'dismiss' must be an object in curly brackets.")
    known = {f["id"]: f for f in results["findings"]}
    dismissed = {}
    for item in review.get("dismiss", []):
        finding = known.get(item.get("id"))
        if finding is None:
            raise ReviewError(f"Cannot dismiss {item.get('id')}: there is no such finding.")
        if finding["kind"] == "failed-step":
            raise ReviewError(f"Cannot dismiss {finding['id']}: a failed test stays in the report.")
        if not str(item.get("reason", "")).strip():
            raise ReviewError(f"Dismissing {finding['id']} needs a reason.")
        dismissed[finding["id"]] = str(item["reason"])
    screens = {s["id"]: s for s in results["screens"]}
    added = [_added(item, number, screens) for number, item in enumerate(review.get("add", []), 1)]
    return {
        **results,
        "findings": [f for f in results["findings"] if f["id"] not in dismissed] + added,
        "dismissed": [{**known[i], "reason": reason} for i, reason in dismissed.items()],
        "reviewer": str(review.get("reviewer", "")),
        "summary": _summary(review.get("summary", "")),
        **{key: [str(line) for line in review.get(key, [])] for key in LINES},
        "follow_up": review.get("follow_up", {}),  # read only when the run is compared with an earlier one
    }


def _summary(given: object) -> str:
    """One paragraph, or a line for each point of a list."""
    return "\n".join(str(line) for line in given) if isinstance(given, list) else str(given)


def _added(item: dict, number: int, screens: dict) -> dict:
    screen = screens.get(item.get("screen"))
    if screen is None:
        raise ReviewError(f"Added finding {number}: there is no screen {item.get('screen')}.")
    box = item.get("box")
    if box is not None:
        is_box = isinstance(box, list) and len(box) == 4 and all(type(v) in (int, float) for v in box)
        if not is_box or not (0 <= box[0] < box[2] <= screen["width"] and 0 <= box[1] < box[3] <= screen["height"]):
            raise ReviewError(f"Added finding {number}: 'box' must be [left, top, right, bottom] inside "
                              f"{screen['width']} x {screen['height']}.")
    if item.get("severity") not in LEVELS:
        raise ReviewError(f"Added finding {number}: 'severity' must be one of {', '.join(LEVELS)}.")
    if not str(item.get("title", "")).strip():
        raise ReviewError(f"Added finding {number}: 'title' is missing.")
    persona = screen.get("persona")
    seen = {persona: {"screen": screen["id"], "box": box, "also_on": []}} if persona else {}
    return {"id": f"r{number:03d}", "kind": "review", "title": str(item["title"]), "severity": item["severity"],
            "text": "", "detail": str(item.get("detail", "")), "screen": screen["id"], "box": box, "also_on": [],
            "seen_by": seen,
            "source": "review"}
