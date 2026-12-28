# Architecture

Dependencies point inward: an outer layer knows an inner layer, and an inner layer does not know an outer one. `composition.py` is the only place that knows both the use cases and the concrete adapters. `__main__.py` is the only module allowed to import it.

## Layers

```mermaid
flowchart TB
  mainNode["__main__.py"] --> composition["composition.py"]
  mainNode --> inbound["adapters inbound"]
  composition --> inbound
  composition --> outbound["adapters outbound"]
  composition --> application["application"]
  inbound --> application
  inbound --> domain["domain"]
  outbound --> application
  outbound --> domain
  application --> domain
```

`tests/test_architecture.py` reads every import with `ast` and holds these rules:

- `domain` imports the standard library and `domain`. `application` imports those and `application`. Both are allow lists, so a new third-party package fails without anyone naming it.
- Neither inner layer imports a module that reaches the network, a database, or another process.
- Inbound and outbound adapters do not import each other.
- Only `__main__.py` imports `composition`.
- Only `application/tracker.py` builds a `UserApproval`, the proof needed to set `submitted`.
- `application` holds no prompt text.

## Where the language model is

It does two things: summarize a posting and extract its requirements. Both ports (`JobSummarizer`, `JobExtractor`) are implemented in `adapters/outbound`, which holds the prompts and the reply parsing. The model never sees the CV, and it writes no sentence about the person: the letter and the CV suggestions are pure functions in `domain`, and so is the score. The suggestions and score reasons do carry skill and city names the model extracted, in quotation marks; `llm_extractor.py` refuses a name that is long or reads like a sentence.

## Preparing a review

`demo` and `prepare` run the same use case. `demo` uses a scripted fake model and the fictional example files; `prepare` uses the configured model and your own files.

```mermaid
sequenceDiagram
  participant CLI as cli or demo
  participant UC as PrepareReview
  participant Repo as job and profile repositories
  participant LLM as summarizer and extractor ports
  participant Domain as domain
  participant Store as applications, drafts, reviews

  CLI->>UC: execute(job_id)
  UC->>Repo: get posting, load profile
  UC->>LLM: summarize
  alt summary fails
    LLM-->>UC: LlmError, kept as summary_error
  end
  UC->>LLM: extract
  alt extraction fails
    LLM-->>UC: LlmError
    UC-->>CLI: stop, nothing stored
  end
  UC->>Domain: verified_evidence, score_fit, compose_letter, suggest_cv_changes
  Note over UC,Domain: a failed suggestion step is kept as suggestions_error
  UC->>Store: open draft application, save letter, save review packet
```

An application that is no longer a draft is left as it is, with its stored review.

## Review and submit

```mermaid
sequenceDiagram
  actor User
  participant Screen as review_app
  participant UC as review use cases
  participant Domain as domain

  User->>Screen: GET /applications/id
  Screen->>UC: MarkReviewShown, LoadReview
  User->>Screen: POST submit with CSRF token
  Screen->>UC: ApproveFromReview
  UC->>Domain: compose_letter again, and fingerprint the current posting and profile
  alt the letter or a fingerprint differs, or the draft was disregarded
    UC-->>Screen: refused, status stays draft
  else
    UC->>Domain: approve_submit with UserApproval
    UC-->>Screen: submitted, one audit row
  end
```

The button records a status. No code sends a letter or opens an employer page.

A review packet stores a fingerprint of the posting (title, company, location, URL, language, deadline, publication date, text; not `captured_at`) and of the profile (skills, languages, years, location, sections, CV text). When either differs, the screen says the review is out of date and hides the submit button, and a submit request gets 409.

## Eval

`EvaluateExtractor` joins gold labels and predictions by `job_id` and calls `domain.scoring`. A `PredictionSource` is given job ids only, never a label. The three sources are the fake extractors, a directory of prediction files, and `ExtractorPredictions`, which runs the `JobExtractor` port over saved postings. The rules are in [EVAL_RULES.md](EVAL_RULES.md).

## Saving one posting

```mermaid
sequenceDiagram
  actor User
  participant CLI as cli.run
  participant Reader as draft_reader
  participant DTO as JobDraftDTO
  participant UC as SaveJob
  participant Repo as JobRepository

  User->>CLI: python -m jobwatch_intake file --out directory
  CLI->>Reader: read_draft
  alt unreadable draft
    Reader-->>CLI: DraftError, OSError, or UnicodeDecodeError
    CLI-->>User: stderr, exit 2
  else draft read
    CLI->>DTO: model_validate
    alt shape error
      CLI-->>User: every shape error, exit 1
    else shape ok
      CLI->>UC: execute(SaveJobCommand)
      alt business rule fails
        UC-->>CLI: InvalidJobPosting
        CLI-->>User: every business error, exit 1
      else already saved and no --force
        CLI-->>User: Already saved, exit 0
      else
        UC->>Repo: save
        CLI-->>User: Saved, exit 0
      end
    end
  end
```

## Each file

Paths start at `src/jobwatch_intake/`. Package `__init__.py` files are left out.

| Path | One-line job |
|---|---|
| `__main__.py` | Picks the command and hands it the wired parts |
| `composition.py` | Builds the adapters and use cases |
| `domain/job_posting.py` | `JobPosting`, its rules, and `make_job_id` |
| `domain/gold_label.py` | `GoldLabel`, the language and work-mode enums, label rules |
| `domain/scoring.py` | `Extraction` and the eval comparison |
| `domain/profile.py` | `Profile` and CV sections; each section is a verbatim part of the CV |
| `domain/evidence.py` | Keeps a quote only when the posting says it |
| `domain/fit.py` | The 50/25/15/10 score, its parts, reasons, warnings, `SCORING_VERSION` |
| `domain/letter.py` | Selects CV sections and assembles the letter |
| `domain/cv_advice.py` | Three kinds of fixed CV advice |
| `domain/summary.py` | `JobSummary` |
| `domain/fingerprint.py` | Fingerprints of the posting and the profile a review was made from |
| `domain/application.py` | Application status and the only path to `submitted` |
| `application/ports.py` | The Protocols for stores, clock, model steps, and prediction sources |
| `application/llm.py` | LLM message types, the client Protocol, `LlmError` |
| `application/save_job.py` | Save one posting once |
| `application/load_profile.py` | Load the profile through its port |
| `application/prepare_review.py` | The pipeline above |
| `application/draft_letter.py`, `suggest_cv.py`, `save_letter.py` | The letter, suggestion, and draft-storing steps |
| `application/review_packet.py` | What a review holds, including what is missing |
| `application/review.py` | Load, mark shown, disregard, submit |
| `application/tracker.py` | Open an application, change status, approve submit |
| `application/idempotency.py`, `audit.py` | Replay a repeated write; status-change rows |
| `application/evaluate_extractor.py` | Eval, and running an extractor over saved postings |
| `adapters/inbound/cli.py` | Save, `eval`, `labels check`, `prepare`: arguments, messages, exit codes |
| `adapters/inbound/demo.py` | The one-command demo and the local server |
| `adapters/inbound/review_app.py` | The review screen (127.0.0.1, CSRF, Host check, no framing) |
| `adapters/inbound/draft_reader.py`, `dto.py`, `gold_reader.py` | Read drafts and label files |
| `adapters/outbound/openai_llm.py` | OpenAI-style chat completions over `urllib` |
| `adapters/outbound/llm_prompt.py`, `llm_json.py` | Data markers, one retry, JSON parsing |
| `adapters/outbound/llm_summarizer.py`, `llm_extractor.py` | The two model steps |
| `adapters/outbound/demo_fake_llm.py`, `fake_llm.py` | Fake models for the demo and tests |
| `adapters/outbound/fake_extractors.py`, `json_predictions.py` | Eval prediction sources |
| `adapters/outbound/json_*_repository.py`, `json_idempotency_store.py`, `json_audit_log.py` | JSON files |
| `adapters/outbound/stored_*_dto.py` | The stored JSON shapes |
| `adapters/outbound/atomic_json.py`, `system_clock.py` | Atomic write; UTC clock |

Tests are in `tests/domain/`, `tests/application/`, and `tests/adapters/`; `tools/make_schemas.py` writes two of the files in `schemas/`.

## Data directory

```
<data>/
  profile.json        your CV and skill list
  jobs/               one saved posting per file
  applications/       status of each application
  drafts/             letter drafts
  reviews/            review packets (format 5)
  idempotency.json    repeated-submit records
  audit.jsonl         status changes, without CV or letter text
```

A review packet written in an older format is listed as one that cannot be shown; prepare it again.

## Decisions

Domain does not use Pydantic. Pydantic checks shape: a field is present, its type, an ISO date, an unknown field. Business rules stay in the domain and raise their own errors.

Ports are `typing.Protocol`. Tests pass in-memory or scripted versions, and no dependency-injection framework is needed.

Files are written atomically: a temporary file in the same directory, then `os.replace`. The audit log is the exception; it is only appended to.

The `job_id` comes from the normalized URL (strip, drop the `#` fragment and a trailing `/`, lowercase), as the first 12 hex characters of SHA-256 with the prefix `job-`. With no URL the key is `company|title|first 500 characters of text`, lowercased. Gold labels are joined on this id, so it must not change.

## Adding another store

Postgres, for example, without editing the domain:

1. Write `PostgresJobRepository` in `adapters/outbound` with the `JobRepository` operations `exists`, `locate`, `save`, and `get`. `get` raises `UnreadableJob` when a stored row cannot be read.
2. Leave the use cases, `ports.py`, and the command line as they are.
3. Change `composition.py` to build the new repository.
4. Run `python -m pytest -q`.
