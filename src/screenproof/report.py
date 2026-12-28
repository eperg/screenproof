"""Builds the PDF report from results.json and the screenshots."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from . import annotate
from .paper import (
    AMBER,
    BODY,
    GREEN,
    GREY,
    INK,
    LINE,
    MARGIN,
    PAGE_WIDTH,
    PALE,
    RED,
    area,
    fit,
    heading,
    new_pdf,
    paragraph,
    picture,
)
from .personas import STATE_WARNING, seen_as

LEVEL_COLOURS = {"high": RED, "medium": AMBER, "low": GREY}
LEVEL_ORDER = {"high": 0, "medium": 1, "low": 2}
SHOT_HEIGHT = 92
SHOT_WIDTH = 78
MAX_SCREENS = 40
GROUPED = ("cut-off", "no-name", "low-contrast", "untranslated")  # shown together when on the same screen


def build(folder: Path, results: dict, target: Path) -> Path:
    pdf = new_pdf(f"{results['app']} test report", f"{results['app']}, checked with {results['tool']}")
    groups = group_findings(results["findings"])
    _cover(pdf, results, groups)
    _personas(pdf, results)
    _tests(pdf, results)
    _explored(pdf, results)
    _issues(pdf, folder, results, groups)
    _small_points(pdf, [f for f in results["findings"] if f["severity"] == "low" and f["kind"] != "review"], results)
    _dismissed(pdf, results.get("dismissed", []))
    _limits(pdf, results)
    _screens(pdf, folder, results["screens"])
    pdf.output(str(target))
    return target


def group_findings(findings: list[dict]) -> list[list[dict]]:
    """Findings worth a picture, with the same fault on the same screen kept together."""
    groups: dict[tuple, list[dict]] = {}
    for finding in findings:
        if finding["severity"] == "low" and finding["kind"] != "review":
            continue
        same = (finding["screen"], finding["kind"]) if finding["kind"] in GROUPED else finding["id"]
        groups.setdefault(same, []).append(finding)
    return sorted(groups.values(), key=lambda g: LEVEL_ORDER[g[0]["severity"]])


def _cover(pdf: FPDF, results: dict, groups: list) -> None:
    paragraph(pdf, results["app"], size=24, style="B")
    pdf.ln(1)
    when = datetime.fromisoformat(results["date"])
    paragraph(pdf, f"Test report, {when.day} {when:%B %Y, %H:%M}", GREY, 11)
    paragraph(pdf, "Tested on " + ", ".join(results["devices"]), GREY, 11)
    pdf.ln(5)
    passed = sum(t["ok"] for t in results["tests"])
    total = len(results["tests"])
    faults = sum(f["kind"] != "failed-step" for g in groups for f in g)
    small = sum(f["severity"] == "low" and f["kind"] != "review" for f in results["findings"])
    tiles = [(f"{passed} of {total}", "tests passed", GREEN if passed == total else RED),
             (str(faults), "faults on screen", AMBER if faults else GREEN),
             (str(small), "smaller points", GREY),
             (str(len(results["screens"])), "screens checked", INK)]
    top, width = pdf.get_y(), (BODY - 9) / 4
    for number, (value, label, colour) in enumerate(tiles):
        x = MARGIN + number * (width + 3)
        pdf.set_fill_color(*PALE)
        pdf.rect(x, top, width, 22, style="F")
        pdf.set_xy(x, top + 3)
        pdf.set_font("Body", "B", 16)
        pdf.set_text_color(*colour)
        pdf.cell(width, 9, value, align="C")
        pdf.set_xy(x, top + 13)
        pdf.set_font("Body", size=8.5)
        pdf.set_text_color(*GREY)
        pdf.cell(width, 5, label, align="C")
    pdf.set_xy(MARGIN, top + 26)
    if results.get("summary"):
        heading(pdf, "Summary")
        paragraph(pdf, results["summary"])


def _personas(pdf: FPDF, results: dict) -> None:
    if not results.get("personas"):
        return
    heading(pdf, "Personas", 45)
    paragraph(pdf, "Each test was run once for each person below, with the phone or browser set up their way. "
                    "They are settings, not AI or real testers.", GREY, 9)
    pdf.ln(2)
    for person in results["personas"]:
        if pdf.get_y() > pdf.h - 45:
            pdf.add_page()
        tests = [t for t in results["tests"] if t["persona"] == person["id"]]
        faults = sum(person["id"] in f["seen_by"] and f["kind"] != "failed-step" and f["severity"] != "low"
                     for f in results["findings"])
        paragraph(pdf, f"{person['name']}: {sum(t['ok'] for t in tests)} of {len(tests)} tests passed, "
                        f"{faults} fault{'' if faults == 1 else 's'} seen", style="B")
        paragraph(pdf, f"{person['about']} Set to {person['settings']}.".strip(), size=9)
        for note in person["notes"]:
            paragraph(pdf, note, AMBER, 9)
        pdf.ln(2)


def _tests(pdf: FPDF, results: dict) -> None:
    heading(pdf, "Tests")
    names = {p["id"]: p["name"] for p in results.get("personas", [])}
    for test in results["tests"]:
        person = names.get(test.get("persona"))
        if pdf.get_y() > pdf.h - 36:
            pdf.add_page()
        done = sum(s["ok"] for s in test["steps"])
        pdf.set_font("Body", "B", 10)
        pdf.set_text_color(*(GREEN if test["ok"] else RED))
        pdf.cell(18, 6, "Pass" if test["ok"] else "Fail")
        pdf.set_text_color(*INK)
        pdf.set_font("Body", size=10)
        title = f"{test['name']}, as {person}" if person else test["name"]
        pdf.multi_cell(BODY - 18 - 48, 6, title, align="L", new_x=XPos.RIGHT, new_y=YPos.TOP, max_line_height=6)
        pdf.set_text_color(*GREY)
        pdf.set_font("Body", size=8.5)
        pdf.cell(48, 6, f"{done} of {test['steps_total']} steps, {test['seconds']} s", align="R",
                 new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        if test["failure"]:
            pdf.set_x(MARGIN + 18)
            where = f"Stopped at {test['steps'][-1]['label']}. " if test["steps"] and not test.get("explored") else ""
            paragraph(pdf, where + test["failure"], RED, 9, width=BODY - 18)
            pdf.set_x(MARGIN)
        pdf.set_draw_color(*LINE)
        pdf.line(MARGIN, pdf.get_y() + 1, PAGE_WIDTH - MARGIN, pdf.get_y() + 1)
        pdf.ln(2.5)


MOST_NAMED = 5


def explored_lines(test: dict) -> list[str]:
    """What the explorer did and, as important, what it did not."""
    seen, about = len({s["screen"] for s in test["steps"] if s["screen"]}), test["explored"]
    screens = f"{seen} screen{'' if seen == 1 else 's'}"
    if about.get("looks_only"):
        lines = [f"Looked at {screens} without pressing anything. {about['why_it_ended']}",
                 "Analytics and adverts were left out, so that these visits are not counted."]
        if about["not_pressed"]:
            lines.append(f"Buttons that were not pressed: {about['not_pressed']}.")
    else:
        lines = [f"Saw {screens} in {about['taps']} taps. {about['why_it_ended']}"]
    if about["left_alone"]:
        verb = "opened" if about.get("looks_only") else "tapped"
        lines.append(f"Not {verb}, because of what they may do: " + ", ".join(about["left_alone"]) + ".")
    if about["unnamed"]:
        lines.append(f"Not tapped, because they have no name: {about['unnamed']}.")
    if about.get("covered"):
        lines.append(f"Not tapped, because another button covers them: {about['covered']}.")
    if about.get("other_sites"):
        lines.append(f"Links to other sites, an email or a phone call, which were not opened: {about['other_sites']}.")
    if about.get("refused"):
        after = ", ".join(about["refused_after"][:MOST_NAMED]) or "opening a page"
        more = len(about["refused"]) - MOST_NAMED
        stopped = ", ".join(about["refused"][:MOST_NAMED]) + (f" and {more} more" if more > 0 else "")
        lines.append(f"Requests stopped because they could change something: {stopped}. They came after: {after}.")
    if about.get("unknown_languages"):
        lines.append("Pages where nothing was tapped, as it has no risky words for their language: "
                     + ", ".join(about["unknown_languages"]) + ".")
    away = "Led to another site or a new window" if test.get("is_web") else "Opened another app"
    if about["opened_other_apps"]:
        lines.append(f"{away}, which was not checked: " + ", ".join(about["opened_other_apps"]) + ".")
    if about["not_reached"]:
        lines.append(f"Seen but not tried, because the app had moved on or the way back was lost: {about['not_reached']}.")
    return lines


def _explored(pdf: FPDF, results: dict) -> None:
    tests = [t for t in results["tests"] if t.get("explored")]
    if not tests:
        return
    names = {p["id"]: p["name"] for p in results.get("personas", [])}
    heading(pdf, "What the explorer did", 45)
    for test in tests:
        person = names.get(test.get("persona"))
        if person:
            paragraph(pdf, f"As {person}", style="B")
        for line in explored_lines(test):
            paragraph(pdf, line, size=9)
        pdf.ln(2)


def _issues(pdf: FPDF, folder: Path, results: dict, groups: list[list[dict]]) -> None:
    heading(pdf, "Problems found", SHOT_HEIGHT + 24 if groups else 30)
    if not groups:
        paragraph(pdf, "None of the checks found a problem on the screens these tests visited.")
        return
    screens = {s["id"]: s for s in results["screens"]}
    for number, group in enumerate(groups, 1):
        _issue(pdf, folder, number, group, screens.get(group[0]["screen"]), results)


def _issue(pdf: FPDF, folder: Path, number: int, group: list[dict], screen: dict | None, results: dict) -> None:
    first = group[0]
    if pdf.get_y() + (SHOT_HEIGHT if screen else 20) + 6 > pdf.h - 18:
        pdf.add_page()
    page, top, used = pdf.page, pdf.get_y() + 2, 0.0
    text_x = MARGIN
    if screen:
        boxes = [f["box"] for f in group if f["box"]]
        marked = annotate.mark(folder / screen["file"], boxes, folder / "marked" / f"{first['id']}-{screen['id']}.png")
        view = area(screen, boxes)
        width, used = fit(view[2] - view[0], view[3] - view[1], SHOT_WIDTH, SHOT_HEIGHT)
        pdf.image(picture(marked, view=view), MARGIN, top, width, used)
        pdf.set_draw_color(*LINE)
        pdf.rect(MARGIN, top, width, used)
        text_x = MARGIN + max(width, 50) + 6
    width = PAGE_WIDTH - MARGIN - text_x
    pdf.set_left_margin(text_x)
    pdf.set_xy(text_x, top)
    paragraph(pdf, first["severity"].upper(), LEVEL_COLOURS[first["severity"]], 8.5, "B", width)
    paragraph(pdf, f"{number}. {first['title']}", size=12, style="B", width=width)
    pdf.ln(1.5)
    for finding in group:
        if finding["kind"] == "failed-step":
            paragraph(pdf, finding["text"], width=width)
        paragraph(pdf, finding["detail"], width=width)
        pdf.ln(1)
    if screen:
        others = sorted({s for f in group for s in f["also_on"]})
        also = f" Also seen on {len(others)} other screen{'s' if len(others) != 1 else ''}." if others else ""
        paragraph(pdf, f"Screen {screen['id']}, in \"{screen['test']}\" after: {screen['step']}.{also}", GREY, 8.5, width=width)
    people = seen_as(first, results)
    if people and len(group) == 1:
        paragraph(pdf, people, GREY, 8.5, width=width)
    if first["source"] == "review":
        paragraph(pdf, "Found by the reviewer, not by an automatic check.", GREY, 8.5, width=width)
    pdf.set_left_margin(MARGIN)
    pdf.set_x(MARGIN)
    if pdf.page == page:
        pdf.set_y(max(pdf.get_y(), top + used) + 5)


def _small_points(pdf: FPDF, findings: list[dict], results: dict) -> None:
    if not findings:
        return
    heading(pdf, "Smaller points")
    for finding in findings:
        name = f'"{finding["text"]}"' if finding["text"] else "A button with no name"
        paragraph(pdf, f"{finding['screen']}  {finding['title']}: {name}. {finding['detail']} "
                        f"{seen_as(finding, results)}".rstrip(), size=9)
        pdf.ln(1.2)


def _dismissed(pdf: FPDF, findings: list[dict]) -> None:
    if not findings:
        return
    heading(pdf, "Dismissed by the reviewer")
    for finding in findings:
        paragraph(pdf, f"{finding['screen']}  {finding['title']}: {finding['text']}. Reason: {finding['reason']}", GREY, 9)
        pdf.ln(1.2)


def _limits(pdf: FPDF, results: dict) -> None:
    heading(pdf, "What this report does not cover", 45)
    lines = [*results.get("not_tested", []), "Only the screens these tests visited were checked."]
    platforms = {s["platform"] for s in results["screens"]}
    if platforms & {"ios", "web"}:
        lines.append("Button size and button names were not checked on iOS or web, "
                     "because Maestro does not say which items can be tapped.")
    if results.get("web_width_estimated"):
        lines.append("The browser could not be asked for its width, so some red boxes on web pages may be off target.")
    if results.get("personas"):
        lines.append("Personas change the phone's settings only. They cannot judge wording, prices or whether a screen makes "
                     "sense. A failed test can mean that the flow needs to scroll on a smaller or fuller screen.")
        lines.append(STATE_WARNING)
    lines += results.get("value_notes", [])
    if any(t.get("explored") for t in results["tests"]):
        lines.append("The explorer does not type anything, and does not judge what it reads.")
    if any(not t["checked_every_step"] for t in results["tests"]):
        lines.append("Some tests pass values between steps, so only their last screen was checked.")
    if not results.get("reviewer"):
        lines.append("Nobody has reviewed these findings yet. Automatic checks can raise false alarms and miss faults.")
    for line in lines:
        paragraph(pdf, f"•  {line}")
        pdf.ln(0.8)


def _screens(pdf: FPDF, folder: Path, screens: list[dict]) -> None:
    if not screens:
        return
    pdf.add_page()
    heading(pdf, "Screens checked")
    if len(screens) > MAX_SCREENS:
        paragraph(pdf, f"The first {MAX_SCREENS} of {len(screens)}. The rest are in map.html.", GREY, 9)
        pdf.ln(2)
    is_wide = any(s["width"] > s["height"] for s in screens)
    columns, high = (2, 58) if is_wide else (4, 78)
    gap = 5
    wide = (BODY - gap * (columns - 1)) / columns
    top = pdf.get_y()
    for number, screen in enumerate(screens[:MAX_SCREENS]):
        column = number % columns
        if column == 0 and number:
            top += high + 12
        if column == 0 and top + high + 12 > pdf.h - 18:
            pdf.add_page()
            top = pdf.get_y()
        x = MARGIN + column * (wide + gap)
        width, height = fit(screen["width"], screen["height"], wide, high)
        pdf.image(picture(folder / screen["file"], 640), x, top, width, height)
        pdf.set_draw_color(*LINE)
        pdf.rect(x, top, width, height)
        pdf.set_xy(x, top + height + 1)
        pdf.set_font("Body", size=7)
        pdf.set_text_color(*GREY)
        caption = f"{screen['id']}  {screen['step']}"
        while pdf.get_string_width(caption) > wide - 2 and len(caption) > 8:
            caption = caption[:-2].rstrip("…") + "…"
        pdf.cell(wide, 4, caption)
