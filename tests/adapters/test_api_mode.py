"""Layer: test.
Role: API mode with a fake model: nothing is invented, the cap holds, the key stays out of sight.
Depends on: adapters, application, domain, and FastAPI TestClient. No real API is called.
"""

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient

from jobwatch_intake.adapters.inbound.review_app import create_review_app
from jobwatch_intake.adapters.inbound.tailor_cli import run_tailor
from jobwatch_intake.adapters.inbound.tailoring_panel import Tailoring
from jobwatch_intake.adapters.outbound.claude_tailor import MODEL, PRICES, ClaudeTailor
from jobwatch_intake.adapters.outbound.json_application_repository import JsonApplicationRepository
from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository
from jobwatch_intake.adapters.outbound.json_profile_repository import JsonProfileRepository
from jobwatch_intake.adapters.outbound.json_review_repository import JsonReviewRepository
from jobwatch_intake.adapters.outbound.json_tailoring_repository import JsonTailoringRepository
from jobwatch_intake.adapters.outbound.json_usage_ledger import JsonUsageLedger
from jobwatch_intake.adapters.outbound.local_user_data import LocalFiles
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.api_budget import ApiBudget
from jobwatch_intake.application.llm import InvalidReply, LlmError, LlmUnavailable
from jobwatch_intake.application.review import LoadReview, MarkReviewShown
from jobwatch_intake.application.tailor import LoadTailored, TailorDocuments
from jobwatch_intake.application.usage import BudgetExceeded, CostMeter
from jobwatch_intake.domain.profile import CvSection, SectionKind
from jobwatch_intake.domain.tailoring import InvalidPlan, cv_units, section_units, untraceable_lines
from tests.review_setup import prepared

KEY = "sk-ant-test-not-a-real-key-000000"
BASE = "http://127.0.0.1"


class FakeMessages:
    """Stands where client.messages is. answer builds the reply text from the sent request."""

    def __init__(self, answer, stop_reason="end_turn", error=None):
        self.answer, self.stop_reason, self.error = answer, stop_reason, error
        self.sent: list[dict] = []

    def create(self, **kwargs):
        self.sent.append(kwargs)
        if self.error:
            raise self.error
        body = json.loads(kwargs["messages"][0]["content"])
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            content=[SimpleNamespace(type="text", text=self.answer(body))],
            usage=SimpleNamespace(input_tokens=1000, output_tokens=200),
        )


def plan(body, **changes):
    sections = body["cv_sections"]
    values = {
        "letter_units": [sections[-1]["lines"][0]["id"], sections[0]["lines"][0]["id"]],
        "skills": body["allowed_skills"][:2],
        "section_order": [section["id"] for section in reversed(sections)],
        "lead_units": [sections[-1]["lines"][0]["id"]],
    }
    values.update(changes)
    return json.dumps(values)


def make_budget(data: Path, cap=1.0, total=None):
    ledger = JsonUsageLedger(data / "usage.jsonl")
    meter = CostMeter(ledger, "user-local", SystemClock(), total)
    return ApiBudget(ledger, meter, SystemClock(), cap, PRICES)


def make_parts(data: Path, messages: FakeMessages, cap=1.0, total=None):
    reviews = JsonReviewRepository(data / "reviews")
    jobs = JsonJobRepository(data / "jobs")
    profiles = JsonProfileRepository(data / "profile.json")
    records = JsonTailoringRepository(data / "tailored")
    budget = make_budget(data, cap, total)
    tailor = ClaudeTailor(KEY, budget, client=SimpleNamespace(messages=messages))
    run = TailorDocuments(
        reviews, jobs, profiles, JsonApplicationRepository(data / "applications"),
        records, tailor, SystemClock(),
    ).execute
    load = LoadTailored(reviews, jobs, profiles, records).execute
    return run, load, budget


def profile_of(data: Path):
    return JsonProfileRepository(data / "profile.json").load()


def test_the_letter_code_assembles_passes_the_same_check(tmp_path: Path):
    application_id = prepared(tmp_path)
    view = make_parts(tmp_path, FakeMessages(plan))[1](application_id)
    assert untraceable_lines(view.letter.body, view.job, view.profile) == ()


def test_a_good_plan_gives_a_letter_of_cv_words_only(tmp_path: Path):
    application_id = prepared(tmp_path)
    messages = FakeMessages(plan)
    run, load, budget = make_parts(tmp_path, messages)
    assert load(application_id).source == "code"
    run(application_id)
    view = load(application_id)
    profile = profile_of(tmp_path)
    assert view.source == "claude" and view.model == MODEL
    assert untraceable_lines(view.letter.body, view.job, profile) == ()
    units = {unit.text for unit in cv_units(profile)}
    copied = [line[2:] for line in view.letter.body.split("\n") if line.startswith("- ")]
    assert copied and set(copied) <= units
    # Every section stays, unchanged, in the suggested order.
    assert [section.id for section in view.sections] == [s.id for s in reversed(profile.sections)]
    assert {section.text for section in view.sections} == {s.text for s in profile.sections}
    assert budget.spent_usd() == pytest.approx(PRICES.cost(1000, 200))
    sent = messages.sent[0]
    assert sent["model"] == "claude-haiku-5-5"
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert profile.display_name not in sent["messages"][0]["content"]


@pytest.mark.parametrize(
    "changes",
    (
        {"skills": ["kubernetes"]},
        {"skills": ["I have 10 years of Python"]},
        {"letter_units": ["cv-invented#1"]},
        {"letter_units": ["I led a team of 12 engineers."]},
        {"letter_units": []},
        {"section_order": ["cv-nothing"]},
        {"lead_units": ["cv-skills#99"]},
    ),
)
def test_a_plan_that_names_anything_outside_the_cv_is_refused_whole(tmp_path: Path, changes):
    application_id = prepared(tmp_path)
    run, load, budget = make_parts(tmp_path, FakeMessages(lambda body: plan(body, **changes)))
    with pytest.raises(InvalidPlan):
        run(application_id)
    assert load(application_id).source == "code"
    assert not (tmp_path / "tailored").exists()
    # The call was made, so it is paid for and counted.
    assert budget.spent_usd() > 0


def test_a_skill_on_the_profile_that_the_posting_does_not_name_is_refused(tmp_path: Path):
    application_id = prepared(tmp_path)
    path = tmp_path / "profile.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["skills"].append("cobol")
    path.write_text(json.dumps(stored), encoding="utf-8")
    # The profile changed, so the review is stale and nothing is sent.
    messages = FakeMessages(plan)
    run, load, _ = make_parts(tmp_path, messages)
    with pytest.raises(Exception, match="changed since this review"):
        run(application_id)
    assert messages.sent == []
    assert load(application_id).outdated


def test_a_stored_result_is_dropped_when_the_cv_changes(tmp_path: Path):
    application_id = prepared(tmp_path)
    run, load, _ = make_parts(tmp_path, FakeMessages(plan))
    run(application_id)
    path = tmp_path / "profile.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["location"] = "Oulu"
    path.write_text(json.dumps(stored), encoding="utf-8")
    view = load(application_id)
    assert view.source == "code" and view.api_result_ignored and view.outdated


def test_the_stored_record_holds_ids_and_no_cv_text_or_key(tmp_path: Path):
    application_id = prepared(tmp_path)
    run, _, _ = make_parts(tmp_path, FakeMessages(plan))
    run(application_id)
    text = (tmp_path / "tailored" / f"{application_id}.json").read_text(encoding="utf-8")
    for section in profile_of(tmp_path).sections:
        assert section.text not in text
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert KEY.encode() not in path.read_bytes()


def test_export_and_delete_cover_the_record(tmp_path: Path):
    application_id = prepared(tmp_path)
    make_parts(tmp_path, FakeMessages(plan))[0](application_id)
    files = LocalFiles(tmp_path, own_cache=True)
    assert f"tailored/{application_id}.json" in dict(files.export())
    files.delete()
    assert not (tmp_path / "tailored").exists()


def test_email_and_phone_are_masked_before_they_leave(tmp_path: Path):
    application_id = prepared(tmp_path)
    path = tmp_path / "jobs"
    job_file = next(path.glob("job-*.json"))
    job = JsonJobRepository(path).get(job_file.stem)
    messages = FakeMessages(plan)
    run, _, _ = make_parts(tmp_path, messages)
    from jobwatch_intake.adapters.outbound.claude_tailor import request_text
    from jobwatch_intake.application.tailor import TailorRequest

    section = CvSection("cv-x1", SectionKind.summary, "Contact", "Mail me: a.b@example.com, +358 40 1234567.")
    extraction = JsonReviewRepository(tmp_path / "reviews").get(application_id).extraction
    sent = request_text(TailorRequest(job, extraction, (section,), ()))
    assert "example.com" not in sent and "1234567" not in sent


@pytest.mark.parametrize("cap", (0.0, 0.001))
def test_a_call_that_could_pass_the_cap_is_not_made(tmp_path: Path, cap):
    application_id = prepared(tmp_path)
    messages = FakeMessages(plan)
    run, _, _ = make_parts(tmp_path, messages, cap=cap)
    with pytest.raises(BudgetExceeded):
        run(application_id)
    assert messages.sent == []


def test_the_cap_counts_the_month_and_stops_later_calls(tmp_path: Path):
    application_id = prepared(tmp_path)
    messages = FakeMessages(plan)
    run, _, budget = make_parts(tmp_path, messages, cap=0.02)
    budget.record(MODEL, 0, 36_000)  # 0.018 USD already used
    with pytest.raises(BudgetExceeded):
        run(application_id)
    assert messages.sent == []


def test_the_budget_for_all_models_also_stops_the_api(tmp_path: Path):
    application_id = prepared(tmp_path)
    messages = FakeMessages(plan)
    run, _, _ = make_parts(tmp_path, messages, total=0.0)
    with pytest.raises(BudgetExceeded):
        run(application_id)
    assert messages.sent == []


def test_no_call_when_the_ledger_cannot_be_written(tmp_path: Path):
    application_id = prepared(tmp_path)
    messages = FakeMessages(plan)
    run, _, _ = make_parts(tmp_path, messages)
    (tmp_path / "usage.jsonl").unlink(missing_ok=True)
    (tmp_path / "usage.jsonl").mkdir()
    with pytest.raises(BudgetExceeded):
        run(application_id)
    assert messages.sent == []


def _request():
    return httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def test_a_call_with_no_answer_is_counted_at_its_worst_case(tmp_path: Path):
    application_id = prepared(tmp_path)
    error = anthropic.APITimeoutError(request=_request())
    run, _, budget = make_parts(tmp_path, FakeMessages(plan, error=error))
    with pytest.raises(LlmUnavailable):
        run(application_id)
    assert budget.spent_usd() > PRICES.cost(1000, 7000)


def test_a_refused_request_costs_nothing_and_says_only_the_status(tmp_path: Path):
    application_id = prepared(tmp_path)
    error = anthropic.AuthenticationError(
        f"bad key {KEY}", response=httpx2.Response(401, request=_request()), body=None
    )
    run, _, budget = make_parts(tmp_path, FakeMessages(plan, error=error))
    with pytest.raises(LlmError) as failed:
        run(application_id)
    assert "401" in str(failed.value) and KEY not in str(failed.value)
    assert budget.spent_usd() == 0


@pytest.mark.parametrize(
    "messages",
    (FakeMessages(plan, stop_reason="refusal"), FakeMessages(lambda body: "not json")),
)
def test_an_unusable_answer_is_an_error_and_nothing_is_stored(tmp_path: Path, messages):
    application_id = prepared(tmp_path)
    run, _, budget = make_parts(tmp_path, messages)
    with pytest.raises(InvalidReply):
        run(application_id)
    assert not (tmp_path / "tailored").exists() and budget.spent_usd() > 0


def test_the_real_sdk_sends_the_request_the_api_expects(tmp_path: Path):
    """The official client over a fake transport: no network."""
    application_id = prepared(tmp_path)
    seen = {}

    def answer(request):
        body = json.loads(request.content)
        seen.update(body=body, url=str(request.url))
        content = json.loads(body["messages"][0]["content"])
        return httpx2.Response(
            200,
            json={
                "id": "msg_fake", "type": "message", "role": "assistant", "model": MODEL,
                "content": [{"type": "text", "text": plan(content)}],
                "stop_reason": "end_turn", "stop_sequence": None,
                "usage": {"input_tokens": 500, "output_tokens": 100},
            },
        )

    client = anthropic.Anthropic(
        api_key=KEY, base_url="https://api.anthropic.com",
        http_client=httpx2.Client(transport=httpx2.MockTransport(answer)), max_retries=0,
    )
    budget = make_budget(tmp_path)
    tailor = ClaudeTailor(KEY, budget, client=client)
    TailorDocuments(
        JsonReviewRepository(tmp_path / "reviews"), JsonJobRepository(tmp_path / "jobs"),
        JsonProfileRepository(tmp_path / "profile.json"),
        JsonApplicationRepository(tmp_path / "applications"),
        JsonTailoringRepository(tmp_path / "tailored"), tailor, SystemClock(),
    ).execute(application_id)
    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["body"]["model"] == MODEL
    assert "temperature" not in seen["body"] and "thinking" not in seen["body"]
    assert budget.spent_usd() == pytest.approx(PRICES.cost(500, 100))


def _app(data: Path, tailoring: Tailoring):
    reviews = JsonReviewRepository(data / "reviews")
    load = LoadReview(
        reviews, JsonJobRepository(data / "jobs"), JsonProfileRepository(data / "profile.json"),
        JsonApplicationRepository(data / "applications"),
    )
    return create_review_app(
        load, MarkReviewShown(reviews, SystemClock()), None, None, tailoring=tailoring
    )


def _csrf(html: str) -> str:
    marker = "name='csrf_token' value='"
    start = html.index(marker) + len(marker)
    return html[start : html.index("'", start)]


def test_screen_says_what_is_sent_and_sends_only_on_the_button(tmp_path: Path):
    application_id = prepared(tmp_path)
    messages = FakeMessages(plan)
    run, load, _ = make_parts(tmp_path, messages)
    client = TestClient(_app(tmp_path, Tailoring(load, run, "")), base_url=BASE)
    url = f"/applications/{application_id}"
    page = client.get(url).text
    assert "Sent to Anthropic" in page and "Send to Claude" in page
    assert messages.sent == []
    assert client.post(f"{url}/tailor", data={"csrf_token": "no"}).status_code == 403
    assert messages.sent == []
    done = client.post(f"{url}/tailor", data={"csrf_token": _csrf(page)})
    assert done.status_code == 200 and "Suggested CV section order" in done.text
    assert len(messages.sent) == 1 and KEY not in done.text


def test_screen_with_api_mode_off_offers_no_button(tmp_path: Path):
    application_id = prepared(tmp_path)
    load = make_parts(tmp_path, FakeMessages(plan))[1]
    client = TestClient(_app(tmp_path, Tailoring(load, None)), base_url=BASE)
    page = client.get(f"/applications/{application_id}").text
    assert "API mode is off" in page and "Send to Claude" not in page
    # A real form token from the same page does not turn it on.
    response = client.post(
        f"/applications/{application_id}/tailor", data={"csrf_token": _csrf(page)}
    )
    assert response.status_code == 409 and "nothing was sent" in response.text


def test_command_prints_the_result_and_refuses_when_off(tmp_path: Path, capsys):
    application_id = prepared(tmp_path)
    run, load, _ = make_parts(tmp_path, FakeMessages(plan))
    argv = [application_id, "--data", str(tmp_path)]
    assert run_tailor(argv, make_tailoring=lambda data: Tailoring(load, None)) == 1
    assert "API mode is off" in capsys.readouterr().err
    assert run_tailor(argv, make_tailoring=lambda data: Tailoring(load, run, "")) == 0
    assert "Dear hiring team," in capsys.readouterr().out
