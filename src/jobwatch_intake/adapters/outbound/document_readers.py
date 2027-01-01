"""Layer: adapters.outbound.
Role: Read the text of a PDF, DOCX, or plain-text file.
Depends on: the standard library, pypdf, and application.

A DOCX file is a zip of XML, so the standard library reads it. A PDF needs a parser: pypdf is
small, pure Python, and BSD licensed. Scanned pages have no text and are refused; there is no OCR.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.etree import ElementTree

from pypdf import PdfReader

from jobwatch_intake.application.import_cv import MAX_BYTES, UnreadableDocument

MAX_PAGES = 20
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _pdf(path: Path) -> str:
    try:
        reader = PdfReader(path)
        if len(reader.pages) > MAX_PAGES:
            raise UnreadableDocument(f"the PDF has more than {MAX_PAGES} pages")
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except UnreadableDocument:
        raise
    # A damaged PDF raises many unrelated types inside pypdf.
    except Exception as exc:
        raise UnreadableDocument(f"the PDF cannot be read ({type(exc).__name__})") from exc


def _docx(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > MAX_BYTES:
                raise UnreadableDocument("the document is too large")
            xml = archive.read(info)
        # Word writes UTF-8 and no document type. A type could only be used to expand entities,
        # and a NUL byte means another encoding that would hide it from this check.
        if b"<!DOCTYPE" in xml or b"\x00" in xml:
            raise UnreadableDocument("the DOCX content is not plain XML")
        root = ElementTree.fromstring(xml)
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, RuntimeError) as exc:
        raise UnreadableDocument(f"the DOCX cannot be read ({type(exc).__name__})") from exc
    return _paragraphs(root)


def _paragraphs(root: ElementTree.Element) -> str:
    """One line per paragraph. Text belongs to the nearest paragraph around it.

    One pass with its own stack: a walk per paragraph takes quadratic time when paragraphs nest.
    """
    paragraphs: list[list[str]] = []
    stack: list[tuple[ElementTree.Element, list[str] | None]] = [(root, None)]
    while stack:
        node, pieces = stack.pop()
        if node.tag == f"{_WORD}p":
            pieces = []
            paragraphs.append(pieces)
        elif pieces is not None:
            if node.tag == f"{_WORD}t":
                pieces.append(node.text or "")
            elif node.tag == f"{_WORD}tab":
                pieces.append(" ")
            elif node.tag in (f"{_WORD}br", f"{_WORD}cr"):
                pieces.append("\n")
        stack.extend((child, pieces) for child in reversed(node))
    return "\n".join("".join(pieces) for pieces in paragraphs)


class FileDocumentReader:
    def read_text(self, path: Path) -> str:
        suffix = path.suffix.lower()
        if suffix not in (".pdf", ".docx", ".txt", ".md"):
            raise UnreadableDocument("only .pdf, .docx, .txt, and .md files are read")
        try:
            if path.stat().st_size > MAX_BYTES:
                raise UnreadableDocument("the file is larger than 5 MB")
            if suffix == ".pdf":
                text = _pdf(path)
            elif suffix == ".docx":
                text = _docx(path)
            else:
                text = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            raise UnreadableDocument(f"the file cannot be read ({type(exc).__name__})") from exc
        if not text.strip():
            raise UnreadableDocument("the file holds no text (a scanned page is not read)")
        return text
