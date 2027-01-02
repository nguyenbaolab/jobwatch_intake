"""Layer: test.
Role: Alert digests become summary postings, the counters count each message once, and a pasted
description makes a summary posting full. Every mail and company here is made up.
Depends on: the command line, adapters, and the files in examples/mail-digest.
"""

import json
from pathlib import Path

import pytest

from jobwatch_intake.__main__ import main
from jobwatch_intake.adapters.outbound.job_digest import job_link
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_mail_stats import JsonMailStats
from jobwatch_intake.application.complete_job import CompleteJob
from jobwatch_intake.application.mail_fetch import MailBusy
from jobwatch_intake.application.tracker import JobNotFound
from jobwatch_intake.domain.job_posting import InvalidJobPosting, Language

MAIL = Path(__file__).resolve().parents[2] / "examples" / "mail-digest"
DESCRIPTION = (
    "We are looking for a developer to build and run the services that our customers use every "
    "day. You will work with the team and you will share the on-call rotation with us."
)


def fetch(data: Path, capsys, eml: Path = MAIL) -> str:
    assert main(["fetch-mail", "--eml", str(eml), "--data", str(data)]) == 0
    return capsys.readouterr().out


def jobs(data: Path) -> dict[str, dict]:
    found = (json.loads(p.read_text(encoding="utf-8")) for p in (data / "jobs").glob("*.json"))
    return {job["title"]: job for job in found}


def totals(data: Path) -> dict:
    return json.loads((data / "mail_stats.json").read_text(encoding="utf-8"))["totals"]


def test_each_digest_job_becomes_a_summary_posting(tmp_path: Path, capsys):
    fetch(tmp_path, capsys)
    saved = jobs(tmp_path)
    assert len(saved) == 7 and all(job.get("summary_only") for job in saved.values())
    java = saved["Senior Java Developer"]
    assert (java["company"], java["location"], java["salary"], java["skills"]) == (
        "Blue Heron Software",
        "Ho Chi Minh",
        "Up to $2,500",
        ["Java", "Spring", "Oracle"],
    )
    assert java["url"] == "https://itviec.com/it-jobs/made-up-job-1111"
    linkedin = saved["Data Engineer"]
    assert linkedin["company"] == "Northwind Analytics Oy"
    assert linkedin["location"] == "Helsinki, Uusimaa, Finland (Hybrid)"
    assert linkedin["url"] == "https://www.linkedin.com/jobs/view/9000000001"
    topcv = saved["Kỹ sư dữ liệu"]
    assert (topcv["company"], topcv["salary"], topcv["location"]) == (
        "Công ty Cổ phần Mây Trắng Giả",
        "Thoả thuận",
        "Hồ Chí Minh",
    )
    # Only what the mail says.
    assert linkedin.get("salary") is None and linkedin.get("skills") is None


def test_a_message_is_counted_once(tmp_path: Path, capsys):
    fetch(tmp_path, capsys)
    assert "0 mail(s)" in fetch(tmp_path, capsys)
    assert totals(tmp_path) == {
        "mails_read": 3,
        "saved": 0,
        "summary": 7,
        "incomplete": 0,
        "duplicates": 0,
    }


def test_a_new_message_with_a_known_job_counts_a_duplicate(tmp_path: Path, capsys):
    fetch(tmp_path, capsys)
    box = tmp_path / "box"
    box.mkdir()
    text = (MAIL / "linkedin.eml").read_text(encoding="utf-8").replace("08:00", "09:00")
    (box / "again.eml").write_text(text, encoding="utf-8")
    fetch(tmp_path, capsys, eml=box)
    assert (totals(tmp_path)["mails_read"], totals(tmp_path)["duplicates"]) == (4, 2)


def test_a_failed_run_is_recorded(tmp_path: Path, capsys):
    assert main(["fetch-mail", "--eml", str(tmp_path / "no"), "--data", str(tmp_path)]) == 1
    assert main(["mail-stats", "--data", str(tmp_path)]) == 0
    assert "FAILED: directory does not exist" in capsys.readouterr().out


def test_only_one_fetch_runs_at_a_time(tmp_path: Path):
    with JsonMailStats(tmp_path).lock():
        with pytest.raises(MailBusy):
            with JsonMailStats(tmp_path).lock():
                pass
    with JsonMailStats(tmp_path).lock():
        pass


def test_a_pasted_description_makes_the_posting_full(tmp_path: Path, capsys):
    fetch(tmp_path, capsys)
    before = jobs(tmp_path)["Senior Java Developer"]
    repository = JsonJobRepository(tmp_path / "jobs")
    complete = CompleteJob(repository)
    with pytest.raises(InvalidJobPosting):
        complete.execute(before["id"], "too short")
    full = complete.execute(before["id"], DESCRIPTION)
    assert not full.summary_only and full.language is Language.en
    assert full.id == before["id"] and full.skills == ("Java", "Spring", "Oracle")
    assert full.text.endswith(DESCRIPTION) and "Up to $2,500" in full.text
    assert repository.get(full.id) == full
    with pytest.raises(InvalidJobPosting, match="already has"):
        complete.execute(full.id, DESCRIPTION)
    with pytest.raises(JobNotFound):
        complete.execute("../profile", DESCRIPTION)


@pytest.mark.parametrize(
    "url",
    (
        "https://www.linkedin.com/comm/jobs/search/?keywords=data",
        "https://notlinkedin.com/jobs/view/1",
        "https://linkedin.com.example.invalid/jobs/view/1",
        "https://itviec.com/it-jobs/java",
        "https://www.topcv.vn/viec-lam",
    ),
)
def test_other_links_are_not_jobs(url):
    assert job_link(url) is None
