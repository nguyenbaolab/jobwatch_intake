"""Layer: adapters.outbound.
Role: Lay out blocks of text on one A4 page as a PDF, with an embedded Unicode font. The letter uses it
now; another document, such as a CV, can use render_one_page with its own blocks.
Depends on: the standard library, fpdf2 (and the fontTools it installs), and application.

The font is DejaVu Sans (see fonts/LICENSE-DejaVu.txt), so Vietnamese, Finnish, and other Latin,
Greek, and Cyrillic text is drawn and can be copied out of the file. A character the font does not
have is refused rather than left blank.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from pathlib import Path

from fontTools.ttLib import TTFont
from fpdf import FPDF

from jobwatch_intake.application.export_letter import ExportRefused, LetterDocument

FONT_DIR = Path(__file__).with_name("fonts")
REGULAR = FONT_DIR / "DejaVuSans.ttf"
BOLD = FONT_DIR / "DejaVuSans-Bold.ttf"
MARGIN_MM = 20
# Tried from the largest; smaller than the last is hard to read.
SIZES = (11.0, 10.5, 10.0, 9.5, 9.0)


@dataclass(frozen=True)
class Block:
    text: str
    bold: bool = False
    # Blank space after the block, in lines of the body text.
    space_after: float = 0.0


def _printable(text: str) -> str:
    """Composed characters, without the invisible ones."""
    text = unicodedata.normalize("NFC", text).replace("\t", " ")
    return "".join(
        char for char in text if char == "\n" or unicodedata.category(char) not in ("Cc", "Cf")
    )


def _missing(text: str) -> str:
    with TTFont(REGULAR) as font:
        known = font.getBestCmap()
    return "".join(dict.fromkeys(char for char in text if char != "\n" and ord(char) not in known))


def _lay_out(blocks: list[Block], size: float, title: str) -> FPDF:
    pdf = FPDF(format="A4", unit="mm")
    pdf.set_title(title)
    pdf.set_margins(MARGIN_MM, MARGIN_MM)
    pdf.set_auto_page_break(True, margin=MARGIN_MM)
    pdf.add_font("dejavu", "", REGULAR)
    pdf.add_font("dejavu", "B", BOLD)
    pdf.add_page()
    line = size * 0.3528 * 1.4
    for block in blocks:
        pdf.set_font("dejavu", "B" if block.bold else "", size)
        # markdown stays off: the text is shown as written.
        pdf.multi_cell(0, line, block.text, align="L", new_x="LMARGIN", new_y="NEXT")
        if block.space_after:
            pdf.ln(line * block.space_after)
    return pdf


def render_one_page(blocks: list[Block], title: str) -> bytes:
    blocks = [Block(_printable(b.text), b.bold, b.space_after) for b in blocks if b.text.strip()]
    missing = _missing("".join(block.text for block in blocks))
    if missing:
        raise ExportRefused(f"the PDF font cannot draw these characters: {' '.join(missing[:10])}")
    for size in SIZES:
        pdf = _lay_out(blocks, size, _printable(title))
        if pdf.pages_count == 1:
            return bytes(pdf.output())
    raise ExportRefused("the text does not fit on one A4 page; shorten it")


class PdfLetterRenderer:
    def render(self, document: LetterDocument) -> bytes:
        paragraphs = [part for part in document.body.split("\n\n") if part.strip()]
        blocks = [
            Block(document.name, bold=True),
            Block(document.contact),
            Block(document.date, space_after=1),
            Block(document.company),
            Block(document.position, space_after=1),
            *(Block(part.strip("\n"), space_after=0.6) for part in paragraphs),
            Block(document.sign_off, space_after=0.2),
            Block(document.name),
        ]
        # The space under the header belongs to the date even when there is no contact line.
        return render_one_page(blocks, f"Cover letter - {document.name}")
