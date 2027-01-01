"""Layer: adapters.inbound.
Role: The command find-jobs, and the comparison of the three search methods for eval search.
Depends on: the standard library, pydantic, application, domain, and the inbound adapters.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable

from pydantic import BaseModel, ConfigDict

from jobwatch_intake.adapters.inbound.eval_set import EvalSetError
from jobwatch_intake.adapters.inbound.eval_text import one_line
from jobwatch_intake.adapters.inbound.fit_labels import FitLabelError, read_fit_labels
from jobwatch_intake.application.job_search import (
    Method,
    MethodScore,
    RankPostings,
    compare_methods,
    posting_text,
)
from jobwatch_intake.application.ports import (
    JobRepository,
    ProfileRepository,
    UnreadableProfile,
)
from jobwatch_intake.domain.profile import InvalidProfile

K = 5
NOTE = "The vector method uses a word-hash stand-in, not an embedding model."


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Posting(_Strict):
    id: str
    title: str
    company: str
    location: str
    text: str


class _Person(_Strict):
    name: str
    query: str
    fit: list[str]


class _Search(_Strict):
    postings: list[_Posting]
    people: list[_Person]


def search_cases(set_dir: Path) -> list[tuple[str, dict[str, str], set[str]]]:
    path = set_dir / "search.json"
    try:
        data = _Search.model_validate_json(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise EvalSetError(f"{path.name} has the wrong shape: {exc}") from exc
    documents = {
        item.id: "\n".join((item.title, item.company, item.location, item.text))
        for item in data.postings
    }
    for person in data.people:
        if not person.fit or set(person.fit) - set(documents):
            raise EvalSetError(f"search.json: the fit list of {person.name}")
    return [(person.query, documents, set(person.fit)) for person in data.people]


def search_metrics(set_dir: Path, ranker: RankPostings) -> dict[str, float]:
    cases = search_cases(set_dir)
    metrics: dict[str, float] = {
        "search_postings": len(cases[0][1]) if cases else 0,
        "search_queries": len(cases),
    }
    for method, score in compare_methods(ranker, cases, K).items():
        metrics[f"search_{method.value}_precision_at_{K}"] = score.precision
        metrics[f"search_{method.value}_recall_at_{K}"] = score.recall
        metrics[f"search_{method.value}_mrr"] = score.reciprocal_rank
    return metrics


def _table(scores: dict[Method, MethodScore], k: int) -> str:
    lines = [f"{'method':<9} precision@{k}  recall@{k}    MRR"]
    for method, score in scores.items():
        lines.append(
            f"{method.value:<9} {score.precision:>11.3f} {score.recall:>9.3f}"
            f" {score.reciprocal_rank:>6.3f}"
        )
    return "\n".join(lines)


def run_search_eval(
    argv: list[str], *, make_ranker: Callable[[], RankPostings], make_jobs, make_profiles
) -> int:
    parser = argparse.ArgumentParser(
        prog="eval search",
        description="Compare full-text, vector, and merged (RRF) search on fit / not fit labels.",
    )
    parser.add_argument("--set", type=Path, default=Path("examples/eval"), help="fake set")
    parser.add_argument("--fit", type=Path, help="your filled CSV of fit-labels, not the fake set")
    parser.add_argument("--data", type=Path, default=Path("data"), help="with --fit")
    parser.add_argument("--query", help="with --fit; default: the skills in your profile")
    parser.add_argument("--k", type=int, default=K)
    args = parser.parse_args(argv)
    if args.k < 1:
        parser.error("--k must be 1 or more")
    try:
        if args.fit is None:
            cases = search_cases(args.set)
            print("Fake postings and fake people, written with the code.")
        else:
            answers, _ = read_fit_labels(args.fit)
            jobs = {job.id: job for job in make_jobs(args.data / "jobs").list_all()}
            documents = {
                job_id: posting_text(jobs[job_id]) for job_id in answers if job_id in jobs
            }
            fitting = {job_id for job_id in documents if answers[job_id]}
            query = args.query
            if query is None:
                query = " ".join(make_profiles(args.data / "profile.json").load().skills)
            cases = [(query, documents, fitting)]
            print(f"{len(documents)} labelled postings, {len(fitting)} marked fit.")
        scores = compare_methods(make_ranker(), cases, args.k)
    except (
        EvalSetError,
        FitLabelError,
        UnreadableProfile,
        InvalidProfile,
        OSError,
        ValueError,
    ) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(NOTE)
    print(_table(scores, args.k))
    return 0


def run_find_jobs(
    argv: list[str],
    *,
    make_ranker: Callable[[], RankPostings],
    make_jobs: Callable[[Path], JobRepository],
    make_profiles: Callable[[Path], ProfileRepository],
) -> int:
    parser = argparse.ArgumentParser(
        prog="find-jobs", description=f"Rank your saved postings for a query. {NOTE}"
    )
    parser.add_argument("query", nargs="?", help="default: the skills in your profile")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--method", choices=[m.value for m in Method], default=Method.rrf.value)
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("--limit must be 1 or more")
    try:
        query = args.query
        if query is None:
            query = " ".join(make_profiles(args.data / "profile.json").load().skills)
        jobs = {job.id: job for job in make_jobs(args.data / "jobs").list_all()}
    except (UnreadableProfile, InvalidProfile, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    documents = {job_id: posting_text(job) for job_id, job in jobs.items()}
    ranking = make_ranker().execute(query, documents)[Method(args.method)]
    if not ranking:
        print("No saved posting matches." if jobs else "No saved postings.")
    for job_id, score in ranking[: args.limit]:
        job = jobs[job_id]
        line = f"{score:.4f} {job_id} | {job.title} | {job.company} | {job.location or ''}"
        encoding = sys.stdout.encoding or "utf-8"
        print(one_line(line).encode(encoding, "replace").decode(encoding))
    return 0
