from __future__ import annotations

import json
import shutil
from pathlib import Path

from jobwatch_intake.__main__ import main
from jobwatch_intake.adapters.outbound.html_job_page import HtmlJobPageParser
from jobwatch_intake.application.import_cv import MAX_BYTES

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
PAGES = EXAMPLES / "eval" / "html"


def test_a_page_is_saved_as_a_posting(tmp_path):
    out = tmp_path / "jobs"
    assert main(["import-html", str(PAGES / "jsonld-full.html"), "--out", str(out)]) == 0
    [saved] = out.glob("job-*.json")
    job = json.loads(saved.read_text(encoding="utf-8"))
    assert (job["source"], job["company"], job["deadline"]) == ("html", "Example Data Oy", "2026-12-31")


def test_a_page_without_a_company_is_not_saved(tmp_path, capsys):
    out = tmp_path / "jobs"
    assert main(["import-html", str(PAGES / "meta-only.html"), "--out", str(out)]) == 1
    assert "company: the page does not say" in capsys.readouterr().err
    assert not list(out.glob("*.json"))


def test_broken_markup_and_bad_data_do_not_crash():
    page = HtmlJobPageParser().parse(
        "<nav><div></nav></form><main><h1>Tester<p>Apply by: 31.2.2027"
        '<script type="application/ld+json">{not json</script>'
        '<link rel="canonical" href="javascript:alert(1)">'
    )
    assert (page.title, page.deadline, page.url) == ("Tester Apply by: 31.2.2027", None, None)


def test_a_field_that_stops_being_read_fails_the_gate(tmp_path, capsys):
    shutil.copytree(EXAMPLES, tmp_path / "examples")
    folder = tmp_path / "examples" / "eval"
    page = folder / "html" / "labelled-english.html"
    page.write_text(
        page.read_text(encoding="utf-8").replace("Company:", "Firm:"), encoding="utf-8"
    )
    assert main(["eval", "gate", "--set", str(folder)]) == 1
    assert "FAIL html_company_accuracy" in capsys.readouterr().out


def test_a_page_larger_than_the_limit_is_not_read(tmp_path, capsys):
    page = tmp_path / "big.html"
    page.write_bytes(b" " * (MAX_BYTES + 1))
    assert main(["import-html", str(page), "--out", str(tmp_path / "jobs")]) == 2
    assert "larger than 5 MB" in capsys.readouterr().err
