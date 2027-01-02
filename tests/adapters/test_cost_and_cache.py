"""Layer: test.
Role: The shared reply cache, model routing, and the monthly budget. All postings, people, and
model replies are made up.
"""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from jobwatch_intake.__main__ import main
from jobwatch_intake.adapters.inbound.routing_eval import routed
from jobwatch_intake.adapters.outbound.json_reply_cache import JsonReplyCache
from jobwatch_intake.adapters.outbound.json_usage_ledger import JsonUsageLedger
from jobwatch_intake.adapters.outbound.llm_extractor import LlmJobExtractor
from jobwatch_intake.adapters.outbound.llm_summarizer import LlmJobSummarizer
from jobwatch_intake.adapters.outbound.openai_llm import OpenAiCompatibleLlm
from jobwatch_intake.adapters.outbound.system_clock import SystemClock
from jobwatch_intake.application.llm import (
    LlmCompletion,
    LlmError,
    LlmUnavailable,
)
from jobwatch_intake.application.ports import Predictions
from jobwatch_intake.application.reply_cache import PostingReplies, request_key
from jobwatch_intake.application.routing import RoutedExtractor, RoutedSummarizer
from jobwatch_intake.application.usage import BudgetExceeded, CostMeter, MeteredLlm
from jobwatch_intake.domain.scoring import Extraction
from jobwatch_intake.domain.usage import Prices
from tests.review_setup import save_example_job

ROOT = Path(__file__).resolve().parents[2]
SUMMARY = (ROOT / "examples/llm/summary-junior-data-engineer.json").read_text(encoding="utf-8")
EXTRACTION = (ROOT / "examples/llm/extraction-junior-data-engineer.json").read_text(
    encoding="utf-8"
)


class CountingLlm:
    def __init__(self, *replies: str, tokens: tuple[int, int] | None = None):
        self.replies = list(replies)
        self.calls = 0
        self.tokens = tokens or (None, None)

    def complete(self, messages):
        self.calls += 1
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return LlmCompletion(reply, "server-name", *self.tokens)


def example_job(tmp_path: Path):
    from jobwatch_intake.adapters.outbound.json_job_repository import JsonJobRepository

    job_id = save_example_job(tmp_path)
    return JsonJobRepository(tmp_path / "jobs").get(job_id)


def meter_for(tmp_path: Path, user: str = "user-a", budget: float | None = None) -> CostMeter:
    return CostMeter(JsonUsageLedger(tmp_path / "usage.jsonl"), user, SystemClock(), budget)


def test_one_posting_is_read_once_for_every_user(tmp_path: Path):
    job = example_job(tmp_path)
    llm = CountingLlm(EXTRACTION)
    store = JsonReplyCache(tmp_path / "cache")
    for user in ("user-a", "user-b"):
        meter = meter_for(tmp_path, user)
        replies = PostingReplies(store, "extraction", "m", meter)
        metered = MeteredLlm(llm, meter, "extraction", "m", Prices(1, 1))
        extraction = LlmJobExtractor(metered, cache=replies).extract(job)
        assert extraction.job_id == job.id
    assert llm.calls == 1
    entries = JsonUsageLedger(tmp_path / "usage.jsonl").entries()
    assert [(item.user_id, item.cached) for item in entries] == [
        ("user-a", False),
        ("user-b", True),
    ]
    assert entries[1].cost_usd == 0.0


def test_the_same_words_under_another_job_id_get_their_own_id(tmp_path: Path):
    job = example_job(tmp_path)
    other = dataclasses.replace(job, id="job-ffffffffffff")
    llm = CountingLlm(EXTRACTION)
    extractor = LlmJobExtractor(
        llm, cache=PostingReplies(JsonReplyCache(tmp_path / "c"), "extraction", "m")
    )
    assert extractor.extract(job).job_id == job.id
    assert extractor.extract(other).job_id == other.id
    assert llm.calls == 1


def test_a_changed_posting_model_or_step_is_not_served_from_the_cache(tmp_path: Path):
    job = example_job(tmp_path)
    llm = CountingLlm(SUMMARY)
    store = JsonReplyCache(tmp_path / "c")

    def summarize(posting, model="m", step="summary"):
        LlmJobSummarizer(llm, PostingReplies(store, step, model)).summarize(posting)

    summarize(job)
    summarize(job)
    assert llm.calls == 1
    summarize(dataclasses.replace(job, text=job.text + " One more line."))
    summarize(job, model="other")
    summarize(job, step="other")
    assert llm.calls == 4


def test_only_an_accepted_reply_is_stored_and_a_bad_stored_one_is_replaced(tmp_path: Path):
    job = example_job(tmp_path)
    store = JsonReplyCache(tmp_path / "c")
    broken = LlmJobSummarizer(CountingLlm("not json"), PostingReplies(store, "summary", "m"))
    with pytest.raises(LlmError):
        broken.summarize(job)
    assert not list((tmp_path / "c").glob("*.json"))
    # The second try is accepted and is stored under the first request.
    llm = CountingLlm("not json", SUMMARY)
    summarizer = LlmJobSummarizer(llm, PostingReplies(store, "summary", "m"))
    summarizer.summarize(job)
    summarizer.summarize(job)
    assert llm.calls == 2
    [stored] = (tmp_path / "c").glob("*.json")
    stored.write_text(json.dumps({"reply": '{"sentences": ["Planted."]}'}), encoding="utf-8")
    llm.replies = [SUMMARY]
    assert "Planted" not in summarizer.summarize(job).text
    assert llm.calls == 3


def test_a_cache_key_cannot_name_a_file_outside_the_directory(tmp_path: Path):
    with pytest.raises(ValueError):
        JsonReplyCache(tmp_path).put("../outside", "x")
    assert len(request_key("summary", "m", ())) == 64


def test_two_users_share_replies_and_nothing_of_their_own(tmp_path: Path, monkeypatch):
    """The whole pipeline: user B gets user A's replies, and B's own score and letter."""
    shared = tmp_path / "shared"
    monkeypatch.setenv("JOBWATCH_SHARED_DIR", str(shared))
    example = json.loads((ROOT / "examples/profile.json").read_text(encoding="utf-8"))
    secrets = {}
    for user in ("a", "b"):
        data = tmp_path / user
        data.mkdir()
        secret = f"zebrasecret{user}"
        secrets[user] = secret
        profile = json.loads(json.dumps(example))
        profile["cv_text"] += f" {secret}"
        (data / "profile.json").write_text(json.dumps(profile), encoding="utf-8")
        monkeypatch.setenv("JOBWATCH_USER_ID", f"user-{user}")
        assert main(["demo", "--prepare-only", "--data", str(data)]) == 0
    stored = "".join(path.read_text(encoding="utf-8") for path in shared.rglob("*") if path.is_file())
    assert secrets["a"] not in stored and secrets["b"] not in stored
    entries = JsonUsageLedger(shared / "usage.jsonl").entries()
    by_user = {
        user: [item.cached for item in entries if item.user_id == user]
        for user in ("user-a", "user-b")
    }
    assert by_user == {"user-a": [False, False], "user-b": [True, True]}


def test_the_cache_can_be_switched_off(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("JOBWATCH_LLM_CACHE", "off")
    assert main(["demo", "--prepare-only", "--data", str(tmp_path)]) == 0
    assert not (tmp_path / "llm_cache").exists()


def test_over_the_budget_no_model_is_called_but_the_cache_still_answers(tmp_path: Path):
    job = example_job(tmp_path)
    llm = CountingLlm(SUMMARY, tokens=(600_000, 0))
    meter = meter_for(tmp_path, budget=1.0)
    replies = PostingReplies(JsonReplyCache(tmp_path / "c"), "summary", "m", meter)
    summarizer = LlmJobSummarizer(MeteredLlm(llm, meter, "summary", "m", Prices(1, 1)), replies)
    summarizer.summarize(job)
    # 0.6 of 1 USD: one more call is allowed and takes the user over.
    summarizer.summarize(dataclasses.replace(job, text=job.text + " Two."))
    with pytest.raises(BudgetExceeded, match="used up"):
        summarizer.summarize(dataclasses.replace(job, text=job.text + " Three."))
    assert llm.calls == 2
    summarizer.summarize(job)
    assert llm.calls == 2
    # Another user of the same ledger has a budget of their own.
    meter_for(tmp_path, "user-b", budget=1.0).check(Prices(1, 1))


def test_a_budget_without_a_price_refuses_and_missing_token_counts_are_estimated(tmp_path: Path):
    with pytest.raises(BudgetExceeded, match="price"):
        meter_for(tmp_path, budget=5.0).check(None)
    meter_for(tmp_path).check(None)
    meter = meter_for(tmp_path)
    MeteredLlm(CountingLlm("x" * 40), meter, "sql", "m", None).complete(())
    [entry] = JsonUsageLedger(tmp_path / "usage.jsonl").entries()
    assert (entry.model, entry.completion_tokens, entry.cost_usd, entry.estimated) == (
        "m",
        10,
        None,
        True,
    )


def test_a_ledger_that_cannot_be_read_stops_a_limited_user(tmp_path: Path):
    (tmp_path / "usage.jsonl").mkdir()
    with pytest.raises(BudgetExceeded, match="cannot be read"):
        meter_for(tmp_path, budget=5.0).check(Prices(1, 1))


def test_a_money_setting_that_cannot_be_read_stops_the_run(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setenv("JOBWATCH_MONTHLY_BUDGET_USD", "ten")
    assert main(["demo", "--prepare-only", "--data", str(tmp_path)]) == 1
    assert "JOBWATCH_MONTHLY_BUDGET_USD" in capsys.readouterr().err


def test_over_budget_the_demo_says_so(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setenv("JOBWATCH_MONTHLY_BUDGET_USD", "0")
    assert main(["demo", "--prepare-only", "--data", str(tmp_path)]) == 1
    assert "budget" in capsys.readouterr().err


def _http_error(code: int):
    import io
    import urllib.error

    def raise_it(*_args, **_kwargs):
        raise urllib.error.HTTPError("http://x", code, "nope", {}, io.BytesIO())

    return raise_it


@pytest.mark.parametrize("code, transient", [(503, True), (429, True), (400, False), (401, False)])
def test_only_a_busy_or_broken_server_is_worth_another_try(monkeypatch, code, transient):
    monkeypatch.setattr("urllib.request.urlopen", _http_error(code))
    with pytest.raises(LlmError) as caught:
        OpenAiCompatibleLlm().complete(())
    assert isinstance(caught.value, LlmUnavailable) is transient


def test_token_counts_are_read_from_the_server():
    body = {
        "choices": [{"message": {"content": "hi"}}],
        "usage": {"prompt_tokens": 7, "completion_tokens": -1},
    }
    llm = OpenAiCompatibleLlm(post=lambda *_: json.dumps(body).encode())
    completion = llm.complete(())
    assert (completion.prompt_tokens, completion.completion_tokens) == (7, None)


def test_the_router_moves_to_the_large_model_when_the_small_reply_is_unusable(tmp_path: Path):
    job = example_job(tmp_path)
    small, large = CountingLlm("not json"), CountingLlm(EXTRACTION)
    RoutedExtractor(LlmJobExtractor(small), LlmJobExtractor(large)).extract(job)
    assert (small.calls, large.calls) == (2, 1)
    small, large = CountingLlm(EXTRACTION), CountingLlm(EXTRACTION)
    finnish = dataclasses.replace(job, language=type(job.language).fi)
    router = RoutedExtractor(LlmJobExtractor(small), LlmJobExtractor(large))
    router.extract(job)
    router.extract(finnish)
    assert (small.calls, large.calls) == (1, 1)
    small, large = CountingLlm("not json"), CountingLlm(SUMMARY)
    RoutedSummarizer(LlmJobSummarizer(small), LlmJobSummarizer(large)).summarize(job)
    assert large.calls == 1


def test_eval_routing_compares_the_three(tmp_path: Path, capsys):
    labels = ROOT / "examples/labels"
    jobs = tmp_path / "jobs"
    main([str(ROOT / "examples/junior-data-engineer-helsinki.txt"), "--out", str(jobs)])
    main([str(ROOT / "examples/ohjelmistokehittaja-tampere.txt"), "--out", str(jobs)])
    assert main(["eval", "routing", "--labels", str(labels), "--jobs", str(jobs), "--fake"]) == 0
    out = capsys.readouterr().out
    assert "field | small | large | routed" in out
    # Both labelled example postings are short and English, so both stay small.
    assert "postings the router sends to the large model: 0 of 2" in out
    assert "No model was called" in out


def test_eval_routing_needs_one_source(tmp_path: Path, monkeypatch, capsys):
    base = ["eval", "routing", "--labels", str(ROOT / "examples/labels"), "--jobs", str(tmp_path)]
    with pytest.raises(SystemExit):
        main(base)
    with pytest.raises(SystemExit):
        main(base + ["--small", str(tmp_path)])
    main([str(ROOT / "examples/junior-data-engineer-helsinki.txt"), "--out", str(tmp_path)])
    main([str(ROOT / "examples/ohjelmistokehittaja-tampere.txt"), "--out", str(tmp_path)])
    monkeypatch.delenv("JOBWATCH_LLM_SMALL_MODEL", raising=False)
    assert main(base + ["--real-llm"]) == 1
    assert "JOBWATCH_LLM_SMALL_MODEL" in capsys.readouterr().err


def test_the_routed_column_takes_the_large_answer_where_the_app_would(tmp_path: Path):
    job = example_job(tmp_path)
    long_job = dataclasses.replace(job, id="job-ffffffffffff", text="x" * 3000)
    silent = dataclasses.replace(job, id="job-eeeeeeeeeeee")
    jobs = {item.id: item for item in (job, long_job, silent)}
    small = Predictions((Extraction(job.id, ("small",)), Extraction(long_job.id, ("small",))))
    large = Predictions(tuple(Extraction(job_id, ("large",)) for job_id in jobs))
    mixed, to_large = routed(jobs, small, large)
    assert to_large == 2
    assert [item.skills_required[0] for item in mixed.items] == ["small", "large", "large"]


@pytest.mark.parametrize(
    "name, value",
    [("JOBWATCH_USER_ID", "Anna"), ("JOBWATCH_LLM_PRICE_IN_PER_MTOK", "-1")],
)
def test_prepare_and_usage_name_a_bad_setting(tmp_path: Path, monkeypatch, capsys, name, value):
    save_example_job(tmp_path)
    monkeypatch.setenv(name, value)
    assert main(["prepare", "job-a1abfcca01d0", "--data", str(tmp_path)]) == 1
    assert name in capsys.readouterr().err


class SlowLlm(CountingLlm):
    def complete(self, messages):
        time.sleep(0.2)
        return super().complete(messages)


def test_calls_at_the_same_time_do_not_add_to_the_overshoot(tmp_path: Path):
    """The budget holds one call. Eight threads with ledgers of their own get exactly one."""
    llm = SlowLlm("ok", tokens=(1_000_000, 0))
    refused = []

    def call():
        metered = MeteredLlm(llm, meter_for(tmp_path, budget=1.0), "summary", "m", Prices(1, 1))
        try:
            metered.complete([])
        except BudgetExceeded:
            refused.append(1)

    threads = [threading.Thread(target=call) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert (llm.calls, len(refused)) == (1, 7)


def test_the_budget_lock_holds_across_processes_and_gives_up(tmp_path: Path):
    ledger = tmp_path / "usage.jsonl"
    code = (
        "import sys, pathlib\n"
        "from jobwatch_intake.adapters.outbound.json_usage_ledger import JsonUsageLedger\n"
        "with JsonUsageLedger(pathlib.Path(sys.argv[1])).exclusive('user-a'):\n"
        "    print('held', flush=True)\n"
        "    sys.stdin.readline()\n"
    )
    holder = subprocess.Popen(
        [sys.executable, "-c", code, str(ledger)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    try:
        assert holder.stdout.readline().strip() == "held"
        with pytest.raises(LlmUnavailable):
            with JsonUsageLedger(ledger, lock_wait_seconds=0.2).exclusive("user-a"):
                pass
        # Another user does not wait.
        with JsonUsageLedger(ledger, lock_wait_seconds=0.2).exclusive("user-b"):
            pass
    finally:
        holder.communicate("\n", timeout=30)
    with JsonUsageLedger(ledger, lock_wait_seconds=5).exclusive("user-a"):
        pass
