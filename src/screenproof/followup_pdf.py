"""Builds the short follow-up PDF: what changed since an earlier run, with pictures side by side."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import MethodReturnValue
from fpdf.fonts import FontFace

from . import annotate
from .followup import DISMISSED, FIXED, GONE, LOOK, NEW, STILL, UNCHECKED, FollowUp, Row, Shot
from .paper import AMBER, BODY, BOTTOM, GREEN, GREY, INK, MARGIN, PALE, RED, area, fit, heading, new_pdf, paragraph, picture

BLUE, PALE_BLUE, BLUE_LINE = (20, 66, 150), (237, 242, 252), (184, 200, 230)
NAMES = {STILL: ("Still there", RED), NEW: ("New", RED), LOOK: ("Needs a look", AMBER), UNCHECKED: ("Not checked", AMBER),
         GONE: ("Not seen", GREEN), FIXED: ("Fixed", GREEN), DISMISSED: ("False alarm", GREY)}
RESULTS = {"Passed": GREEN, "Failed": RED, "Not run": AMBER}
FOLDER = "compared"
MOST_PAIRS = 12
GAP, BETWEEN = 8, 4  # between two pairs, and between the two pictures of a pair
HIGH = 78
LABEL = 6
LINE_HEIGHT = 5


@dataclass(frozen=True)
class Pair:
    numbers: tuple[int, ...]
    rows: tuple[Row, ...]
    before: dict
    now: dict


def build(folder: Path, results: dict, follow_up: FollowUp, target: Path) -> Path:
    when, was = _day(results["date"]), _day(follow_up.old["date"])
    pdf = new_pdf(f"{results['app']} follow-up report", f"{results['app']} · follow-up report · {when}")
    paragraph(pdf, f"{results['app']}: what changed", BLUE, 20, "B")
    pdf.ln(1)
    since = f"the report of {was}" if was != when else f"the {_time(follow_up.old['date'])} report of the same day"
    paragraph(pdf, f"{when} · follow-up to {since} · {', '.join(results['devices'])}", GREY, 9)
    pdf.ln(3)
    _points(pdf, results["summary"].splitlines() if results.get("summary") else _summary(follow_up))
    _tests(pdf, follow_up, was, when)
    _faults(pdf, follow_up)
    _pictures(pdf, folder, follow_up, results)
    _list(pdf, "Also checked", results.get("also_checked", []))
    _list(pdf, "Flagged but not real", [f"{f['title']}{': ' + f['text'] if f['text'] else ''}. {f['reason']}"
                                        for f in results.get("dismissed", [])])
    _list(pdf, "Still to check", _still_to_check(results, follow_up))
    _list(pdf, "Next steps", results.get("next_steps", []))
    pdf.ln(3)
    paragraph(pdf, "Every screen and every fault of this run is in report.pdf.", GREY, 8.5)
    pdf.output(str(target))
    return target


def _day(date: str) -> str:
    when = datetime.fromisoformat(date)
    return f"{when.day} {when:%B %Y}"


def _time(date: str) -> str:
    return f"{datetime.fromisoformat(date):%H:%M}"


def _summary(follow_up: FollowUp) -> list[str]:
    """The main numbers, for a run that nobody has summed up."""
    total = len(follow_up.tests)
    passed = [sum(getattr(t, side) == "Passed" for t in follow_up.tests) for side in ("now", "before")]
    counts = [(sum(r.status in statuses for r in follow_up.rows), words) for statuses, words in (
        ((STILL,), "still there"), ((NEW,), "new"), ((FIXED,), "fixed"), ((GONE,), "no longer seen"),
        ((LOOK, UNCHECKED), "not settled, as this run could not check them"), ((DISMISSED,), "found to be a false alarm"))]
    lines = [f"{passed[0]} of {total} tests passed. In the earlier run it was {passed[1]}."]
    said = ", ".join(f"{number} {words}" for number, words in counts if number)
    return [*lines, f"Faults: {said}." if said else "Neither run found a fault of high or medium severity."]


def _points(pdf: FPDF, lines: Sequence[str]) -> None:
    text = "\n".join(f"•  {line}" for line in lines if line.strip())
    pdf.set_font("Body", size=10)
    inside = BODY - 8
    high = pdf.multi_cell(inside, LINE_HEIGHT + 0.4, text, align="L", dry_run=True, output=MethodReturnValue.HEIGHT) + 6
    top = pdf.get_y()
    if top + high < pdf.h - BOTTOM:  # a summary longer than the page goes without its box
        pdf.set_fill_color(*PALE_BLUE)
        pdf.set_draw_color(*BLUE_LINE)
        pdf.rect(MARGIN, top, BODY, high, style="DF")
    pdf.set_xy(MARGIN + 4, top + 3)
    pdf.set_text_color(*INK)
    pdf.multi_cell(inside, LINE_HEIGHT + 0.4, text, align="L", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)


Cell = str | tuple[str, tuple[int, int, int]]


def _table(pdf: FPDF, headings: Sequence[str], widths: Sequence[float], rows: Sequence[Sequence[Cell]]) -> None:
    pdf.set_font("Body", size=8.5)
    pdf.set_text_color(*INK)
    pdf.set_draw_color(*BLUE_LINE)
    pdf.set_fill_color(255)
    pdf.set_x(MARGIN)
    with pdf.table(col_widths=tuple(widths), width=BODY, align="LEFT", text_align="LEFT", borders_layout="HORIZONTAL_LINES",
                   line_height=4.4, padding=1.1, headings_style=FontFace(emphasis="B", color=INK),
                   cell_fill_color=PALE, cell_fill_mode="ROWS") as table:
        for cells in (headings, *rows):
            row = table.row()
            for cell in cells:
                text, colour = cell if isinstance(cell, tuple) else (cell, None)
                row.cell(text, style=FontFace(color=colour, emphasis="B") if colour else None)
    pdf.ln(2)


def _tests(pdf: FPDF, follow_up: FollowUp, was: str, when: str) -> None:
    if not follow_up.tests:
        return
    heading(pdf, "The tests", 40, BLUE)
    was, when = (was, when) if was != when else ("Before", "Now")
    # A column that nobody filled in is left out.
    columns = [("Test", 50, [t.name for t in follow_up.tests]),
               ("What it covers", 40, [t.tested for t in follow_up.tests]),
               (was, 26, [(t.before, RESULTS[t.before]) if t.before != "Passed" else t.before for t in follow_up.tests]),
               (when, 26, [(t.now, RESULTS[t.now]) for t in follow_up.tests]),
               ("Notes", 48, [t.note for t in follow_up.tests])]
    columns = [c for c in columns if any(c[2])]
    _table(pdf, [c[0] for c in columns], [c[1] for c in columns], list(zip(*(c[2] for c in columns), strict=True)))


def _faults(pdf: FPDF, follow_up: FollowUp) -> None:
    heading(pdf, "What was wrong, and now", 40, BLUE)
    if not follow_up.rows:
        paragraph(pdf, "Neither run found a fault of high or medium severity.")
    else:
        _table(pdf, ["", "Problem", "Before", "Now", ""], [8, 66, 34, 25, 45],
               [[str(number), row.problem, row.before, NAMES[row.status], row.now]
                for number, row in enumerate(follow_up.rows, 1)])
    if any(row.status == GONE for row in follow_up.rows):
        paragraph(pdf, "“Not seen” means that this run reached the same screen at the same size and the check did not find the "
                       "fault again. One clean run does not prove that a fault which comes and goes is fixed.", GREY, 8.5)
        pdf.ln(1)
    if follow_up.small:
        counts = [f"{follow_up.small[status]} {NAMES[status][0].lower()}" for status in NAMES if status in follow_up.small]
        paragraph(pdf, f"Smaller points: {', '.join(counts)}.", GREY, 8.5)


def pairs(follow_up: FollowUp, results: dict) -> list[Pair]:
    """Rows with a picture from both runs. Faults on the same two phone screens share one pair.

    On a wide screen each fault has its own, as the whole screen would be too small to read."""
    old, new = ({s["id"]: s for s in run["screens"]} for run in (follow_up.old, results))
    groups: dict[tuple[str, str, int], list[tuple[int, Row]]] = {}
    for number, row in enumerate(follow_up.rows, 1):
        if row.before_shot and row.now_shot:
            was, now = row.before_shot.screen, row.now_shot.screen
            own = number if _is_wide(old[was], new[now]) else 0
            groups.setdefault((was, now, own), []).append((number, row))
    return [Pair(tuple(n for n, _ in group), tuple(r for _, r in group), old[was], new[now])
            for (was, now, _), group in groups.items()]


def _pictures(pdf: FPDF, folder: Path, follow_up: FollowUp, results: dict) -> None:
    every = pairs(follow_up, results)
    ready = [p for p in every if (follow_up.earlier / p.before["file"]).is_file() and (folder / p.now["file"]).is_file()]
    shown = ready[:MOST_PAIRS]
    if not every:
        return
    heading(pdf, "Before and after", HIGH + 40, BLUE)
    paragraph(pdf, "The same step of the same test in both runs, unless a reviewer chose the pictures. Red marks a fault. "
                   "Green marks where one used to be.", GREY, 9)
    pdf.ln(3)
    for line in _lines(shown):
        _line(pdf, folder, follow_up.earlier, line)
    if len(ready) > len(shown):
        paragraph(pdf, f"{len(ready) - len(shown)} more pairs are not shown.", GREY, 8.5)
    if len(every) > len(ready):
        paragraph(pdf, f"{len(every) - len(ready)} pairs are missing, because a picture is no longer in its folder.", AMBER, 8.5)


def _is_wide(*screens: dict) -> bool:
    return any(s["width"] > s["height"] for s in screens)


def _lines(shown: Sequence[Pair]) -> list[list[Pair]]:
    """Two pairs of phone screens to a line, or one pair of wide ones."""
    lines: list[list[Pair]] = []
    for pair in shown:
        if lines and len(lines[-1]) == 1 and not any(_is_wide(p.before, p.now) for p in (pair, lines[-1][0])):
            lines[-1] = [*lines[-1], pair]
        else:
            lines.append([pair])
    return lines


def _line(pdf: FPDF, folder: Path, earlier: Path, line: Sequence[Pair]) -> None:
    room = BODY if _is_wide(line[0].before, line[0].now) else (BODY - GAP) / 2
    captions = [_caption(pair) for pair in line]
    pdf.set_font("Body", size=8.5)
    under = max(pdf.multi_cell(room, 4.4, c, align="C", dry_run=True, output=MethodReturnValue.HEIGHT) for c in captions)
    drawn = [_images(folder, earlier, pair, (room - BETWEEN) / 2) for pair in line]
    high = max(size[1] for images in drawn for _, size in images)
    if pdf.get_y() + LABEL + high + under + 6 > pdf.h - BOTTOM:
        pdf.add_page()
    top = pdf.get_y()
    for place, (images, caption) in enumerate(zip(drawn, captions, strict=True)):
        left, each = MARGIN + place * (room + GAP), (room - BETWEEN) / 2
        for side, (name, colour, (image, (width, height))) in enumerate(
                zip(("Before", "Now"), (RED, GREEN), images, strict=True)):
            x = left + side * (each + BETWEEN)
            pdf.set_font("Body", "B", 9)
            pdf.set_text_color(*colour)
            pdf.set_xy(x, top)
            pdf.cell(each, LABEL - 1, name, align="C")
            pdf.image(image, x + (each - width) / 2, top + LABEL, width, height)
            pdf.set_draw_color(*BLUE_LINE)
            pdf.rect(x + (each - width) / 2, top + LABEL, width, height)
        pdf.set_font("Body", size=8.5)
        pdf.set_text_color(*INK)
        pdf.set_xy(left, top + LABEL + high + 1.5)
        pdf.multi_cell(room, 4.4, caption, align="C")
    pdf.set_xy(MARGIN, top + LABEL + high + under + 6)


def _caption(pair: Pair) -> str:
    if len(pair.rows) == 1:
        row = pair.rows[0]
        return f"{pair.numbers[0]}. {row.problem}. {NAMES[row.status][0]}."
    numbers = ", ".join(str(n) for n in pair.numbers[:-1]) + f" and {pair.numbers[-1]}"
    return f"{numbers}. After: {pair.now['step']}."


def _images(folder: Path, earlier: Path, pair: Pair, most_wide: float) -> list[tuple]:
    """Both pictures, marked, and cut to the same part of the screen when they are wide and the same size."""
    was = [r.before_shot.box for r in pair.rows if r.before_shot and r.before_shot.box and r.status != NEW]
    name = f"{pair.numbers[0]:02d}-{pair.before['id']}-{pair.now['id']}"
    before = annotate.mark(earlier / pair.before["file"], was, folder / FOLDER / f"{name}-before.png")
    faults = [box for r in pair.rows if r.status in (STILL, NEW) and (box := _box(r.now_shot))]
    healed = [box for r in pair.rows if r.status in (GONE, FIXED) and (box := _box(r.now_shot))]
    now = annotate.mark(folder / pair.now["file"], healed, folder / FOLDER / f"{name}-now.png", annotate.GREEN)
    now = annotate.mark(now, faults, now)
    is_same_size = all(pair.before[k] == pair.now[k] for k in ("width", "height"))
    boxes = [was + faults + healed] * 2 if is_same_size else [was, faults + healed]
    return [_cut(path, screen, part, most_wide)
            for path, screen, part in zip((before, now), (pair.before, pair.now), boxes, strict=True)]


def _box(shot: Shot | None) -> list[int] | None:
    return shot.box if shot else None


def _cut(path: Path, screen: dict, boxes: list[list[int]], most_wide: float) -> tuple:
    part = area(screen, boxes)
    return picture(path, view=part), fit(part[2] - part[0], part[3] - part[1], most_wide, HIGH)


def _still_to_check(results: dict, follow_up: FollowUp) -> list[str]:
    lines = [*results.get("not_tested", []), *follow_up.notes]
    unsettled = [str(n) for n, r in enumerate(follow_up.rows, 1) if r.status in (LOOK, UNCHECKED)]
    if unsettled:
        lines.append(f"Not settled by this run, from the table above: {', '.join(unsettled)}.")
    if not results.get("reviewer"):
        lines.append("Nobody has reviewed this run yet. Automatic checks can raise false alarms and miss faults.")
    return lines


def _list(pdf: FPDF, title: str, lines: Sequence[str]) -> None:
    if not lines:
        return
    heading(pdf, title, 30, BLUE)
    for line in lines:
        paragraph(pdf, f"•  {line}", size=9.5)
        pdf.ln(0.8)
