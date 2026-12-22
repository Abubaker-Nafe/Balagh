# Render report and management PDFs with readable Arabic/English text and bounded line wrapping.
import os
import unicodedata
from collections.abc import Iterable
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import arabic_reshaper
from bidi import get_display
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

MARGIN = 46
FONT_SIZE = 11
LINE_HEIGHT = 16


@lru_cache(maxsize=1)
def report_font() -> str:
    paths = (
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "arial.ttf",
    )
    for path in paths:
        if path.is_file():
            pdfmetrics.registerFont(TTFont("BalaghDocument", str(path)))
            return "BalaghDocument"
    raise RuntimeError("Install DejaVu Sans or Arial for multilingual report PDFs.")


# Shape and reorder Arabic text for the PDF renderer when needed.
def readable_line(text: str) -> str:
    content = "".join(
        char for char in text if unicodedata.category(char) not in ("Cc", "Cf")
    )
    if any(unicodedata.bidirectional(char) in ("AL", "R") for char in content):
        return get_display(arabic_reshaper.reshape(content))
    return content


def wrap_lines(text: str, font: str, width: float) -> Iterable[str]:
    for paragraph in text.splitlines() or [""]:
        rest = paragraph.strip()
        while rest:
            if pdfmetrics.stringWidth(readable_line(rest), font, FONT_SIZE) <= width:
                yield rest
                break
            end = 1
            while end < len(rest) and pdfmetrics.stringWidth(
                readable_line(rest[:end + 1]), font, FONT_SIZE,
            ) <= width:
                end += 1
            boundary = rest.rfind(" ", 1, end + 1)
            end = boundary if boundary > 0 else end
            yield rest[:end]
            rest = rest[end:].lstrip()


# Build the report export document from the caller's authorized data.
def report_pdf(title: str, groups: Iterable[tuple[str, Iterable[str]]]) -> bytes:
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=A4, pageCompression=1)
    pdf.setTitle(title)
    pdf.setAuthor("Balagh")
    font = report_font()
    page_width, page_height = A4
    content_width = page_width - 2 * MARGIN
    y = page_height

    def header() -> None:
        nonlocal y
        pdf.setFillColor(HexColor("#174e41"))
        pdf.setFont(font, 11)
        pdf.drawString(MARGIN, page_height - MARGIN, "Balagh")
        pdf.setFont(font, 23)
        pdf.drawString(MARGIN, page_height - MARGIN - 32, title)
        pdf.setStrokeColor(HexColor("#9eb6ac"))
        pdf.line(MARGIN, page_height - MARGIN - 48, page_width - MARGIN, page_height - MARGIN - 48)
        y = page_height - MARGIN - 76
        pdf.setFont(font, 9)
        pdf.drawString(MARGIN, MARGIN / 2, "Municipal staff")
        pdf.drawRightString(page_width - MARGIN, MARGIN / 2, str(pdf.getPageNumber()))

    def ensure_room(lines: int) -> None:
        if y - lines * LINE_HEIGHT <= MARGIN:
            pdf.showPage()
            header()

    header()
    for heading, values in groups:
        ensure_room(3)
        pdf.setFillColor(HexColor("#174e41"))
        pdf.setFont(font, 13)
        pdf.drawString(MARGIN, y, heading)
        y -= LINE_HEIGHT * 1.35
        for value in values:
            for line in wrap_lines(value, font, content_width):
                ensure_room(1)
                pdf.setFillColor(HexColor("#1e302c"))
                pdf.setFont(font, FONT_SIZE)
                drawing = readable_line(line)
                if unicodedata.bidirectional(line[0]) in ("AL", "R"):
                    pdf.drawRightString(page_width - MARGIN, y, drawing)
                else:
                    pdf.drawString(MARGIN, y, drawing)
                y -= LINE_HEIGHT
        y -= LINE_HEIGHT
    pdf.save()
    return output.getvalue()
