from __future__ import annotations

import json

import pytest
from cv_files import CV_LINES, write_docx, write_pdf

from jobwatch_intake.__main__ import main
from jobwatch_intake.adapters.outbound.document_readers import FileDocumentReader
from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.application.import_cv import UnreadableDocument
from jobwatch_intake.domain.cv_text import parse_cv
from jobwatch_intake.domain.profile import InvalidProfile


def _text(*without: str) -> str:
    return "\n".join(line for line in CV_LINES if not line.startswith(without or "\0"))


@pytest.mark.parametrize("write, name", ((write_docx, "cv.docx"), (write_pdf, "cv.pdf")))
def test_a_cv_document_becomes_a_valid_profile(tmp_path, write, name):
    data = tmp_path / "data"
    assert main(["import-cv", str(write(tmp_path / name)), "--data", str(data)]) == 0
    profile = JsonProfileRepository(data / "profile.json").load()
    assert profile.display_name == "Ada Example"
    assert profile.skills == ("python", "sql", "airflow")
    assert [(x.name, x.level.value) for x in profile.languages] == [
        ("english", "good"),
        ("finnish", "basic"),
    ]
    assert (profile.years_experience, profile.location) == (2, "Helsinki")
    assert all(section.text in profile.cv_text for section in profile.sections)
    assert "cv-experience-1" in {section.id for section in profile.sections}


def test_what_the_cv_does_not_say_is_reported_not_guessed():
    with pytest.raises(InvalidProfile) as caught:
        parse_cv(_text("Location", "Years"))
    assert {field for field, _ in caught.value.errors} == {"location", "years_experience"}


def test_a_language_without_a_level_is_refused():
    with pytest.raises(InvalidProfile) as caught:
        parse_cv(_text().replace("Finnish basic", "Swedish"))
    assert caught.value.errors[0][0] == "languages"


def test_an_existing_profile_is_kept_without_force_and_dry_run_writes_nothing(tmp_path):
    source = write_docx(tmp_path / "cv.docx")
    target = tmp_path / "profile.json"
    assert main(["import-cv", str(source), "--data", str(tmp_path), "--dry-run"]) == 0
    assert not target.exists()
    target.write_text(json.dumps({"mine": True}), encoding="utf-8")
    assert main(["import-cv", str(source), "--data", str(tmp_path)]) == 1
    assert json.loads(target.read_text(encoding="utf-8")) == {"mine": True}
    assert main(["import-cv", str(source), "--data", str(tmp_path), "--force"]) == 0


def test_documents_that_cannot_be_read(tmp_path):
    reader = FileDocumentReader()
    broken = tmp_path / "cv.pdf"
    broken.write_bytes(b"not a pdf")
    entities = write_docx(tmp_path / "bomb.docx", prefix="<!DOCTYPE w [<!ENTITY a 'aaaa'>]>")
    empty = write_pdf(tmp_path / "scan.pdf", lines=())
    other = tmp_path / "cv.odt"
    other.write_bytes(b"x")
    for path in (broken, entities, empty, other, tmp_path / "missing.docx"):
        with pytest.raises(UnreadableDocument):
            reader.read_text(path)
    assert main(["import-cv", str(broken), "--data", str(tmp_path)]) == 2
