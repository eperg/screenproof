"""Checks that need more than one screen: values that must agree, and what should change from one persona to another."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import yaml
from PIL import Image

from . import pixels
from .screen import Box

DEFAULT_PATTERN = r"[£$€]?\s?\d[\d,]*(?:\.\d+)?"
LOOK_AHEAD = 3  # how many pieces of text after the label may hold its value
LARGER = 1.25  # how much larger a persona's text must be to expect a difference
GROWTH = 1.08  # text that grew by less than this did not follow the setting
MIN_FIXED = 3
MOSTLY = 0.5
NOT_TRANSLATED_APP = 0.8
MIN_TEXTS = 5
WORD = re.compile(r"[^\W\d_]{2,}")


class ValuesError(ValueError):
    """A values file that cannot be read."""


@dataclass(frozen=True)
class Value:
    name: str
    after: tuple[str, ...]
    pattern: str = DEFAULT_PATTERN
    whole_run: bool = False


@dataclass(frozen=True)
class Seen:
    kind: str
    text: str
    detail: str
    screen: dict
    box: list[int]


def load_values(path: Path) -> list[Value]:
    try:
        # Everything stays as written. Otherwise a label such as On or No would turn into true or false.
        entries = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise ValuesError(f"Cannot read {path}: {error}") from error
    if not isinstance(entries, list) or not entries:
        raise ValuesError(f"{path} must be a list of values.")
    return [_value(entry, f"{path}, value {number}") for number, entry in enumerate(entries, 1)]


def _value(entry: object, where: str) -> Value:
    if not isinstance(entry, dict) or set(entry) - {"name", "after", "pattern", "within"}:
        raise ValuesError(f"{where}: expected only name, after, pattern and within.")
    name, after = entry.get("name"), entry.get("after")
    labels = [after] if isinstance(after, str) else after
    if not isinstance(name, str) or not name.strip():
        raise ValuesError(f"{where}: 'name' is missing.")
    if not isinstance(labels, list) or not labels or not all(isinstance(v, str) and v.strip() for v in labels):
        raise ValuesError(f"{where}: 'after' must be the words before the value, or a list of them.")
    if entry.get("within", "test") not in ("test", "run"):
        raise ValuesError(f"{where}: 'within' must be test or run.")
    pattern = str(entry.get("pattern", DEFAULT_PATTERN))
    try:
        re.compile(pattern)
    except re.error as error:
        raise ValuesError(f"{where}: 'pattern' is not a valid regular expression: {error}") from error
    return Value(name, tuple(labels), pattern, entry.get("within") == "run")


def values_that_differ(screens: list[dict], values: list[Value]) -> tuple[list[Seen], list[str]]:
    """Values that did not agree, and notes on those that were never compared."""
    found, notes = [], []
    for value in values:
        groups: dict[tuple, list[tuple[str, dict, list[int]]]] = {}
        for screen in screens:
            for shown, box in _find(value, screen["texts"]):
                key = (screen["persona"], None if value.whole_run else screen["test"])
                groups.setdefault(key, []).append((shown, screen, box))
        if not groups:
            notes.append(f'The value "{value.name}" was not on any screen, so it was not checked.')
        elif all(len({s["id"] for _, s, _ in places}) < 2 for places in groups.values()):
            notes.append(f'The value "{value.name}" was on only one screen, so there was nothing to compare it with.')
        missing = {s["persona"] for s in screens} - {persona for persona, _ in groups}
        if groups and missing:
            notes.append(f'The value "{value.name}" was not found for: {", ".join(sorted(str(p) for p in missing))}.')
        for places in groups.values():
            first, first_screen, _ = places[0]
            for shown, screen, box in places[1:]:
                if _plain(shown) != _plain(first):
                    detail = f"{value.name} is {first} on screen {first_screen['id']}, but {shown} here."
                    found.append(Seen("values-differ", value.name, detail, screen, box))
                    break
    return found, notes


def _find(value: Value, texts: list[dict]) -> Iterator[tuple[str, list[int]]]:
    for number, item in enumerate(texts):
        for label in value.after:
            at = item["text"].casefold().find(label.casefold())
            if at < 0:
                continue
            rest = [{**item, "text": item["text"][at + len(label):]}, *texts[number + 1:number + 1 + LOOK_AHEAD]]
            match = next(((m[0].strip(), t["box"]) for t in rest if (m := re.search(value.pattern, t["text"]))), None)
            if match:
                yield match
                break


def _plain(shown: str) -> str:
    return re.sub(r"[\s,]", "", shown).removesuffix(".00")


def text_that_stays_small(folder: Path, screens: list[dict], personas: list[dict]) -> list[Seen]:
    """Screens where most of the text did not grow for a persona who asked for larger text."""
    if not personas:
        return []
    base = min(personas, key=lambda p: p["text_size"])
    small = {key: (s, t) for s in reversed(screens) if s["persona"] == base["id"] for key, t in _numbered(s)}
    found = []
    for person in personas:
        if person["text_size"] < base["text_size"] * LARGER or person["language"] != base["language"]:
            continue
        reported: set[str] = set()
        for screen in (s for s in screens if s["persona"] == person["id"]):
            pairs = [(small[key], t) for key, t in _numbered(screen) if key in small]
            seen = _stays_small(folder, screen, pairs, reported)
            if seen:
                found.append(seen)
    return found


def _numbered(screen: dict) -> list[tuple[tuple, dict]]:
    """Each text with a key. In a browser it tells apart the same words in two places, such as a menu and a heading."""
    if not all("size" in t for t in screen["texts"]):
        return [((screen["test"], t["text"]), t) for t in screen["texts"]]
    total = Counter(t["text"] for t in screen["texts"])
    seen: dict[str, int] = {}
    found = []
    for item in screen["texts"]:
        seen[item["text"]] = seen.get(item["text"], 0) + 1
        found.append(((screen["test"], item["text"], seen[item["text"]], total[item["text"]]), item))
    return found


def _stays_small(folder: Path, screen: dict, pairs: list, reported: set[str]) -> Seen | None:
    fixed, compared = [], 0
    is_exact = all("size" in t for pair in pairs for t in (pair[0][1], pair[1]))  # a browser gives the size of its letters
    for (other_screen, other), item in pairs:
        if is_exact:
            compared += 1
            fixed += [item] if item["size"] / other["size"] < GROWTH else []
            continue
        before, after = _letter_height(folder, other_screen, other["box"]), _letter_height(folder, screen, item["box"])
        if before and after:
            compared += 1
            if after / before < GROWTH and not _ios_box_grew(other_screen, other["box"], screen, item["box"]):
                fixed.append(item)
    new = [t for t in fixed if t["text"] not in reported]
    if len(new) < MIN_FIXED or (len(fixed) < compared * MOSTLY and not is_exact):
        return None
    reported.update(t["text"] for t in fixed)
    names = ", ".join(f'"{t["text"]}"' for t in new[:MIN_FIXED])
    boxes = [t["box"] for t in new]
    box = [*(min(b[i] for b in boxes) for i in (0, 1)), *(max(b[i] for b in boxes) for i in (2, 3))]
    return Seen("fixed-text", new[0]["text"], f"{len(fixed)} of {compared} pieces of text stayed the same size, such as {names}.",
                screen, box)


def _ios_box_grew(before: dict, old: list[int], after: dict, new: list[int]) -> bool:
    """An iPhone counts a row's icon as part of its words. The icon hides the letters' growth, but the box shows it."""
    if after.get("platform") != "ios":
        return False
    return any((new[i + 2] - new[i]) / after["density"] >= GROWTH * (old[i + 2] - old[i]) / before["density"] for i in (0, 1))


def _letter_height(folder: Path, screen: dict, box: list[int]) -> float | None:
    """Height of the letters in one line of text, in dp, or None if there is more than one line."""
    with Image.open(folder / screen["file"]) as image:
        height = pixels.one_line_height(image, Box(*box))
    return height / screen["density"] if height else None


def text_not_translated(screens: list[dict], personas: list[dict], app_name: str = "") -> list[Seen]:
    """Text that a persona with another language sees in the first persona's language."""
    if not personas:
        return []
    base = personas[0]
    known = {t["text"] for s in screens if s["persona"] == base["id"] for t in s["texts"]
             if len(WORD.findall(t["text"])) >= 2 and t["text"].casefold() != app_name.casefold()}
    found = []
    for person in personas:
        if not person["language"] or person["language"] == base["language"] or person["notes"]:
            continue
        places: dict[str, tuple[dict, list[int]]] = {}
        every: set[str] = set()
        for screen in (s for s in screens if s["persona"] == person["id"] and not s.get("is_broken")):
            for item in screen["texts"]:
                if len(WORD.findall(item["text"])) >= 2:
                    every.add(item["text"])
                    if item["text"] in known:
                        places.setdefault(item["text"], (screen, item["box"]))
        if len(every) >= MIN_TEXTS and len(places) >= len(every) * NOT_TRANSLATED_APP:
            screen = next(iter(places.values()))[0]
            whole = [0, 0, screen["width"], screen["height"]]
            detail = f"The app does not seem to be translated into this language ({person['language']})."
            found.append(Seen("untranslated", "", detail, screen, whole))
        else:
            end = f'is not translated for someone who chose "{person["language"]}".'
            found += [Seen("untranslated", text, f'"{text}" {end}', *place) for text, place in places.items()]
    return found
