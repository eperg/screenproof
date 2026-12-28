"""Writes report.md: what happened to each person, in words, from the recorded results."""

from __future__ import annotations

import re
from pathlib import Path

from .personas import STATE_WARNING, screen_of, seen_as
from .report import LEVEL_ORDER, explored_lines

EVERYONE = {"id": None, "name": "All tests", "about": "", "settings": "", "notes": []}
WEB = {**EVERYONE, "name": "Web tests"}


def build(folder: Path, results: dict, target: Path) -> Path:
    lines = [f"# {_plain(results['app'])} test report", "",
             f"{results['date'][:10]}, {_plain(', '.join(results['devices']))}", ""]
    if results.get("summary"):
        lines += [part for line in results["summary"].splitlines() if line.strip() for part in (_plain(line), "")]
    if results["stopped"]:
        lines += [f"**The run stopped early.** {_plain(results['stopped'])}", ""]
    for person in people(results):
        lines += _person(person, results)
    lines += _faults(folder, results)
    lines += [f"- {_plain(note)}" for note in results.get("value_notes", [])] + [""] if results.get("value_notes") else []
    lines += ["## How this was written", "",
              "From the recorded steps and automatic checks. "
              "Each person is a set of phone or browser settings, not an AI or a real tester.",
              *([STATE_WARNING] if results.get("personas") else []),
              *([] if results.get("reviewer") else ["Nobody has reviewed the findings yet, so some may be false alarms."]), ""]
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


def people(results: dict) -> list[dict]:
    """The personas of a run, and an entry for tests that ran without one."""
    personas = results.get("personas", [])
    if not personas:
        return [EVERYONE]
    return [*([WEB] if any(t.get("persona") is None for t in results["tests"]) else []), *personas]


def _person(person: dict, results: dict) -> list[str]:
    tests = [t for t in results["tests"] if t.get("persona") == person["id"]]
    lines = [f"## {_plain(person['name'])}", ""]
    if person["settings"]:
        lines += [f"{_plain(person['about'])} Set to {person['settings']}.".strip(), ""]
    lines += [f"Completed {sum(t['ok'] for t in tests)} of {len(tests)} tests.", ""]
    lines += [line for test in tests for line in _journey(test)]
    lines += [f"- {_plain(note)}" for note in person["notes"]]
    mine = [f for f in results["findings"] if person["id"] in f.get("seen_by", {}) and f["kind"] != "failed-step"]
    if mine:
        serious = sum(f["severity"] != "low" for f in mine)
        lines += ["", f"Met {_count(serious, 'fault')} and {_count(len(mine) - serious, 'smaller point')}."]
    return [*lines, ""]


def _journey(test: dict) -> list[str]:
    if test.get("explored"):
        return [f"- **{_plain(test['name'])}:** {_plain(' '.join(explored_lines(test)))}"]
    done = sum(s["ok"] for s in test["steps"])
    if test["ok"]:
        return [f"- **{_plain(test['name'])}:** finished all {test['steps_total']} steps in {test['seconds']} s."]
    where = f" It stopped at *{_plain(test['steps'][-1]['label'])}*." if test["steps"] else ""
    return [f"- **{_plain(test['name'])}:** did not finish. {done} of {test['steps_total']} steps worked.{where} "
            f"{_plain(test['failure'])}"]


def _faults(folder: Path, results: dict) -> list[str]:
    lines = ["## Faults", ""]
    if not results["findings"]:
        return [*lines, "The checks found none on the screens these tests visited.", ""]
    screens = {s["id"]: s for s in results["screens"]}
    for finding in sorted(results["findings"], key=lambda f: LEVEL_ORDER[f["severity"]]):
        subject = f": {_plain(finding['text'])}" if finding["text"] else ""
        lines += [f"### {_plain(finding['title'])}{subject}", "",
                  f"{finding['severity'].capitalize()}. {_plain(finding['detail'])} {seen_as(finding, results)}".strip(), ""]
        lines += _pictures(folder, finding, results, screens)
    return lines


def _pictures(folder: Path, finding: dict, results: dict, screens: dict) -> list[str]:
    """Links to the marked picture, and to the same fault as each other person saw it."""
    screen = screens.get(finding["screen"])
    if screen is None:
        return []
    marked = f"marked/{finding['id']}-{screen['id']}.png"
    links = [f"[Screen {screen['id']}]({marked if (folder / marked).exists() else screen['file']})"]
    for person in results.get("personas", []):
        other = screens.get(screen_of(finding, person["id"]))
        if other and other["id"] != screen["id"]:
            links.append(f"[{_plain(person['name'])}, screen {other['id']}]({other['file']})")
    return [", ".join(links), ""]


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _plain(text: str) -> str:
    """Text from an app or a flow, with nothing in it that Markdown would act on."""
    return re.sub(r"([\\`*_\[\]<>#|!])", r"\\\1", re.sub(r"\s+", " ", str(text)))
