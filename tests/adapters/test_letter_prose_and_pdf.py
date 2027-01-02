"""Layer: test.
Role: The written letter passes only when the CV supports it, and the PDF holds the edited text.
Depends on: adapters, application, domain, pypdf, and FastAPI TestClient. No real API is called.
"""

import io
import json
import re
import unicodedata
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from jobwatch_intake.adapters.inbound.tailoring_panel import Tailoring
from jobwatch_intake.adapters.outbound.pdf_document import PdfLetterRenderer
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.export_letter import (
    ExportLetter,
    ExportRefused,
    LetterDocument,
    written_date,
)
from tests.adapters.test_api_mode import FakeMessages, _app, make_parts, plan
from tests.review_setup import prepared

HONEST = [
    [
        ("I am a junior data engineer with 2 years of project work.", ["cv-summary#1"]),
        (
            "Your posting asks for Python and SQL, and at Example Labs Oy I built retail data "
            "pipelines with Python and SQL.",
            ["cv-experience-1#1"],
        ),
    ],
    [
        ("The role also asks for Airflow, which my skills include.", ["cv-skills#1"]),
        ("I would welcome a conversation about the role.", []),
    ],
]


def written(paragraphs):
    def answer(body):
        return plan(
            body,
            paragraphs=[
                [{"text": text, "cv_lines": lines} for text, lines in paragraph]
                for paragraph in paragraphs
            ],
        )

    return answer


def view_of(data: Path, paragraphs):
    application_id = prepared(data)
    run, load, _ = make_parts(data, FakeMessages(written(paragraphs)))
    run(application_id)
    return load(application_id)


def test_a_supported_letter_is_prose_and_uses_the_job_description(tmp_path: Path):
    application_id = prepared(tmp_path)
    messages = FakeMessages(written(HONEST))
    run, load, _ = make_parts(tmp_path, messages)
    run(application_id)
    view = load(application_id)
    assert view.written and view.rejected == () and view.source == "claude"
    assert view.letter.body.startswith("Dear hiring team,\n\nI am writing to apply for the Junior")
    assert "I am a junior data engineer with 2 years of project work. Your posting" in view.letter.body
    assert view.letter.body.endswith("about the role.\n\nThank you.")
    assert "\n- " not in view.letter.body
    sent = json.loads(messages.sent[0]["messages"][0]["content"])
    assert "We build data pipelines for retail customers" in sent["posting"]["text"]
    assert sent["cv_sections"]
    assert "paragraphs" in messages.sent[0]["output_config"]["format"]["schema"]["required"]


@pytest.mark.parametrize(
    "text, lines",
    (
        ("I have used Kubernetes.", ["cv-experience-1#1"]),
        ("I built pipelines with Azure.", ["cv-experience-1#1"]),
        ("I led a team of engineers.", ["cv-experience-1#1"]),
        ("I built data pipelines that cut costs by 40%.", ["cv-experience-1#1"]),
        ("I have 10 years of project work.", ["cv-summary#1"]),
        ("I have five years of project work.", ["cv-summary#1"]),
        ("I am a senior data engineer.", ["cv-summary#1"]),
        ("At Example Analytics Oy I built data pipelines.", ["cv-experience-1#1"]),
        # True words, but not in the line the sentence cites.
        ("I built data pipelines with Python.", ["cv-education-1#1"]),
        ("I built data pipelines with Python.", []),
        # "2" is in the summary, not in the cited line.
        ("I have 2 Python pipelines.", ["cv-experience-1#1"]),
        ("I have native English.", ["cv-languages#1"]),
        ("I built [result] pipelines.", ["cv-experience-1#1"]),
        ("I built data pipelines.", ["cv-invented#1"]),
        ("You need someone who has used Kubernetes.", []),
    ),
)
def test_an_unsupported_sentence_rejects_the_whole_prose(tmp_path: Path, text, lines):
    view = view_of(tmp_path, [*HONEST, [(text, lines)]])
    assert not view.written and view.rejected and view.source == "claude"
    # The fallback is the chosen CV lines, word for word.
    assert "From my CV:" in view.letter.body and text not in view.letter.body


def test_a_line_about_what_is_missing_supports_no_claim(tmp_path: Path):
    application_id = prepared(tmp_path)
    path = tmp_path / "profile.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    new = "Experience: I have not built retail data pipelines."
    old = stored["sections"][3]["text"]
    stored["cv_text"] = stored["cv_text"].replace(old, new)
    stored["sections"][3]["text"] = new
    path.write_text(json.dumps(stored), encoding="utf-8")
    from tests.review_setup import make_prepare
    from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository

    job_id = JsonReviewRepository(tmp_path / "reviews").get(application_id).job_id
    application_id = make_prepare(tmp_path).execute(job_id).application_id
    paragraphs = [[("I have built retail data pipelines.", ["cv-experience-1#1"])]]
    run, load, _ = make_parts(tmp_path, FakeMessages(written(paragraphs)))
    run(application_id)
    view = load(application_id)
    assert not view.written and "lack or want to learn" in view.rejected[0]


def test_no_paragraphs_and_old_records_fall_back_to_cv_lines(tmp_path: Path):
    application_id = prepared(tmp_path)
    run, load, _ = make_parts(tmp_path, FakeMessages(plan))
    run(application_id)
    path = tmp_path / "tailored" / f"{application_id}.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    del stored["plan"]["paragraphs"]
    path.write_text(json.dumps(stored), encoding="utf-8")
    view = load(application_id)
    assert view.source == "claude" and not view.written
    assert view.rejected == ("no letter was written",)


# --- PDF ---

VIETNAMESE = (
    "Kính gửi Quý công ty,\n\nTôi là Nguyễn Thị Ướt, kỹ sư dữ liệu ở Đà Nẵng. "
    "Tiếng Việt đủ dấu: ắằẳẵặ ấầẩẫậ ếềểễệ ốồổỗộ ớờởỡợ ứừửữự ỳỷỹỵ đĐ ƯỮ.\n\n"
    "Trân trọng cảm ơn."
)


def text_of(pdf: bytes) -> str:
    reader = PdfReader(io.BytesIO(pdf))
    assert len(reader.pages) == 1
    box = reader.pages[0].mediabox
    assert (round(float(box.width)), round(float(box.height))) == (595, 842)
    return unicodedata.normalize("NFC", reader.pages[0].extract_text())


def squeezed(text: str) -> str:
    return re.sub(r"\s+", "", text)


def document(body: str, **changes) -> LetterDocument:
    values = {
        "name": "Đặng Thuỳ Dương", "contact": "duong@example.com · Huế", "date": "2 January 2027",
        "company": "Công ty Ví Dụ", "position": "Kỹ sư dữ liệu", "body": body,
    }
    values.update(changes)
    return LetterDocument(**values)


@pytest.mark.parametrize("form", ("NFC", "NFD"))
def test_vietnamese_marks_survive_the_pdf(form):
    given = document(unicodedata.normalize(form, VIETNAMESE))
    found = squeezed(text_of(PdfLetterRenderer().render(given)))
    for part in (
        VIETNAMESE, given.name, given.contact, given.date, given.company, given.position,
        given.sign_off,
    ):
        assert squeezed(part) in found


def test_the_parts_of_the_letter_come_in_order():
    found = text_of(PdfLetterRenderer().render(document("Xin chào,\n\nThân bài.\n\nCảm ơn.")))
    places = [
        found.index(part)
        for part in (
            "Đặng Thuỳ Dương", "duong@", "2 January 2027", "Công ty Ví Dụ", "Kỹ sư dữ liệu",
            "Xin chào", "Thân bài", "Cảm ơn", "Sincerely",
        )
    ]
    assert places == sorted(places) and found.rstrip().endswith("Dương")


def test_a_longer_letter_shrinks_to_one_page_and_a_very_long_one_is_refused():
    paragraph = "Tôi đã làm việc với dữ liệu bán lẻ và viết báo cáo hằng tuần. " * 10
    text_of(PdfLetterRenderer().render(document("\n\n".join([paragraph] * 5))))
    with pytest.raises(ExportRefused, match="one A4 page"):
        PdfLetterRenderer().render(document("\n\n".join([paragraph] * 12)))


def test_a_character_the_font_cannot_draw_is_refused():
    with pytest.raises(ExportRefused, match="cannot draw"):
        PdfLetterRenderer().render(document("漢字"))


def test_the_date_is_written_in_words():
    assert written_date(date(2027, 1, 2)) == "2 January 2027"


# --- Screen ---


def _tailoring(data: Path, messages):
    run, load, _ = make_parts(data, messages)
    export = ExportLetter(load, PdfLetterRenderer(), SystemClock()).execute
    return Tailoring(load, run, "", export=export)


def _open(data: Path, tailoring_for, run_first=False):
    application_id = prepared(data)
    tailoring = tailoring_for(data)
    if run_first:
        tailoring.run(application_id)
    client = TestClient(_app(data, tailoring), base_url="http://127.0.0.1")
    shown = client.get(f"/applications/{application_id}")
    token = re.search(r"name='csrf_token' value='([^']+)'", shown.text).group(1)
    return client, application_id, shown.text, token


def test_without_a_key_the_screen_says_code_joined_the_lines(tmp_path: Path):
    def off(data):
        tailoring = _tailoring(data, FakeMessages(plan))
        return Tailoring(tailoring.load, None, export=tailoring.export)

    client, application_id, html, token = _open(tmp_path, off)
    assert "Version: CV lines joined by code" in html and "Download as PDF" in html
    answer = client.post(
        f"/applications/{application_id}/pdf",
        data={"csrf_token": token, "body": "Đã sửa bằng tay.", "contact": "Huế"},
    )
    assert answer.status_code == 200 and answer.headers["content-type"] == "application/pdf"
    assert "attachment" in answer.headers["content-disposition"]
    assert "Đã sửa bằng tay." in text_of(answer.content)


@pytest.mark.parametrize(
    "paragraphs, label",
    (
        (HONEST, "Version: written by Claude"),
        ([[("I know Kubernetes.", ["cv-skills#1"])]], "Version: fallback"),
    ),
)
def test_the_screen_names_the_version_in_use(tmp_path: Path, paragraphs, label):
    _, _, html, _ = _open(
        tmp_path,
        lambda data: _tailoring(data, FakeMessages(written(paragraphs))),
        run_first=True,
    )
    assert label in html and "<textarea name='body'" in html


def test_export_takes_only_the_submitted_text_and_keeps_it_on_refusal(tmp_path: Path):
    client, application_id, _, token = _open(
        tmp_path, lambda data: _tailoring(data, FakeMessages(plan))
    )
    path = f"/applications/{application_id}/pdf"
    good = client.post(path, data={"csrf_token": token, "body": "My own words.\r\n\r\nBye."})
    found = text_of(good.content)
    assert "My own words." in found and "From my CV" not in found
    assert "Ada Example" in found and "Example Analytics Oy" in found

    long = "Kept after refusal. " * 290
    refused = client.post(path, data={"csrf_token": token, "body": long, "contact": "x"})
    assert refused.status_code == 409 and "one A4 page" in refused.text
    assert "Kept after refusal." in refused.text
    assert client.post(path, data={"body": "x"}).status_code == 403


def test_nothing_is_exported_from_an_out_of_date_review(tmp_path: Path):
    client, application_id, _, token = _open(
        tmp_path, lambda data: _tailoring(data, FakeMessages(plan))
    )
    profile = tmp_path / "profile.json"
    stored = json.loads(profile.read_text(encoding="utf-8"))
    stored["location"] = "Oulu"
    profile.write_text(json.dumps(stored), encoding="utf-8")
    assert "Download as PDF" not in client.get(f"/applications/{application_id}").text
    answer = client.post(
        f"/applications/{application_id}/pdf", data={"csrf_token": token, "body": "text"}
    )
    assert answer.status_code == 409 and "changed since this review" in answer.text
