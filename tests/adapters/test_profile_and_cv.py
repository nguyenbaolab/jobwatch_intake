"""Layer: test.
Role: The profile screen, the arranged CV as PDF and DOCX, the letter as DOCX, the job alert screen,
and what a summary posting is refused. All data is fake and no model or mailbox is used.
Depends on: adapters, application, domain, pypdf, and FastAPI's test client.
"""

import io
import json
import re
import unicodedata
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from jobwatch_intake.__main__ import main
from jobwatch_intake.adapters.inbound.profile_web import add_profile_routes
from jobwatch_intake.adapters.inbound.review_app import create_review_app
from jobwatch_intake.adapters.inbound.tailoring_panel import Tailoring
from jobwatch_intake.adapters.outbound.docx_document import DocxLetterRenderer
from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_mail_stats import JsonMailStats
from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository
from jobwatch_intake.adapters.outbound.json_tailoring_repository import JsonTailoringRepository
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.complete_job import CompleteJob
from jobwatch_intake.application.edit_profile import EditProfile
from jobwatch_intake.application.export_cv import ExportCv
from jobwatch_intake.application.export_letter import ExportLetter, written_date
from jobwatch_intake.application.load_profile import LoadProfile
from jobwatch_intake.application.mail_fetch import ReportMail
from jobwatch_intake.application.match_profile import MatchJobs
from jobwatch_intake.application.review import (
    ApproveFromReview,
    DisregardReview,
    LoadReview,
    MarkReviewShown,
)
from jobwatch_intake.application.tailor import LoadTailored
from jobwatch_intake.adapters.outbound import pdf_document
from jobwatch_intake.adapters.outbound.docx_document import DocxCvRenderer
from jobwatch_intake.adapters.outbound.document_readers import FileDocumentReader
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.application.export_cv import CvDocument
from jobwatch_intake.application.export_letter import ExportRefused
from jobwatch_intake.adapters.inbound.mail_web import add_mail_routes
from jobwatch_intake.adapters.inbound.web_common import Sessions
from jobwatch_intake.application.mail_fetch import MailCounts
from jobwatch_intake.domain.cv_document import build_cv_text
from jobwatch_intake.domain.profile import InvalidProfile, SectionKind
from jobwatch_intake.domain.profile_edit import put_section, remove_section
from jobwatch_intake.domain.skill_guard import match_skills
from tests.adapters.test_api_mode import FakeMessages, make_parts
from tests.adapters.test_letter_prose_and_pdf import HONEST, written
from tests.review_setup import EXAMPLES, make_prepare, prepared

VIETNAMESE = "Kỹ sư dữ liệu ở Đà Nẵng: ắằẳẵặ ấầẩẫậ ớờởỡợ ứừửữự đĐ ƯỮ."


def make_tailoring(data: Path) -> Tailoring:
    """The same documents as composition.make_tailoring with API mode off."""
    load = LoadTailored(
        JsonReviewRepository(data / "reviews"),
        JsonJobRepository(data / "jobs"),
        JsonProfileRepository(data / "profile.json"),
        JsonTailoringRepository(data / "tailored"),
    ).execute
    return Tailoring(
        load,
        None,
        export=ExportLetter(load, pdf_document.PdfLetterRenderer(), SystemClock()).execute,
        export_docx=ExportLetter(load, DocxLetterRenderer(), SystemClock()).execute,
        cv=ExportCv(load, {"pdf": pdf_document.PdfCvRenderer(), "docx": DocxCvRenderer()}),
    )


def client_for(data: Path):
    sessions = Sessions()
    reviews = JsonReviewRepository(data / "reviews")
    jobs = JsonJobRepository(data / "jobs")
    profiles = JsonProfileRepository(data / "profile.json")
    applications = JsonApplicationRepository(data / "applications")
    clock = SystemClock()
    app = create_review_app(
        LoadReview(reviews, jobs, profiles, applications),
        MarkReviewShown(reviews, clock),
        ApproveFromReview(reviews, applications, None, clock, jobs=jobs, profiles=profiles),
        DisregardReview(reviews, clock, applications),
        sessions=sessions,
        tailoring=make_tailoring(data),
    )
    add_profile_routes(
        app,
        sessions,
        load=LoadProfile(profiles),
        edit=EditProfile(profiles),
        match=MatchJobs(jobs, reviews),
    )
    add_mail_routes(
        app,
        sessions,
        fetch=lambda: MailCounts(),
        report=ReportMail(JsonMailStats(data), jobs),
        complete=CompleteJob(jobs),
    )
    return TestClient(app, base_url="http://127.0.0.1", follow_redirects=False)


def token_of(html: str) -> str:
    return re.search(r"name='csrf_token' value='([^']+)'", html).group(1)


def pdf_text(data: bytes) -> str:
    pages = PdfReader(io.BytesIO(data)).pages
    return unicodedata.normalize("NFC", "\n".join(page.extract_text() for page in pages))


def docx_text(data: bytes, tmp_path: Path) -> str:
    path = tmp_path / "out.docx"
    path.write_bytes(data)
    return FileDocumentReader().read_text(path)


def test_the_arranged_cv_holds_only_the_profile(tmp_path: Path):
    prepared(tmp_path)
    profile = JsonProfileRepository(tmp_path / "profile.json").load()
    text = build_cv_text(profile, ("cv-experience-1",), ("python", "kubernetes"))
    allowed = {section.text for section in profile.sections} | {"Python"}
    for line in text.split("\n"):
        if line and not line.startswith("## "):
            assert line in allowed
    assert text.index("Example Labs Oy") < text.index("Junior data engineer")
    assert "kubernetes" not in text.lower()
    assert all(section.text in text for section in profile.sections)


def test_cv_is_shown_edited_and_downloaded_as_pdf_and_docx(tmp_path: Path):
    application_id = prepared(tmp_path)
    client = client_for(tmp_path)
    review = client.get(f"/applications/{application_id}")
    assert f"/applications/{application_id}/cv" in review.text
    assert "Download as DOCX" in review.text
    shown = client.get(f"/applications/{application_id}/cv")
    assert "Skills for this position" in shown.text
    url = f"/applications/{application_id}/cv"
    body = f"## Tóm tắt\n{VIETNAMESE}"
    form = {"csrf_token": token_of(shown.text), "body": body, "contact": "Huế"}

    pdf = client.post(url, data={**form, "format": "pdf"})
    assert pdf.headers["content-type"] == "application/pdf"
    assert "đĐ ƯỮ" in pdf_text(pdf.content) and "##" not in pdf_text(pdf.content)
    docx = client.post(url, data={**form, "format": "docx"})
    assert ".docx" in docx.headers["content-disposition"]
    found = docx_text(docx.content, tmp_path)
    assert VIETNAMESE in found and "Tóm tắt" in found and "Ada Example" in found

    letter = client.post(
        f"/applications/{application_id}/docx",
        data={"csrf_token": form["csrf_token"], "body": VIETNAMESE, "contact": ""},
    )
    assert VIETNAMESE in docx_text(letter.content, tmp_path)

    assert client.post(url, data={"body": "x"}).status_code == 403
    refused = client.post(url, data={**form, "body": "", "format": "pdf"})
    assert refused.status_code == 409 and "the CV is empty" in refused.text


def test_a_library_failure_is_a_refusal_not_a_500(tmp_path: Path, monkeypatch):
    application_id = prepared(tmp_path)
    client = client_for(tmp_path)
    token = token_of(client.get(f"/applications/{application_id}").text)

    def broken(*args):
        raise RuntimeError("secret CV line")

    monkeypatch.setattr(pdf_document, "_lay_out", broken)
    for path in ("pdf", "cv"):
        answer = client.post(
            f"/applications/{application_id}/{path}",
            data={"csrf_token": token, "body": "My text.", "format": "pdf"},
        )
        assert answer.status_code == 409 and "RuntimeError" in answer.text
        assert "secret CV line" not in answer.text and "My text." in answer.text


def test_docx_drops_what_xml_cannot_hold(tmp_path: Path):
    data = DocxCvRenderer().render(CvDocument("A <B> & C", "", "one\x00\x0b\ufffe two"))
    assert zipfile.ZipFile(io.BytesIO(data)).testzip() is None
    assert docx_text(data, tmp_path).split("\n") == ["A <B> & C", "one two"]


def test_section_edits_leave_the_original_cv_and_are_marked(tmp_path: Path):
    prepared(tmp_path)
    repository = JsonProfileRepository(tmp_path / "profile.json")
    profile = repository.load()
    same = profile.section("cv-experience-1")
    untouched = put_section(profile, same.id, same.kind, same.title, same.text)
    assert not untouched.section(same.id).added_by_user
    changed = put_section(
        profile, same.id, SectionKind.experience, "Example Labs Oy", "Built reports there."
    )
    added = put_section(changed, "", SectionKind.project, "Weather app", "A small weather app.")
    assert added.cv_text == profile.cv_text
    assert added.section(same.id).added_by_user and added.section("cv-project-1").added_by_user
    repository.save(added)
    assert repository.load().section("cv-project-1").added_by_user
    stored = (tmp_path / "profile.json").read_text(encoding="utf-8")
    assert stored.count("added_by_user") == 2
    assert remove_section(added, "cv-project-1").cv_text == profile.cv_text
    with pytest.raises(InvalidProfile):
        put_section(profile, "cv-nothing", SectionKind.project, "X y", "Long enough text.")
    with pytest.raises(InvalidProfile, match="at most 200"):
        put_section(profile, "", SectionKind.project, "x" * 201, "Long enough text.")


INVENTED = "Kubernetes, Terraform, AWS, 10 years, cut costs by 500%"


@pytest.mark.parametrize("path", ("cv", "pdf", "docx"))
def test_invented_skills_and_numbers_are_not_exported(tmp_path: Path, path):
    application_id = prepared(tmp_path)
    client = client_for(tmp_path)
    token = token_of(client.get(f"/applications/{application_id}").text)
    url = f"/applications/{application_id}/{path}"
    for body, contact in ((INVENTED, ""), ("Hello.", "Kubernetes, 10 years"), ("I have ten years.", "")):
        answer = client.post(
            url, data={"csrf_token": token, "body": body, "contact": contact, "format": "pdf"}
        )
        assert answer.status_code == 409 and "add them to your profile first" in answer.text
    for forged in (
        "You get an engineer with Kubernetes experience.",
        "Your team gains a Kubernetes specialist.",
        "Your stack: Kubernetes.",
    ):
        for body, contact in ((forged, ""), ("Hello.", forged)):
            answer = client.post(
                url, data={"csrf_token": token, "body": body, "contact": contact, "format": "pdf"}
            )
            assert answer.status_code == 409 and "Kubernetes" in answer.text
    answer = client.post(url, data={"csrf_token": token, "body": INVENTED, "format": "docx"})
    for named in ("Kubernetes", "Terraform", "AWS", "10", "500%"):
        assert named in answer.text.split("role='alert'>")[1].split("</p>")[0]


def test_an_unedited_letter_written_by_the_model_is_exported(tmp_path: Path):
    application_id = prepared(tmp_path)
    run, load, _ = make_parts(tmp_path, FakeMessages(written(HONEST)))
    run(application_id)
    view = load(application_id)
    assert view.written
    export = ExportLetter(load, pdf_document.PdfLetterRenderer(), SystemClock()).execute
    assert export(application_id, view.letter.body, view.profile.location)


def test_the_apps_own_lines_and_the_users_sections_are_exported(tmp_path: Path):
    application_id = prepared(tmp_path)
    tailoring = make_tailoring(tmp_path)
    view = tailoring.load(application_id)
    today = written_date(SystemClock().now().astimezone().date())
    contact = "ada99@example.com · +358 40 123 4567 · 00100 Helsinki"
    body = "\n".join(
        [
            view.profile.display_name, contact, today, view.job.company, view.job.title,
            view.letter.body, f"Helsinki, {today}",
        ]
    )
    assert tailoring.export(application_id, body, contact)
    _, text = tailoring.cv.draft(application_id)
    assert tailoring.cv.execute(application_id, text, contact, "docx")

    # What the person states on the profile page is usable once the review is prepared again.
    EditProfile(JsonProfileRepository(tmp_path / "profile.json")).section(
        "", SectionKind.project, "Cost work", "Cut costs by 500% on Kubernetes."
    )
    job_id = JsonReviewRepository(tmp_path / "reviews").get(application_id).job_id
    application_id = make_prepare(tmp_path).execute(job_id).application_id
    tailoring = make_tailoring(tmp_path)
    _, text = tailoring.cv.draft(application_id)
    assert "500%" in text and tailoring.cv.execute(application_id, text, "", "pdf")
    assert tailoring.export(application_id, "Cut costs by 500% on Kubernetes.", "")
    page_ = client_for(tmp_path).get("/profile").text
    assert "added by you" in page_


def test_profile_screen_edits_and_shows_match_and_missing(tmp_path: Path):
    prepared(tmp_path)
    client = client_for(tmp_path)
    shown = client.get("/profile")
    assert "Match with saved postings" in shown.text and "requirements read" in shown.text
    token = token_of(shown.text)
    basics = {
        "csrf_token": token,
        "skills": "python, sql\ndocker",
        "languages": "english: fluent",
        "years": "3",
        "location": "Huế",
    }
    assert client.post("/profile/basics", data=basics).status_code == 303
    stored = JsonProfileRepository(tmp_path / "profile.json").load()
    assert stored.skills == ("python", "sql", "docker") and stored.location == "Huế"

    bad = client.post("/profile/basics", data={**basics, "languages": "english: superb"})
    assert bad.status_code == 422 and "superb" in bad.text

    added = {
        "csrf_token": token, "section_id": "", "kind": "project",
        "title": "Dự án thời tiết", "text": "Một ứng dụng thời tiết nhỏ bằng Python.",
    }
    assert client.post("/profile/sections", data=added).status_code == 303
    assert "Dự án thời tiết" in client.get("/profile").text
    gone = {"csrf_token": token, "section_id": "cv-project-1"}
    assert client.post("/profile/sections/delete", data=gone).status_code == 303
    assert client.post("/profile/basics", data={"skills": "x"}).status_code == 403


def test_match_uses_one_name_for_two_spellings():
    matched, missing = match_skills(("Postgres", "postgresql", "Rust"), ("postgresql",))
    assert matched == ("postgresql",) and missing == ("Rust",)


def test_summary_postings_are_shown_and_get_no_letter_or_cv(tmp_path: Path):
    mail = EXAMPLES / "mail-digest"
    assert main(["fetch-mail", "--eml", str(mail), "--data", str(tmp_path)]) == 0
    (tmp_path / "profile.json").write_text(
        (EXAMPLES / "profile.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    jobs = JsonJobRepository(tmp_path / "jobs")
    job = next(item for item in jobs.list_all() if item.summary_only)
    client = client_for(tmp_path)

    shown = client.get("/mail")
    assert job.title.split()[0] in shown.text and "not enough information" in shown.text
    assert "Short listing" in client.get("/profile").text
    with pytest.raises(Exception, match="not enough information"):
        make_prepare(tmp_path).execute(job.id)

    form = {"csrf_token": token_of(shown.text), "from_page": "1"}
    assert client.post("/mail/fetch", data=form).headers["location"] == "/mail"
    text = "Chúng tôi cần người làm dữ liệu biết Python và SQL, làm việc cùng nhóm. " * 4
    done = client.post(
        f"/jobs/{job.id}/description", data={**form, "description": text, "language": "vi"}
    )
    assert done.status_code == 303 and done.headers["location"] == f"/mail?done={job.id}"
    assert jobs.get(job.id).summary_only is False
    assert f"prepare {job.id}" in client.get(f"/mail?done={job.id}").text
    assert "<script>" not in client.get("/mail?done=<script>").text


def test_a_review_of_a_short_listing_exports_nothing(tmp_path: Path):
    application_id = prepared(tmp_path)
    tailoring = make_tailoring(tmp_path)
    jobs = JsonJobRepository(tmp_path / "jobs")
    job_file = next((tmp_path / "jobs").glob("*.json"))
    stored = json.loads(job_file.read_text(encoding="utf-8"))
    stored["summary_only"] = True
    job_file.write_text(json.dumps(stored), encoding="utf-8")
    assert jobs.list_all()[0].summary_only
    for export in (tailoring.export, tailoring.export_docx):
        with pytest.raises(Exception, match="not enough information"):
            export(application_id, "text", "")
    with pytest.raises(Exception, match="not enough information"):
        tailoring.cv.execute(application_id, "text", "", "pdf")
    html = client_for(tmp_path).get(f"/applications/{application_id}").text
    assert "not enough information" in html and "Download as PDF" not in html
