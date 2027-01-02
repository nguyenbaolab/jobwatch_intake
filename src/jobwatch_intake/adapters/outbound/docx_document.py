"""Layer: adapters.outbound.
Role: Write the letter or the CV as a DOCX file with the same blocks the PDF has.
Depends on: the standard library, application, and pdf_document.

A DOCX file is a zip of XML, so the standard library writes it. No font is embedded: the program
that opens it draws the text, Vietnamese marks included, with its own fonts.
"""

from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape

from jobwatch_intake.adapters.outbound.pdf_document import (
    Block,
    _printable,
    cv_blocks,
    letter_blocks,
)
from jobwatch_intake.application.export_cv import CvDocument
from jobwatch_intake.application.export_letter import ExportRefused, LetterDocument

_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006"
_MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
_TYPES = (
    f'{_XML}<Types xmlns="{_PACKAGE}/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    f'<Override PartName="/word/document.xml" ContentType="{_MAIN}"/></Types>'
)
_RELS = (
    f'{_XML}<Relationships xmlns="{_PACKAGE}/relationships"><Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/></Relationships>'
)
# A4 with 20 mm margins, in twentieths of a point.
_PAGE = (
    '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" '
    'w:bottom="1134" w:left="1134" w:header="0" w:footer="0" w:gutter="0"/></w:sectPr>'
)


def _xml_text(text: str) -> str:
    return "".join(
        char for char in _printable(text) if not ("\ud800" <= char <= "\udfff") and char < "\ufffe"
    )


def _paragraph(block: Block) -> str:
    properties = (
        '<w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial" w:eastAsia="Arial"/>'
        + ("<w:b/>" if block.bold else "")
        + '<w:sz w:val="22"/>'
    )
    lines = '<w:br/>'.join(
        f'<w:t xml:space="preserve">{escape(line)}</w:t>'
        for line in _xml_text(block.text).split("\n")
    )
    after = round(block.space_after * 300)
    return (
        f'<w:p><w:pPr><w:spacing w:after="{after}"/></w:pPr>'
        f"<w:r><w:rPr>{properties}</w:rPr>{lines}</w:r></w:p>"
    )


def render_docx(blocks: list[Block]) -> bytes:
    try:
        body = "".join(_paragraph(block) for block in blocks if block.text.strip())
        document = f'{_XML}<w:document xmlns:w="{_WORD}"><w:body>{body}{_PAGE}</w:body></w:document>'
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", _TYPES)
            archive.writestr("_rels/.rels", _RELS)
            archive.writestr("word/document.xml", document)
        return out.getvalue()
    except Exception as exc:
        raise ExportRefused(f"the DOCX could not be made ({type(exc).__name__})") from exc


class DocxLetterRenderer:
    def render(self, document: LetterDocument) -> bytes:
        return render_docx(letter_blocks(document))


class DocxCvRenderer:
    def render(self, document: CvDocument) -> bytes:
        return render_docx(cv_blocks(document))
