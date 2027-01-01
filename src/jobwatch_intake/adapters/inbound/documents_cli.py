"""Layer: adapters.inbound.
Role: The commands import-cv, import-html, and retrieve.
Depends on: the standard library, application, and domain.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable

from jobwatch_intake.application.import_cv import MAX_BYTES, ImportCv, UnreadableDocument
from jobwatch_intake.application.import_job_page import ImportJobPage
from jobwatch_intake.application.ports import (
    DraftRepository,
    ProfileRepository,
    UnreadableDraft,
    UnreadableProfile,
)
from jobwatch_intake.application.retrieval import IndexDocument, Retrieve
from jobwatch_intake.domain.chunking import DocumentKind
from jobwatch_intake.domain.job_posting import InvalidJobPosting
from jobwatch_intake.domain.profile import InvalidProfile

# The one person whose files are in the data directory. Nothing signs in yet.
LOCAL_USER = "user-local"


def _errors(title: str, errors: list[tuple[str, str]]) -> None:
    print(f"{title} ({len(errors)} errors):", file=sys.stderr)
    for field, reason in errors:
        print(f"  - {field}: {reason}", file=sys.stderr)


def _read_text(path: Path) -> str:
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(f"{path} is larger than 5 MB")
    return path.read_text(encoding="utf-8-sig")


def run_import_cv(argv: list[str], *, make_import: Callable[[Path], ImportCv]) -> int:
    parser = argparse.ArgumentParser(
        prog="import-cv", description="Read a PDF, DOCX, or text CV into <data>/profile.json."
    )
    parser.add_argument("file", type=Path)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--force", action="store_true", help="replace an existing profile")
    parser.add_argument("--dry-run", action="store_true", help="check the CV and write nothing")
    args = parser.parse_args(argv)
    importer = make_import(args.data)
    try:
        profile = importer.read(args.file)
    except UnreadableDocument as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except InvalidProfile as exc:
        _errors("Invalid profile", exc.errors)
        return 1
    print(f"skills: {', '.join(profile.skills)}")
    print("languages: " + ", ".join(f"{x.name} {x.level.value}" for x in profile.languages))
    print(f"years_experience: {profile.years_experience}")
    print(f"location: {profile.location}")
    print("sections: " + ", ".join(section.id for section in profile.sections))
    if args.dry_run:
        print("Nothing written.")
        return 0
    if (args.data / "profile.json").exists() and not args.force:
        print(f"{args.data / 'profile.json'} exists. Use --force to replace it.", file=sys.stderr)
        return 1
    print(f"Saved {importer.save(profile)}. Read it before you use it.")
    return 0


def run_import_html(argv: list[str], *, make_import: Callable[[Path], ImportJobPage]) -> int:
    parser = argparse.ArgumentParser(
        prog="import-html", description="Save one posting from an HTML page you saved yourself."
    )
    parser.add_argument("file", type=Path)
    parser.add_argument("--url", help="the address of the page, when the file does not say it")
    parser.add_argument("--out", type=Path, default=Path("data/jobs"))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    try:
        html = _read_text(args.file)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"Cannot read {args.file} ({type(exc).__name__}).", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    try:
        result = make_import(args.out).execute(html, url=args.url, force=args.force)
    except InvalidJobPosting as exc:
        _errors("Invalid job posting", exc.errors)
        return 1
    print(f"{'Already saved' if result.status == 'exists' else 'Saved'}: {result.path}")
    return 0


def run_retrieve(
    argv: list[str],
    *,
    make_tools: Callable[[], tuple[IndexDocument, Retrieve]],
    make_profiles: Callable[[Path], ProfileRepository],
    make_drafts: Callable[[Path], DraftRepository],
) -> int:
    parser = argparse.ArgumentParser(
        prog="retrieve",
        description="Find the parts of your CV, drafts, and notes closest to a question. "
        "Word matching only: no embedding model is used yet.",
    )
    parser.add_argument("query")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--limit", type=int, default=3)
    args = parser.parse_args(argv)
    index, retrieve = make_tools()
    try:
        for section in make_profiles(args.data / "profile.json").load().sections:
            index.execute(LOCAL_USER, section.id, DocumentKind.cv, section.text)
        drafts = make_drafts(args.data / "drafts")
        for path in sorted((args.data / "drafts").glob("*.json")):
            if path.stem.endswith("-text"):
                text = drafts.get_text(path.stem).text
            else:
                text = drafts.get(path.stem).letter.body
            index.execute(LOCAL_USER, path.stem, DocumentKind.letter, text)
        for path in sorted((args.data / "notes").glob("*.txt")):
            note = _read_text(path)
            index.execute(LOCAL_USER, f"note-{path.stem}", DocumentKind.note, note)
    except (UnreadableProfile, InvalidProfile, UnreadableDraft, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    hits = retrieve.execute(LOCAL_USER, args.query, args.limit)
    if not hits:
        print("Nothing shares a word with the question.")
    for hit in hits:
        print(f"{hit.score:.3f} {hit.chunk.kind.value} {hit.chunk.doc_id}: {hit.chunk.text}")
    return 0
