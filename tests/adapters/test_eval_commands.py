"""Layer: test.
Role: The eval sources and the label check: fake extractors, prediction files, and a model extractor.
Depends on: the standard library, adapters, application, and domain.
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from jobwatch_intake.adapters.inbound.cli import run_eval, run_labels
from jobwatch_intake.adapters.inbound.dto import GoldLabelFileDTO
from jobwatch_intake.adapters.inbound.gold_reader import check_gold_labels, read_gold_labels
from jobwatch_intake.adapters.outbound.fake_extractors import (
    EchoGoldExtractor,
    EmptyExtractor,
    ShuffledSkillsExtractor,
)
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_predictions import JsonPredictionSource, PredictionFileDTO
from jobwatch_intake.adapters.outbound.llm_extractor import LlmJobExtractor
from jobwatch_intake.application.evaluate_extractor import EvaluateExtractor, ExtractorPredictions
from jobwatch_intake.application.llm import LlmCompletion, LlmError
from jobwatch_intake.domain.gold_label import GoldLabel, LanguageNeed, Level, Requirement, WorkMode
from tests.review_setup import EXAMPLES, save_example_job

ROOT = Path(__file__).resolve().parents[2]
LABELS = EXAMPLES / "labels"
HELSINKI = "job-a1abfcca01d0"
TAMPERE = "job-f6c3dde722d5"


def _full_gold() -> GoldLabel:
    """A label with no empty field, so every column has a non-empty row."""
    need = LanguageNeed(Requirement.required, Level.good)
    return GoldLabel(
        job_id="job-000000000001",
        labeler="example",
        labeled_at=date(2026, 12, 1),
        skills_required=("python", "sql"),
        skills_preferred=("docker", "azure"),
        finnish=need,
        swedish=need,
        english=need,
        experience_years_min=2,
        city="Helsinki",
        work_mode=WorkMode.hybrid,
        deadline=date(2026, 12, 15),
    )


def _evaluate(source, labels):
    return EvaluateExtractor(source).execute(labels)


def test_empty_extractor_scores_zero_on_nonempty_gold():
    result = _evaluate(EmptyExtractor(), [_full_gold()])
    for row in result.scores.fields:
        assert (row.n_nonempty, row.correct_nonempty, row.correct) == (1, 0, 0), row.field
    for row in result.scores.skills:
        assert (row.tp, row.predicted, row.gold) == (0, 0, 2)
    assert result.missing_predictions == ()


def test_shuffled_skills_match_echo_gold():
    labels = read_gold_labels(LABELS)
    job_ids = [label.job_id for label in labels]
    echoed = EchoGoldExtractor(labels).predict(job_ids).items
    shuffled = ShuffledSkillsExtractor(labels).predict(job_ids).items
    assert echoed[0].skills_required != shuffled[0].skills_required
    result = _evaluate(ShuffledSkillsExtractor(labels), labels)
    assert result == _evaluate(EchoGoldExtractor(labels), labels)
    assert result.scores.mismatches == ()


def _copy_label(target: Path, job_id: str, name: str | None = None, **changes) -> None:
    data = json.loads((LABELS / f"{job_id}.json").read_text(encoding="utf-8"))
    data.update(changes)
    target.mkdir(parents=True, exist_ok=True)
    (target / (name or f"{job_id}.json")).write_text(json.dumps(data), encoding="utf-8")


def test_label_filename_must_match_job_id(tmp_path: Path):
    _copy_label(tmp_path, HELSINKI, name="job-000000000009.json")
    check = check_gold_labels(tmp_path)
    assert check.labels == ()
    assert len(check.errors) == 1
    assert "job-000000000009.json" in check.errors[0]
    assert HELSINKI in check.errors[0]


def test_labels_check_reports_every_bad_file(tmp_path: Path, capsys):
    _copy_label(tmp_path, HELSINKI)
    _copy_label(tmp_path, TAMPERE, experience_years_min=99)
    _copy_label(tmp_path, TAMPERE, name="job-000000000001.json")
    (tmp_path / "job-000000000002.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "job-000000000003.json").write_text("[]", encoding="utf-8")
    assert run_labels(["check", str(tmp_path)]) == 1
    errors = capsys.readouterr().err
    for name in (f"{TAMPERE}.json", "job-000000000001.json", "job-000000000002.json", "job-000000000003.json"):
        assert name in errors
    assert f"{HELSINKI}.json" not in errors
    assert "Checked 5 label files: 4 bad." in errors


def test_labels_check_accepts_the_schema_line_and_a_byte_order_mark(tmp_path: Path, capsys):
    data = json.loads((LABELS / f"{HELSINKI}.json").read_text(encoding="utf-8"))
    data["$schema"] = "../../schemas/gold_label.schema.json"
    (tmp_path / f"{HELSINKI}.json").write_text(json.dumps(data), encoding="utf-8-sig")
    assert run_labels(["check", str(tmp_path)]) == 0
    assert "Checked 1 label files: all valid." in capsys.readouterr().out


def test_labels_check_of_an_empty_directory_does_not_pass(tmp_path: Path, capsys):
    assert run_labels(["check", str(tmp_path)]) == 1
    assert "No *.json label files" in capsys.readouterr().err


def test_prediction_dto_has_the_scored_fields_and_defaults_of_a_gold_label():
    gold = GoldLabelFileDTO.model_fields
    predicted = PredictionFileDTO.model_fields
    assert set(predicted) - {"job_id"} == set(gold) - {"job_id", "labeler", "labeled_at", "notes"}
    empty = PredictionFileDTO()
    blank = GoldLabelFileDTO(job_id=HELSINKI, labeler="example", labeled_at=date(2026, 12, 1))
    for name in set(predicted) - {"job_id", "finnish", "swedish", "english"}:
        assert getattr(empty, name) == getattr(blank, name), name
    for name in ("finnish", "swedish", "english"):
        assert getattr(empty, name).model_dump() == getattr(blank, name).model_dump()


def test_prediction_files_are_joined_by_job_id_and_bad_ones_are_reported(tmp_path: Path):
    labels = read_gold_labels(LABELS)
    good = json.loads((EXAMPLES / "llm" / "extraction-junior-data-engineer.json").read_text(encoding="utf-8"))
    del good["evidence"]
    (tmp_path / f"{HELSINKI}.json").write_text(json.dumps(good), encoding="utf-8")
    (tmp_path / f"{TAMPERE}.json").write_text('{"skill_required": ["python"]}', encoding="utf-8")
    (tmp_path / "job-000000000009.json").write_text("{}", encoding="utf-8")
    result = _evaluate(JsonPredictionSource(tmp_path), labels)
    assert [item.job_id for item in result.failures] == [TAMPERE]
    assert "skill_required" in result.failures[0].reason
    assert result.missing_predictions == (TAMPERE,)
    assert result.unlabeled_predictions == ("job-000000000009",)
    assert {cell.job_id for cell in result.scores.mismatches} == {TAMPERE}


class _FailsFor:
    """A model that answers the first posting and cannot answer a posting with the given word."""

    def __init__(self, word: str):
        self._word = word
        self.prompts: list[str] = []

    def complete(self, messages):
        prompt = messages[-1].content
        self.prompts.append(prompt)
        if self._word in prompt:
            raise LlmError("LLM request failed: timed out")
        reply = (EXAMPLES / "llm" / "extraction-junior-data-engineer.json").read_text(encoding="utf-8")
        return LlmCompletion(text=reply, model="scripted")


def _saved_postings(tmp_path: Path) -> Path:
    save_example_job(tmp_path)
    save_example_job(tmp_path, "ohjelmistokehittaja-tampere.txt")
    return tmp_path / "jobs"


def test_eval_reports_missing_prediction_when_extractor_fails(tmp_path: Path, capsys):
    jobs = _saved_postings(tmp_path)
    source = ExtractorPredictions(JsonJobRepository(jobs), LlmJobExtractor(_FailsFor("Tampere")))
    code = run_eval(
        ["--labels", str(LABELS), "--extractor", "llm", "--jobs", str(jobs)],
        make_fake=_unused,
        make_from_files=_unused,
        make_from_llm=lambda _jobs: source,
    )
    out = capsys.readouterr().out
    assert code == 0
    assert f"{TAMPERE}: LLM request failed: timed out" in out
    assert out.split("missing_predictions\n")[1].startswith(TAMPERE)
    assert f"{HELSINKI} |" not in out


def _unused(*_args):
    raise AssertionError("this source must not be built")


def test_extraction_goes_on_after_a_missing_or_damaged_posting(tmp_path: Path):
    jobs = _saved_postings(tmp_path)
    (jobs / f"{TAMPERE}.json").write_text("{}", encoding="utf-8")
    source = ExtractorPredictions(JsonJobRepository(jobs), LlmJobExtractor(_FailsFor("NEVER-IN-A-PROMPT")))
    result = source.predict([TAMPERE, "job-000000000009", HELSINKI])
    assert [item.job_id for item in result.items] == [HELSINKI]
    assert [item.job_id for item in result.failures] == [TAMPERE, "job-000000000009"]


def test_extractor_does_not_read_the_label_directory(tmp_path: Path, monkeypatch):
    jobs = _saved_postings(tmp_path)
    labels_dir = tmp_path / "labels"
    shutil.copytree(LABELS, labels_dir)
    secret = "note-only-in-the-label"
    _copy_label(labels_dir, HELSINKI, notes=secret, labeler=secret, city=secret)
    labels = read_gold_labels(labels_dir)
    llm = _FailsFor("NEVER-IN-A-PROMPT")
    source = ExtractorPredictions(JsonJobRepository(jobs), LlmJobExtractor(llm))
    opened: list[Path] = []
    real_open = Path.open

    def recording_open(path, *args, **kwargs):
        opened.append(path.resolve())
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", recording_open)
    result = source.predict([label.job_id for label in labels])
    assert [item.job_id for item in result.items] == [HELSINKI, TAMPERE]
    assert opened, "the postings were read"
    assert not [path for path in opened if path.is_relative_to(labels_dir.resolve())]
    assert len(llm.prompts) == 2
    assert not [prompt for prompt in llm.prompts if secret in prompt]


def test_jobs_directory_may_not_be_the_label_directory(tmp_path: Path, capsys):
    for flag, extra in (("--jobs", ["--extractor", "llm"]), ("--predictions", [])):
        code = run_eval(
            ["--labels", str(LABELS), *extra, flag, str(LABELS)],
            make_fake=_unused,
            make_from_files=_unused,
            make_from_llm=_unused,
        )
        assert code == 1
        assert "label directory" in capsys.readouterr().err


def _command(*args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    env["PYTHONIOENCODING"] = "utf-8"
    # A dead address: the model path must fail cleanly without a server.
    env["JOBWATCH_LLM_BASE_URL"] = "http://127.0.0.1:1"
    return subprocess.run(
        [sys.executable, "-m", "jobwatch_intake", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_eval_command_runs_all_three_kinds_of_source(tmp_path: Path):
    jobs = _saved_postings(tmp_path)
    predictions = tmp_path / "predictions"
    predictions.mkdir()
    (predictions / f"{HELSINKI}.json").write_text("{}", encoding="utf-8")
    for extra in (
        ["--fake", "gold"],
        ["--fake", "empty"],
        ["--fake", "shuffled"],
        ["--predictions", str(predictions)],
        ["--extractor", "llm", "--jobs", str(jobs)],
    ):
        done = _command("eval", "--labels", str(LABELS), *extra, "--no-save")
        assert done.returncode == 0, done.stderr
        assert "acc_gold_nonempty" in done.stdout
    assert done.stdout.count("LLM request failed") == 2
    checked = _command("labels", "check", str(LABELS))
    assert checked.returncode == 0, checked.stderr
