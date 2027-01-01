"""Layer: adapters.inbound.
Role: The fake-data measurements of HTML reading (per field) and retrieval, for eval html,
eval retrieval, and eval gate.
Depends on: the standard library, pydantic, application, domain, and eval_set.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from pydantic import BaseModel, ConfigDict

from jobwatch_intake.adapters.inbound.eval_set import EvalSetError
from jobwatch_intake.application.import_job_page import JobPage, JobPageParser
from jobwatch_intake.application.retrieval import IndexDocument, Retrieve
from jobwatch_intake.domain.chunking import DocumentKind
from jobwatch_intake.domain.field_accuracy import field_accuracy, score_page, text_is_right

RECALL_AT = 3


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Page(_Strict):
    file: str
    title: Optional[str]
    company: Optional[str]
    location: Optional[str]
    url: Optional[str]
    language: Optional[str]
    published_at: Optional[str]
    deadline: Optional[str]
    text_contains: list[str]
    text_excludes: list[str]


class _Pages(_Strict):
    pages: list[_Page]


class _Document(_Strict):
    user: str
    id: str
    kind: DocumentKind
    text: str


class _Query(_Strict):
    user: str
    query: str
    relevant: list[str]


class _Retrieval(_Strict):
    documents: list[_Document]
    queries: list[_Query]


def _load(model: type[_Strict], path: Path):
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise EvalSetError(f"{path.name} has the wrong shape: {exc}") from exc


def _values(page: JobPage) -> dict[str, Optional[str]]:
    return {
        "title": page.title,
        "company": page.company,
        "location": page.location,
        "url": page.url,
        "language": page.language,
        "published_at": page.published_at.isoformat() if page.published_at else None,
        "deadline": page.deadline.isoformat() if page.deadline else None,
    }


def html_metrics(set_dir: Path, parser: JobPageParser) -> tuple[dict, list[str]]:
    """The metrics, and one line for every field that was read wrong."""
    folder = set_dir / "html"
    scores, wrong = [], []
    for expected in _load(_Pages, folder / "expected.json").pages:
        page = parser.parse((folder / expected.file).read_text(encoding="utf-8-sig"))
        found = _values(page)
        score = score_page(
            expected.model_dump(),
            found,
            text_is_right(page.text, expected.text_contains, expected.text_excludes),
        )
        scores.append(score)
        for name, right in score.items():
            if not right:
                detail = "" if name == "text" else f": {found[name]!r}"
                wrong.append(f"wrong {name} in {expected.file}{detail}")
    metrics = {f"html_{name}_accuracy": value for name, value in field_accuracy(scores).items()}
    return {"html_pages": len(scores), **metrics}, wrong


def retrieval_metrics(
    set_dir: Path, make_tools: Callable[[], tuple[IndexDocument, Retrieve]]
) -> tuple[dict, list[str]]:
    data = _load(_Retrieval, set_dir / "retrieval.json")
    index, retrieve = make_tools()
    owners: dict[str, str] = {}
    for document in data.documents:
        owners[document.id] = document.user
        index.execute(document.user, document.id, document.kind, document.text)
    recalls, reciprocal, wrong, leaks = [], [], [], 0
    for item in data.queries:
        if not item.relevant or any(owners.get(doc) != item.user for doc in item.relevant):
            raise EvalSetError(f"retrieval.json: relevant documents of {item.query!r}")
        # Everything, so a leak below the first places is still counted.
        every = retrieve.execute(item.user, item.query, limit=len(data.documents) * 10)
        leaks += sum(owners[hit.chunk.doc_id] != item.user for hit in every)
        ranked = list(dict.fromkeys(hit.chunk.doc_id for hit in every))
        recalls.append(len(set(ranked[:RECALL_AT]) & set(item.relevant)) / len(item.relevant))
        places = [ranked.index(doc) + 1 for doc in item.relevant if doc in ranked]
        reciprocal.append(1 / min(places) if places else 0.0)
        if recalls[-1] < 1:
            wrong.append(f"missed for {item.query!r}: got {ranked[:RECALL_AT]}")
    count = len(recalls)
    return {
        "retrieval_queries": count,
        f"retrieval_recall_at_{RECALL_AT}": sum(recalls) / count if count else None,
        "retrieval_mrr": sum(reciprocal) / count if count else None,
        "retrieval_other_user_hits": leaks,
    }, wrong
