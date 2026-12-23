"""Writes map.html: every screen, step by step, with one lane for each person. It works offline and has no scripts."""

from __future__ import annotations

from html import escape
from pathlib import Path

from .written import people

STYLE = """
:root{color-scheme:light;--ink:#1c2026;--grey:#606872;--line:#d6dadf;--red:#be1818}
body{margin:0;padding:24px;font:15px/1.45 system-ui,sans-serif;color:var(--ink);background:#f4f5f7}
h1{margin:0 0 4px;font-size:26px}h2{margin:36px 0 8px;font-size:18px}p{margin:0 0 8px;color:var(--grey)}
.map{overflow-x:auto;background:#fff;border:1px solid var(--line);border-radius:8px}
table{border-collapse:separate;border-spacing:0}
th,td{padding:12px;vertical-align:top;text-align:left;border-bottom:1px solid var(--line)}
tr:last-child>*{border-bottom:0}
thead th{width:150px;min-width:150px;font-size:12px;font-weight:600;overflow-wrap:anywhere}
tbody th{position:sticky;left:0;z-index:2;min-width:130px;max-width:130px;background:#fff;border-right:1px solid var(--line)}
tbody th small{display:block;font-weight:400;color:var(--grey)}
.shot{position:relative;display:block;width:150px;border:1px solid var(--line)}
.shot img{display:block;width:100%}.shot i{position:absolute;box-sizing:border-box;border:2px solid var(--red)}
.shot:focus-visible{outline:3px solid #1f5fbf}
.grid{display:flex;flex-wrap:wrap;gap:20px;margin:0;padding:16px;list-style:none}.grid li{width:152px}
.grid b{display:block;height:36px;overflow:hidden;font-size:12px}
.full{display:none;position:fixed;inset:0;z-index:9;overflow:auto;padding:16px 24px;background:#fff}
.full:target{display:block}.full p,.full h2{margin:8px 0}.full a{margin-right:20px}
.full .shot{display:table;width:auto;margin:12px 0}.full .shot img{width:auto;max-width:100%;max-height:calc(100vh - 150px)}
.full .shot i{border-width:3px}
.note{display:block;margin-top:4px;font-size:12px;color:var(--grey)}.bad{color:var(--red);font-weight:600}
"""


def build(results: dict, target: Path) -> Path:
    marks = _marks(results["findings"])
    screens = {s["id"]: s for s in results["screens"]}
    names = {p["id"]: p for p in people(results)}
    tests: dict[tuple, list[dict]] = {}
    for test in results["tests"]:
        tests.setdefault((test["file"], test["name"]), []).append(test)
    body = "".join(_test(name, runs, names, screens, marks) for (_, name), runs in tests.items())
    for screen_id in screens:  # where to go back to, which is the first picture of the screen
        body = body.replace(f'<a class=shot href="#{screen_id}"', f'<a class=shot id="at-{screen_id}" href="#{screen_id}"', 1)
    body += "".join(_full(s, marks.get(s["id"], [])) for s in screens.values())
    title = f"{escape(results['app'])} screen map"
    target.write_text(
        f'<!doctype html><html lang="en-GB"><head><meta charset="utf-8"><title>{title}</title>'
        f'<meta name="viewport" content="width=device-width"><style>{STYLE}</style></head><body><h1>{title}</h1>'
        "<p>Read each row from left to right. Faults are marked in red where they were first seen, "
        "and counted under each picture. Select a picture to see it larger, with its faults listed.</p>"
        f'{body}</body></html>', encoding="utf-8")
    return target


def _marks(findings: list[dict]) -> dict[str, list[dict]]:
    """Faults on each screen, with the place they have on that screen if it is known."""
    marks: dict[str, list[dict]] = {}
    for finding in findings:
        for place in [*finding.get("seen_by", {}).values()] or [finding]:
            for screen_id, box in [(place["screen"], place["box"]), *((s, None) for s in place["also_on"])]:
                if screen_id and finding["kind"] != "failed-step":
                    marks.setdefault(screen_id, []).append({"box": box, "title": finding["title"], "text": finding["text"]})
    return marks


def _test(name: str, runs: list[dict], names: dict, screens: dict, marks: dict) -> str:
    if any(run.get("explored") for run in runs):
        return "".join(_gallery(name, run, names[run.get("persona")], screens, marks) for run in runs)
    longest = max((run["steps"] for run in runs), key=len)
    heads = "".join(f"<th scope=col>{number}. {escape(step['label'])}</th>" for number, step in enumerate(longest, 1))
    rows = "".join(_lane(run, names[run.get("persona")], screens, marks) for run in runs)
    return (f"<h2>{escape(name)}</h2><div class=map><table><thead><tr><td></td>{heads}</tr></thead>"
            f"<tbody>{rows}</tbody></table></div>")


def _gallery(name: str, run: dict, person: dict, screens: dict, marks: dict) -> str:
    """The explorer takes a different path each time, so its screens are shown once each, in the order they were found."""
    first: dict[str, dict] = {}
    for step in run["steps"]:
        if step["screen"]:
            first.setdefault(step["screen"], step)
    cells = "".join(f"<li><b>{escape(step['label'])}</b>{_shot(step, screens[key], marks)}</li>" for key, step in first.items())
    who = f", as {escape(person['name'])}" if person["settings"] else ""
    return f"<h2>{escape(name)}{who}</h2><p>{escape(person['settings'])}</p><ul class='map grid'>{cells}</ul>"


def _lane(run: dict, person: dict, screens: dict, marks: dict) -> str:
    result = "<small>Passed</small>" if run["ok"] else "<small class=bad>Did not finish</small>"
    cells, last = [], None
    for step in run["steps"]:
        cells.append(_cell(step, screens.get(step["screen"]), step["screen"] == last, marks))
        last = step["screen"]
    if not run["steps"]:
        cells = [f"<td>{escape(run['failure'] or '')}</td>"]
    head = f"{escape(person['name'])}<small>{escape(person['settings'])}</small>{result}"
    return f"<tr><th scope=row>{head}</th>{''.join(cells)}</tr>"


def _cell(step: dict, screen: dict | None, is_same: bool, marks: dict) -> str:
    failed = "" if step["ok"] else "<span class='note bad'>Step failed</span>"
    if screen is None:
        return f"<td>{failed}</td>"
    if is_same:
        return f"<td><span class=note>Same screen, {screen['id']}</span>{failed}</td>"
    return f"<td>{_shot(step, screen, marks)}{failed}</td>"


def _shot(step: dict, screen: dict, marks: dict) -> str:
    found = marks.get(screen["id"], [])
    count = f", <span class=bad>{len(found)} found</span>" if found else ""
    return (f'<a class=shot href="#{screen["id"]}">{_picture(screen, found, step["label"])}</a>'
            f"<span class=note>{screen['id']}{count}</span>")


def _picture(screen: dict, found: list[dict], label: str) -> str:
    boxes = "".join(_box(m, screen) for m in found if m["box"])
    return (f'<img loading=lazy src="{escape(screen["file"])}" alt="Screen {screen["id"]} after {escape(label)}">{boxes}')


def _full(screen: dict, found: list[dict]) -> str:
    """The larger view of a screen, which shows when its picture is selected."""
    faults = "".join(f"<p class=bad>{escape(_title(m))}</p>" for m in found) or "<p>No faults found on this screen.</p>"
    return (f'<section class=full id="{screen["id"]}"><a href="#at-{screen["id"]}">Back to the map</a>'
            f'<a href="{escape(screen["file"])}">Picture without marks</a>'
            f'<div class=shot>{_picture(screen, found, screen["step"])}</div>'
            f'<h2>{screen["id"]}, after {escape(screen["step"])}</h2>{faults}</section>')


def _title(mark: dict) -> str:
    return f"{mark['title']}: {mark['text']}" if mark["text"] else mark["title"]


def _box(mark: dict, screen: dict) -> str:
    x1, y1, x2, y2 = mark["box"]
    wide, high = screen["width"] / 100, screen["height"] / 100
    return (f'<i title="{escape(_title(mark))}" style="left:{x1 / wide:.2f}%;top:{y1 / high:.2f}%;'
            f'width:{(x2 - x1) / wide:.2f}%;height:{(y2 - y1) / high:.2f}%"></i>')
