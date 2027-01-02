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
- Only the `mcp_*` adapters import the MCP SDK.
- The chat modules import no use case that reads or writes data: they reach it only by calling tools over MCP.

## Where the language model is

In the pipeline it does two things: summarize a posting and extract its requirements. Both ports (`JobSummarizer`, `JobExtractor`) are implemented in `adapters/outbound`, which holds the prompts and the reply parsing. The pipeline's model never sees the CV, and it writes no sentence about the person in the letter: the letter and the CV suggestions are pure functions in `domain`, and so is the score. The optional API mode (`application/tailor.py`, `adapters/outbound/claude_tailor.py`) is a separate, asked-for step: Claude gets the job description and the CV sections and returns ids and letter paragraphs, `domain/letter_prose.py` checks each sentence against the CV lines it cites, `domain/tailoring.py` builds the letter (falling back to copied CV lines), and `application/api_budget.py` refuses a call that could pass the monthly cap. The suggestions and score reasons do carry skill and city names the model extracted, in quotation marks; `llm_extractor.py` refuses a name that is long or reads like a sentence.

The chat is the second place. There the model chooses tools and words its reply, so it can say anything, and the page says so. An external chat model is not offered `jobwatch_get_profile`, and therefore no CV section, unless the person passes `--share-profile`.

The chat eval (`application/evaluate_trajectory.py`) sends a labelled message through the same `RunChatTurn` and MCP server, over a temporary directory. The fabrication check (`domain/fabrication.py`) compares words of a letter with the profile and calls no model.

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

## MCP tools

`adapters/inbound/mcp_server.py` is a second way in, beside the command line and the review screen. Each of its five tools checks the input, calls one use case, and maps a refusal to a message the caller can act on. `composition.make_web_app` serves `/mcp` and the review screen from one process on `127.0.0.1`.

```mermaid
sequenceDiagram
  participant Client as MCP client
  participant Server as mcp_server
  participant UC as use cases
  participant Store as JSON files

  Client->>Server: POST /mcp tools/call
  Server->>Server: Host, Origin, rate limit, argument schema
  Server->>UC: execute
  alt write tool
    UC->>Store: replay_or_run with key mcp:<idempotency_key>
    UC->>Store: write, then one audit row
  else read tool
    UC->>Store: read only
  end
  Server-->>Client: structured result, or isError with a reason
```

- There is no session: protocol 2026-07-28 has none, and `stateless_http=True` gives older clients none either.
- Every tool is `async`, so tool calls and the review screen touch the files one at a time on the event loop. That holds inside one process only.
- `submitted` is refused by `UpdateApplication`, as before. A tool cannot change the status of a draft application at all.
- Stored keys of tool calls carry the prefix `mcp:`, so a tool call cannot take the key of the submit button.
- `jobwatch_save_draft` stores a `TextDraft` with the id `draft-<hex>-text`. The letter that code assembles keeps its own file, and the submit check still rebuilds that letter.
- The requirements in `jobwatch_get_job` come from the stored review, and only while the posting still matches its fingerprint. Read tools call no model and write nothing.
- There is no login. Any local process can call the tools.

## Chat

What may run without the person, and what else stands between a posting and a write, is in [THREAT_MODEL.md](THREAT_MODEL.md).


`adapters/inbound/chat_web.py` serves `/chat`. `application/chat.py` holds the turn and its limits, and three ports: `ChatModel`, `ToolGateway`, and `ChatLog`. `composition.add_chat` gives it the fake or the OpenAI-style model, an MCP client pointed at this server's own `/mcp`, and the JSON log.

```mermaid
sequenceDiagram
  actor User
  participant Page as chat_web
  participant Chat as application/chat
  participant Model as ChatModel
  participant Gate as mcp_tool_gateway
  participant Server as /mcp

  User->>Page: POST /chat with CSRF token
  Page->>Chat: RunChatTurn
  Chat->>Gate: list_tools
  loop at most 5 model calls and 6 tool calls
    Chat->>Model: messages and tools, without idempotency_key
    Model-->>Chat: reply, maybe tool requests
    alt the tool is read-only
      Chat->>Gate: call
      Gate->>Server: tools/call
    else any other tool
      Chat-->>Page: proposal with a key made by the app, turn ends
    end
  end
  User->>Page: POST /chat/confirm
  Page->>Chat: ConfirmToolCall
  Chat->>Gate: the same name, arguments, and key
  Gate->>Server: tools/call
```

- The chat handlers are plain functions, so a turn runs in a worker thread and its MCP requests are served by the same process.
- A write is fail-closed: anything the server does not mark read-only waits for Confirm. One proposal waits at a time, and a new message is refused until it is confirmed or cancelled.
- The list of called tools on the page is made from `ToolOutcome` objects, not from the model's text.
- The OpenAI-style adapter wraps every tool result in data markers that the result itself cannot spell.
- Every chat page sends `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; form-action 'self'` and escapes all text.

## Eval

`EvaluateExtractor` joins gold labels and predictions by `job_id` and calls `domain.scoring`. A `PredictionSource` is given job ids only, never a label. The three sources are the fake extractors, a directory of prediction files, and `ExtractorPredictions`, which runs the `JobExtractor` port over saved postings. The rules are in [EVAL_RULES.md](EVAL_RULES.md).

A run is turned into an `EvalRun` (`application/eval_runs.py`: counts, wrong cells with a kind of error, label hashes) and kept through the `RunStore` port. `MeasureMatching` scores each posting with `domain.fit.score_fit`, ranks the ones the person answered, and `domain/ranking.py` takes precision@k with ties averaged. The tables and the error view are text made from stored runs, so they call no model.

## Documents, job pages, and retrieval

- `import-cv`: the `DocumentReader` port gives plain text, `domain/cv_text.py` reads it, and the `Profile` rules decide. Nothing is filled in by guessing.
- `import-html`: the `JobPageParser` port gives what a saved page states, and the posting goes through `SaveJob`, so it has the same schema and rules as any other. The page is untrusted text; no link is opened.
- Retrieval: `domain/chunking.py` splits a document; `application/retrieval.py` holds the `Embedder` and `ChunkStore` ports and `IndexDocument` and `Retrieve`. Every store call names one user.

There are two stores: in memory (used by `retrieve` and the eval) and PostgreSQL (`pg_chunk_store.py`, used only by tests so far). In PostgreSQL the policy `own_rows` compares `user_id` with the setting `app.user_id`, which the store sets for one transaction; the table forces row level security and the store refuses a role that is superuser or has `BYPASSRLS`. The search query has no user filter, so the isolation tests test the database. It guards against an application that forgets a filter, not against someone who can run SQL as the application role. Vectors are `double precision[]`, ranked in Python; pgvector and a real embedding model are not used yet.

## Job alerts by email

`fetch-mail` runs `application/ingest_alerts.py` through three ports: `MailSource` (an IMAP folder opened read-only, or a directory of `.eml` files), `AlertParser`, and `IncompleteStore`. A complete posting goes through `SaveJob`, the same use case as a draft file; anything else becomes a draft file that says what is missing. Email content is untrusted: it is parsed as text, no link is opened, and header values written to a draft are kept on one line.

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
| `application/ingest_alerts.py` | Alert emails to saved postings or drafts, and the mail ports |
| `domain/language_guess.py` | Finnish, Swedish, or English, or no answer |
| `adapters/inbound/mail_cli.py` | `fetch-mail`: arguments and report |
| `adapters/outbound/mail_sources.py` | Read-only IMAP and `.eml` directory sources, IMAP settings |
| `adapters/outbound/alert_email.py` | Split one alert email into postings |
| `adapters/outbound/incomplete_drafts.py` | Draft files for postings that lack something |
| `domain/cv_text.py`, `application/import_cv.py` | CV text to a validated profile, and the document port |
| `application/import_job_page.py` | One HTML page to a saved posting, and the parser port |
| `adapters/outbound/document_readers.py`, `html_job_page.py` | PDF and DOCX text; job page fields |
| `domain/chunking.py`, `application/retrieval.py` | Pieces of documents; index and retrieve through ports |
| `adapters/outbound/hash_embedder.py`, `memory_chunk_store.py`, `pg_chunk_store.py` | Stand-in embedding; the two stores |
| `domain/field_accuracy.py`, `adapters/inbound/intake_eval.py` | Per-field HTML score; HTML and retrieval eval |
| `adapters/inbound/documents_cli.py` | `import-cv`, `import-html`, `retrieve` |
| `application/load_profile.py` | Load the profile through its port |
| `application/search_jobs.py`, `get_job.py` | Find postings; one posting with its current requirements |
| `application/prepare_review.py` | The pipeline above |
| `application/draft_letter.py`, `suggest_cv.py`, `save_letter.py` | The letter, suggestion, and draft-storing steps, including a caller's text draft |
| `application/review_packet.py` | What a review holds, including what is missing |
| `application/review.py` | Load, mark shown, disregard, submit |
| `application/tracker.py` | Open an application, change status, approve submit |
| `application/idempotency.py`, `audit.py` | Replay a repeated write; one row per tracker write |
| `application/evaluate_extractor.py` | Eval, and running an extractor over saved postings |
| `application/eval_runs.py` | The record of one eval or matching run, and its store port |
| `application/measure_matching.py` | Rank answered postings by fit score |
| `domain/error_analysis.py`, `ranking.py` | Kinds of error; precision@k |
| `adapters/inbound/eval_cli.py`, `eval_text.py`, `fit_labels.py` | The commands around eval, their tables, and the fit sheet |
| `adapters/outbound/json_eval_runs.py` | Saved runs and their predictions |
| `application/chat.py` | The chat turn, Confirm and Cancel, their limits and ports |
| `adapters/inbound/cli.py` | Save, `eval`, `labels check`, `prepare`: arguments, messages, exit codes |
| `adapters/inbound/demo.py` | The one-command demo and the local server |
| `adapters/inbound/review_app.py` | The review screen (127.0.0.1, CSRF, Host check, no framing) |
| `adapters/inbound/chat_web.py` | The chat screen |
| `adapters/inbound/frameworks_eval.py` | `eval frameworks`: hand-written code against the framework ports |
| `adapters/outbound/langgraph_chat.py`, `pydantic_ai_extractor.py` | The LangGraph chat agent; the Pydantic AI extraction port |
| `adapters/inbound/web_common.py` | Page frame, escaping, session cookie and CSRF token of both screens |
| `adapters/inbound/mcp_server.py` | The five MCP tools, their limits, and `/mcp` |
| `adapters/inbound/draft_reader.py`, `dto.py`, `gold_reader.py` | Read drafts and label files |
| `adapters/outbound/openai_llm.py` | OpenAI-style chat completions over `urllib` |
| `adapters/outbound/llm_prompt.py`, `llm_json.py` | Data markers, one retry, JSON parsing |
| `adapters/outbound/llm_summarizer.py`, `llm_extractor.py` | The two model steps |
| `adapters/outbound/demo_fake_llm.py`, `fake_llm.py` | Fake models for the demo and tests |
| `adapters/outbound/mcp_tool_gateway.py` | The chat's MCP client, with a timeout |
| `adapters/outbound/demo_chat_model.py`, `openai_chat_model.py` | The fake chat model; the OpenAI-style one and its prompt |
| `adapters/outbound/json_chat_log.py` | Latency, token, and cost lines |
| `adapters/outbound/fake_extractors.py`, `json_predictions.py` | Eval prediction sources |
| `adapters/outbound/json_*_repository.py`, `json_idempotency_store.py`, `json_audit_log.py` | JSON files |
| `adapters/outbound/stored_*_dto.py` | The stored JSON shapes |
| `adapters/outbound/atomic_json.py`, `system_clock.py` | Atomic write; UTC clock |

Tests are in `tests/domain/`, `tests/application/`, and `tests/adapters/`; `tools/make_schemas.py` writes two of the files in `schemas/`, and `tools/measure_demo.py` measures the demo.

## Data directory

```
<data>/
  profile.json        your CV and skill list
  jobs/               one saved posting per file
  applications/       status of each application
  drafts/             letter drafts and text drafts
  reviews/            review packets (format 5)
  mail_incomplete/    drafts from alert emails that lack something
  labels/             your gold labels
  fit_labels.csv      your fit / not fit answers
  eval_runs/          saved eval and matching runs
  idempotency.json    repeated-write records
  audit.jsonl         tracker writes (actor, action, statuses), without CV, letter, or draft text
  chat_log.jsonl      seconds, counts, tokens, and cost of chat steps, without any chat text
```

A review packet written in an older format is listed as one that cannot be shown; prepare it again.

## Decisions

Domain does not use Pydantic. Pydantic checks shape: a field is present, its type, an ISO date, an unknown field. Business rules stay in the domain and raise their own errors.

Ports are `typing.Protocol`. Tests pass in-memory or scripted versions, and no dependency-injection framework is needed.

Files are written atomically: a temporary file in the same directory, then `os.replace`. The audit log is the exception; it is only appended to.

The `job_id` comes from the normalized URL (strip, drop the `#` fragment and a trailing `/`, lowercase), as the first 12 hex characters of SHA-256 with the prefix `job-`. With no URL the key is `company|title|first 500 characters of text`, lowercased. Gold labels are joined on this id, so it must not change.

## Adding another store

Postgres, for example, without editing the domain:

1. Write `PostgresJobRepository` in `adapters/outbound` with the `JobRepository` operations `exists`, `locate`, `save`, `get`, and `list_all`. `get` raises `UnreadableJob` when a stored row cannot be read.
2. Leave the use cases, `ports.py`, and the command line as they are.
3. Change `composition.py` to build the new repository.
4. Run `python -m pytest -q`.

## Week 7: search and text-to-SQL

- `domain/job_search.py` (BM25, reciprocal rank fusion) and `application/job_search.py` (three methods and their comparison) use the `Embedder` port from retrieval. Full text is computed in memory, not in PostgreSQL.
- `domain/sql_guard.py` holds the whitelist of views, columns, and functions. `application/text_to_sql.py` has two ports, `SqlWriter` and `ReadOnlyDatabase`; the model prompt lives in `adapters/outbound/llm_sql_writer.py`.
- `adapters/outbound/pg_job_database.py` owns the schema, the grants, and the read-only executor. The JSON files stay the source; PostgreSQL holds a copy made by `sql-load`.

## v0.5: cache, routing, cost, queue, checkpoint

- `application/reply_cache.py` keys an accepted reply by the step, the model, and the whole request. `llm_prompt.ask` is the only place that reads or writes it, so only the summary and extraction steps use it.
- `domain/routing.py` holds the rule; `application/routing.py` wraps two summarizers or extractors behind the same ports.
- `application/usage.py` holds the budget and the ledger port. `MeteredLlm` wraps the pipeline model and `adapters/outbound/metered_chat_model.py` the chat model.
- `adapters/inbound/task_queue.py` is the only module that imports Celery, and only when a queue command runs.
- `application/chat_checkpoint.py` turns a conversation into plain data. `adapters/inbound/chat_web.py` stores it around each step; the turn logic lives in `application/chat.py`. `adapters/outbound/pg_checkpoint_store.py` opens one connection per call.

## Agent frameworks (v0.7)

- `RunChatTurn` is four steps: `start`, `ask_model`, `run_requests`, `finish`. Its `execute` runs them in a loop. `adapters/outbound/langgraph_chat.py` runs the same steps as graph nodes and adds one `pause` node with `interrupt()`, which calls `ConfirmToolCall` or `CancelToolCall`.
- The graph state is plain data. One paused turn is one thread; a thread is deleted when it ends, and on reset and data deletion.
- `interrupt()` is the first statement of `pause`, because LangGraph runs the node again on resume. A confirmed write repeated after a crash carries the same idempotency key.
- `adapters/outbound/pydantic_ai_extractor.py` is a second `JobExtractor`, used only by `eval frameworks`.
- `tests/test_architecture.py` lets only these two modules import LangGraph, Pydantic AI, or the `openai` client.

## Your data and value (v0.6)

- `application/user_data.py` has one port, `UserDataSource`: describe, export, delete, and what is left. Its sources are the known files of the data directory (`adapters/outbound/local_user_data.py`), the own lines of the usage ledger, and the stored chat threads. Deleting needs the typed word, checked in the use case.
- `adapters/inbound/user_data_screen.py` serves `/data` and the two commands. While it deletes, the chat holds its conversations still and then forgets them.
- `application/measure_value.py` reads applications, reviews, and the audit log; `adapters/inbound/value_cli.py` prints it.
- `application/tool_arguments.py` checks a write's arguments against the tool's schema before `ConfirmToolCall` sends it.
