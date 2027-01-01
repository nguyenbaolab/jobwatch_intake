"""Layer: test.
Role: Saved runs, the error view, before/after and review tables, matching, and the blank
templates for labeling. All data is fictional.
Depends on: the command line and the outbound adapters.
"""

import csv
import json
from pathlib import Path

import pytest

from jobwatch_intake.__main__ import main
from jobwatch_intake.adapters.inbound.fit_labels import FitLabelError, read_fit_labels
from jobwatch_intake.adapters.outbound.json_eval_runs import JsonRunStore
from jobwatch_intake.adapters.outbound.llm_extractor import LlmJobExtractor
from jobwatch_intake.application.eval_runs import UnreadableRun
from jobwatch_intake.application.llm import LlmCompletion
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from tests.review_setup import EXAMPLES, save_example_job

LABELS = EXAMPLES / "labels"
HELSINKI = "job-a1abfcca01d0"
TAMPERE = "job-f6c3dde722d5"


def out_of(capsys, *args: str) -> str:
    code = main(list(args))
    captured = capsys.readouterr()
    assert code == 0, captured.err
    return captured.out


def gold(job_id: str, **changes) -> dict:
    data = json.loads((LABELS / f"{job_id}.json").read_text(encoding="utf-8"))
    for key in ("labeler", "labeled_at", "notes"):
        del data[key]
    return {**data, **changes}


def run_of(tmp_path: Path, capsys, name: str, helsinki: dict, tampere: dict | None) -> str:
    predictions = tmp_path / f"pred-{name}"
    predictions.mkdir()
    (predictions / f"{HELSINKI}.json").write_text(json.dumps(helsinki), encoding="utf-8")
    if tampere is not None:
        (predictions / f"{TAMPERE}.json").write_text(json.dumps(tampere), encoding="utf-8")
    out = out_of(
        capsys,
        "eval", "--labels", str(LABELS), "--predictions", str(predictions),
        "--runs", str(tmp_path / "runs"), "--name", name,
    )
    return out.rsplit("Saved run: ", 1)[1].strip()


def two_runs(tmp_path: Path, capsys) -> tuple[str, str]:
    before = run_of(
        tmp_path, capsys, "before",
        gold(HELSINKI, city=None, skills_required=["python", "sql", "airflow", "azure"],
             skills_preferred=[]),
        None,
    )
    after = run_of(tmp_path, capsys, "after", gold(HELSINKI), gold(TAMPERE, work_mode="remote"))
    return before, after


def test_a_run_is_saved_with_its_errors_and_can_be_scored_again(tmp_path: Path, capsys):
    before, after = two_runs(tmp_path, capsys)
    run = JsonRunStore(tmp_path).load_eval(before)
    kinds = {(e.job_id, e.field): e.kind for e in run.errors}
    assert kinds[(HELSINKI, "city")] == "missed (the prediction is empty)"
    assert kinds[(HELSINKI, "skills_required")] == "skill in the other list"
    assert kinds[(TAMPERE, "city")] == "no prediction"
    # The saved predictions score the same as the run that wrote them.
    again = out_of(
        capsys,
        "eval", "--labels", str(LABELS), "--predictions", str(Path(after) / "predictions"),
        "--runs", str(tmp_path / "runs"), "--name", "after",
    ).rsplit("Saved run: ", 1)[1].strip()
    store = JsonRunStore(tmp_path)
    assert store.load_eval(again).fields == store.load_eval(after).fields
    assert again != after, "an earlier run is never overwritten"


def test_errors_can_be_filtered_and_shown_with_the_posting(tmp_path: Path, capsys):
    before, _after = two_runs(tmp_path, capsys)
    save_example_job(tmp_path)
    out = out_of(
        capsys, "eval", "errors", before, "--field", "city", "--jobs", str(tmp_path / "jobs"), "--text"
    )
    assert "2 wrong cell(s)" in out and "Junior Data Engineer | Example Analytics Oy" in out
    assert "label Helsinki | prediction null" in out
    assert "  | What we expect" in out and "skills_required:" not in out
    out = out_of(capsys, "eval", "errors", before, "--kind", "other list")
    assert "2 wrong cell(s)" in out
    assert main(["eval", "errors", before, "--field", "nope"]) == 1


def test_compare_and_review_tables(tmp_path: Path, capsys):
    before, after = two_runs(tmp_path, capsys)
    table = out_of(capsys, "eval", "compare", before, after)
    assert "| city | 0.00 (0/2) | 1.00 (2/2) | +1.00 |" in table
    assert "| precision@10 | not measured | not measured | n/a |" in table
    assert "WARNING" not in table
    review = out_of(capsys, "eval", "review", after)
    assert "| work_mode | 0.50 (1/2) | 0.50 (1/2) |" in review
    assert "precision@10: not measured" in review
    assert "1. work_mode: wrong value (1)" in review


def test_compare_warns_when_the_labels_changed(tmp_path: Path, capsys):
    before, after = two_runs(tmp_path, capsys)
    report = Path(after) / "report.json"
    data = json.loads(report.read_text(encoding="utf-8"))
    data["labels"][HELSINKI] = "changed"
    report.write_text(json.dumps(data), encoding="utf-8")
    assert "WARNING" in out_of(capsys, "eval", "compare", before, after)
    report.write_text("{}", encoding="utf-8")
    assert main(["eval", "review", after]) == 1
    with pytest.raises(UnreadableRun):
        JsonRunStore(tmp_path).load_eval(after)


def matching_data(tmp_path: Path, capsys) -> Path:
    save_example_job(tmp_path)
    save_example_job(tmp_path, "ohjelmistokehittaja-tampere.txt")
    (tmp_path / "profile.json").write_bytes((EXAMPLES / "profile.json").read_bytes())
    sheet = tmp_path / "fit.csv"
    out_of(capsys, "fit-labels", "new", "--jobs", str(tmp_path / "jobs"), "--out", str(sheet))
    return sheet


def answer(sheet: Path, answers: dict[str, str]) -> None:
    rows = list(csv.DictReader(sheet.read_text(encoding="utf-8-sig").splitlines()))
    lines = ["job_id;fit"] + [f"{row['job_id']};{answers[row['job_id']]}" for row in rows]
    sheet.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_match_ranks_the_answered_postings_and_feeds_the_review(tmp_path: Path, capsys):
    sheet = matching_data(tmp_path, capsys)
    assert "score" not in sheet.read_text(encoding="utf-8-sig")
    assert main(["fit-labels", "new", "--jobs", str(tmp_path / "jobs"), "--out", str(sheet)]) == 1
    assert main(["match", "--data", str(tmp_path), "--fit", str(sheet), "--from-labels", str(LABELS)]) == 1
    assert "no yes or no yet" in capsys.readouterr().err

    answer(sheet, {HELSINKI: "yes", TAMPERE: "no"})
    out = out_of(
        capsys, "match", "--data", str(tmp_path), "--fit", str(sheet),
        "--from-labels", str(LABELS), "--k", "1",
    )
    # The fictional profile fits Helsinki far better than Tampere (fluent Finnish is required).
    assert "precision@1: 1.00" in out
    saved = out.rsplit("Saved: ", 1)[1].strip()
    run = JsonRunStore(tmp_path).load_match(saved)
    assert [row.job_id for row in run.rows] == [HELSINKI, TAMPERE]
    assert run.rows[1].score <= 59 < run.rows[0].score

    before, _after = two_runs(tmp_path, capsys)
    review = out_of(capsys, "eval", "review", before, "--match", saved)
    # The run used k = 1, and the table says so.
    assert "precision@1: 1.00" in review and "precision@10" not in review


def test_a_posting_without_an_extraction_is_ranked_last(tmp_path: Path, capsys):
    sheet = matching_data(tmp_path, capsys)
    answer(sheet, {HELSINKI: "no", TAMPERE: "yes"})
    predictions = tmp_path / "pred"
    predictions.mkdir()
    (predictions / f"{HELSINKI}.json").write_text(json.dumps(gold(HELSINKI)), encoding="utf-8")
    out = out_of(
        capsys, "match", "--data", str(tmp_path), "--fit", str(sheet),
        "--predictions", str(predictions), "--k", "1", "--no-save",
    )
    assert "precision@1: 0.00" in out and f"{TAMPERE}: no extraction" in out
    assert not (tmp_path / "eval_runs").exists()


@pytest.mark.parametrize(
    "text",
    (
        "job_id,fit\njob-000000000001,maybe\n",
        "job_id,fit\njob-000000000001,yes\njob-000000000001,no\n",
        "job_id,fit\nnot-an-id,yes\n",
        "id,answer\n",
    ),
)
def test_a_wrong_fit_sheet_is_refused(tmp_path: Path, text):
    sheet = tmp_path / "fit.csv"
    sheet.write_text(text, encoding="utf-8")
    with pytest.raises(FitLabelError):
        read_fit_labels(sheet)


def test_labels_next_writes_an_empty_label_that_does_not_pass_the_check(tmp_path: Path, capsys):
    save_example_job(tmp_path)
    jobs, labels = str(tmp_path / "jobs"), tmp_path / "labels"
    out = out_of(capsys, "labels", "next", "--jobs", jobs, "--labels", str(labels))
    assert "1 of 1" in out and "What we expect" in out
    template = json.loads((labels / f"{HELSINKI}.json").read_text(encoding="utf-8"))
    assert (template["labeler"], template["labeled_at"], template["skills_required"]) == ("", None, [])
    assert main(["labels", "check", str(labels)]) == 1
    assert "has a label file" in out_of(capsys, "labels", "next", "--jobs", jobs, "--labels", str(labels))


def test_other_instructions_reach_the_model_but_keep_the_data_markers(tmp_path: Path):
    save_example_job(tmp_path)
    prompts: list[str] = []

    class Recording:
        def complete(self, messages):
            prompts.append(messages[-1].content)
            reply = (EXAMPLES / "llm" / "extraction-junior-data-engineer.json").read_text(encoding="utf-8")
            return LlmCompletion(text=reply, model="scripted")

    job = JsonJobRepository(tmp_path / "jobs").get(HELSINKI)
    LlmJobExtractor(Recording(), "My round one instructions.\n").extract(job)
    assert prompts[0].startswith("My round one instructions.\n\n<<<JOB_POSTING>>>")
    LlmJobExtractor(Recording()).extract(job)
    assert prompts[1].startswith("Extract requirements") and "\n\n<<<JOB_POSTING>>>" in prompts[1]


def test_eval_with_a_prompt_file_records_its_hash_and_the_model(tmp_path: Path, capsys, monkeypatch):
    save_example_job(tmp_path)
    save_example_job(tmp_path, "ohjelmistokehittaja-tampere.txt")
    # A dead address: every posting fails, and the run still records what was asked.
    monkeypatch.setenv("JOBWATCH_LLM_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("JOBWATCH_LLM_MODEL", "fake-model")
    prompt = tmp_path / "round1.txt"
    prompt.write_text("Return JSON.", encoding="utf-8")
    out = out_of(
        capsys, "eval", "--labels", str(LABELS), "--extractor", "llm", "--jobs", str(tmp_path / "jobs"),
        "--prompt-file", str(prompt), "--runs", str(tmp_path / "runs"),
    )
    run = JsonRunStore(tmp_path).load_eval(out.rsplit("Saved run: ", 1)[1].strip())
    assert run.meta.model == "fake-model" and run.meta.prompt.startswith("file:")
    assert len(run.failures) == 2
    assert "Extract requirements" in out_of(capsys, "eval", "prompt")
