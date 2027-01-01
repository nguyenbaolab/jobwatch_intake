"""Layer: test.
Role: Build small PDF and DOCX files with a fictional CV in them.
Depends on: the standard library.
"""

from __future__ import annotations

import zipfile
import zlib
from pathlib import Path
from xml.sax.saxutils import escape

CV_LINES = (
    "Ada Example",
    "Location: Helsinki",
    "Years of experience: 2",
    "",
    "Summary",
    "Junior data engineer with 2 years of project work.",
    "",
    "Skills",
    "Programming: Python, SQL",
    "- Airflow",
    "",
    "Languages",
    "English good, Finnish basic",
    "",
    "Experience",
    "Example Labs Oy",
    "Built retail data pipelines with Python and SQL.",
    "",
    "Education",
    "BSc Information Systems, Example University",
)


def write_docx(path: Path, lines=CV_LINES, prefix: str = "") -> Path:
    body = "".join(
        f"<w:p><w:r><w:t xml:space='preserve'>{escape(line)}</w:t></w:r></w:p>" for line in lines
    )
    return write_docx_body(path, body, prefix)


def write_docx_body(path: Path, body: str, prefix: str = "") -> Path:
    xml = (
        f"<?xml version='1.0' encoding='UTF-8'?>{prefix}<w:document xmlns:w="
        "'http://schemas.openxmlformats.org/wordprocessingml/2006/main'>"
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", xml)
    return path


def write_pdf(path: Path, lines=CV_LINES, padding: int = 0) -> Path:
    """One page of Helvetica text. An empty line stays a gap.

    `padding` adds that many spaces to the page content, which is then compressed.
    """
    shown = []
    for line in lines:
        clean = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        shown.append(f"({clean}) Tj T*")
    stream = f"BT /F1 11 Tf 14 TL 50 780 Td {' '.join(shown)} ET".encode("latin-1")
    packing = b""
    if padding:
        stream = zlib.compress(stream + b" " * padding)
        packing = b" /Filter /FlateDecode"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d%s >>\nstream\n%s\nendstream" % (len(stream), packing, stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    path.write_bytes(bytes(out))
    return path
