"""The page, fonts and pictures that every PDF shares."""

from __future__ import annotations

import io
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from PIL import Image

FONTS = Path(__file__).parent / "fonts"
INK, GREY, PALE, LINE = (28, 32, 38), (96, 104, 114), (244, 245, 247), (214, 218, 223)
GREEN, RED, AMBER = (22, 122, 72), (190, 24, 24), (168, 98, 0)
MARGIN = 16
PAGE_WIDTH = 210
BODY = PAGE_WIDTH - 2 * MARGIN
BOTTOM = 18
WIDE_VIEW = 0.45  # share of a wide screen printed round a fault
PICTURE_PIXELS = 1100


class _Pdf(FPDF):
    footer_text = ""

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("Body", size=8)
        self.set_text_color(*GREY)
        self.cell(BODY / 2, 5, self.footer_text)
        self.cell(BODY / 2, 5, f"Page {self.page_no()} of {{nb}}", align="R")


def new_pdf(title: str, footer: str) -> FPDF:
    pdf = _Pdf(format="A4")
    pdf.footer_text = footer
    pdf.add_font("Body", "", FONTS / "DejaVuSans.ttf")
    pdf.add_font("Body", "B", FONTS / "DejaVuSans-Bold.ttf")
    pdf.set_text_shaping(True)  # joins Arabic letters and puts them in the right order
    pdf.set_title(title)
    pdf.set_margins(MARGIN, MARGIN, MARGIN)
    pdf.set_auto_page_break(True, BOTTOM)
    pdf.add_page()
    return pdf


def heading(pdf: FPDF, text: str, room: float = 30, colour=INK) -> None:
    if pdf.get_y() + room > pdf.h - BOTTOM:
        pdf.add_page()
    pdf.ln(5)
    pdf.set_font("Body", "B", 14)
    pdf.set_text_color(*colour)
    pdf.multi_cell(BODY, 8, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1)


def paragraph(pdf: FPDF, text: str, colour=INK, size: float = 10, style: str = "", width: float = BODY) -> None:
    left = pdf.get_x()
    pdf.set_font("Body", style, size)
    pdf.set_text_color(*colour)
    pdf.multi_cell(width, size * 0.52, text, align="L", new_x=XPos.LEFT, new_y=YPos.NEXT)
    pdf.set_x(left)


def fit(width: int, height: int, most_wide: float, most_high: float) -> tuple[float, float]:
    scale = min(most_wide / width, most_high / height)
    return width * scale, height * scale


def area(screen: dict, boxes: list[list[int]]) -> tuple[int, int, int, int]:
    """The part of the picture to print: all of a phone screen, or the area round the fault on a wide one."""
    width, height = screen["width"], screen["height"]
    if width <= height or not boxes:
        return 0, 0, width, height
    left, top = min(b[0] for b in boxes), min(b[1] for b in boxes)
    right, bottom = max(b[2] for b in boxes), max(b[3] for b in boxes)
    share = min(1, max(WIDE_VIEW, (right - left) / width * 1.2, (bottom - top) / height * 1.2))
    wide, high = round(width * share), round(height * share)
    x = min(max(0, round((left + right - wide) / 2)), width - wide)
    y = min(max(0, round((top + bottom - high) / 2)), height - high)
    return x, y, x + wide, y + high


def picture(path: Path, pixels: int = PICTURE_PIXELS, view: tuple[int, int, int, int] | None = None) -> io.BytesIO:
    with Image.open(path) as image:
        copy = image.convert("RGB")
    if view:
        copy = copy.crop(view)
    copy.thumbnail((pixels, pixels))
    out = io.BytesIO()
    copy.save(out, "JPEG", quality=85)
    out.seek(0)
    return out
