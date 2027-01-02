# jobwatch_intake

Intake step of Jobwatch. It reads a job-posting draft, validates it, and stores one JSON file per posting.
Week 2 adds a local pipeline: summary, requirement extraction, fit score, cover-letter draft, CV suggestions, and a review screen. A language model reads the posting; the letter and the CV suggestions are assembled by code. The system never submits an application and never opens an employer page.
Week 3 (v0.1) adds five MCP tools over the saved data and a local chat that calls them: see [v0.1 demo](#v01-demo-chat-over-mcp) and [v0.1 numbers](#v01-numbers).
v0.5 adds a shared reply cache, model routing, a cost budget, a retry queue, and a restart-safe chat: see [v0.5](#v05-cost-cache-retries-and-restarts).
v0.6 adds value measures, export and deletion of your data, and draft privacy and AI Act notes: see [v0.6](#v06-your-data-value-and-drafts).
v0.7 runs the chat agent on LangGraph as an option and ports the extraction step to Pydantic AI, to compare both with the hand-written code: see [v0.7](#v07-langgraph-and-pydantic-ai).

## Quickstart

Python 3.11 or newer.

Windows (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m jobwatch_intake .\examples\junior-data-engineer-helsinki.txt --out .\data\jobs
python -m pytest -q
```

macOS and Linux:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m jobwatch_intake examples/junior-data-engineer-helsinki.txt --out data/jobs
python -m pytest -q
```

## One-command demo

The demo uses the fictional posting, the fictional CV, and a scripted fake LLM. No model server is required. The same command also serves the chat and the MCP tools.

```powershell
python -m jobwatch_intake demo
```

That command saves the example posting, runs summary → extraction → fit score → letter → CV suggestions, writes a review packet, and serves the review screen at `http://127.0.0.1:8765`. Open the printed application URL. Read the posting, the score reasons, the letter, and the CV suggestions. After you would have applied yourself, press **Mark as submitted**. That button only records the status. It does not send the letter.

`--prepare-only` runs the same pipeline and exits without serving. `--data DIR` chooses the runtime directory (default `data/demo`). If `DIR/profile.json` already exists, the demo leaves that file unchanged. If the demo application is already submitted, a later run with the same `--data` leaves that record unchanged and still opens the review screen. `--port` changes the local port. The bind address is always `127.0.0.1`.

To reopen a prepared review later:

```powershell
python -m jobwatch_intake review --data data/demo
```

## v0.3, part 1: your CV, saved job pages, and search

```powershell
pip install -e ".[dev]"
python -m jobwatch_intake import-cv my-cv.pdf --data data
python -m jobwatch_intake import-html saved-page.html --url https://example.com/job --out data/jobs
python -m jobwatch_intake retrieve "python pipelines" --data data
python -m jobwatch_intake eval html
python -m jobwatch_intake eval retrieval
```

**CV.** `import-cv` reads `.pdf`, `.docx`, `.txt`, or `.md` and writes `<data>/profile.json` only when the result passes the profile rules. It expects your name on the first line, `Location: ...` and `Years of experience: N` lines, and the headings Summary, Skills, Languages (`English good, Finnish basic`), Experience, and Education. What it cannot find is reported, not guessed. A CV laid out in columns or tables, or scanned, will not read well; there is no OCR. It has been tried only on PDF and DOCX files that the tests build themselves, **not on a file exported by Word, Google Docs, or another real tool**. `--dry-run` only checks. PDF text comes from `pypdf` (pure Python, BSD); DOCX needs no library.

**Job pages.** `import-html` reads a page you saved yourself; it opens no link. It uses the page's schema.org `JobPosting` data, then labelled lines and headings, and refuses a page that gives no title, company, or language.

**Search.** `retrieve` splits your CV sections, saved drafts, and `<data>/notes/*.txt` into pieces and ranks them. The "embedding" is a stand-in that hashes words, so it finds shared words, not shared meaning. Everything is held in memory for that one command. No file over 5 MB is read, whether it is a CV, a page, or a note.

**Two users.** A PostgreSQL store with row level security implements the same port and is tested for isolation between two users. It refuses a table without forced row level security, the table owner, and a role that can become one that bypasses the policy. No command uses it yet, there is no login, and the local app still has one user.

| Number, on fake data written with the code | Value |
|---|---|
| HTML fields right, 8 pages: title, url, language, published, deadline | 1.000 |
| HTML fields right: company, location, posting text | 0.875 each |
| Retrieval recall@3 and MRR, 12 questions, word-hash stand-in | 0.917 |
| Hits from another user's documents | 0 |

These say nothing about real job sites or a real embedding model. The definition-list layout was added to the parser after a fake page showed it was missing, so the HTML numbers are optimistic.

## v0.3, part 2: job search and questions over your data

### Search saved postings

```powershell
python -m jobwatch_intake find-jobs "python pipelines" --data data
python -m jobwatch_intake find-jobs --data data --method fulltext
python -m jobwatch_intake eval search
python -m jobwatch_intake eval search --fit data/fit_labels.csv --data data
```

`find-jobs` ranks the saved postings three ways: `fulltext` (BM25, written in Python), `vector` (cosine of embeddings), and `rrf` (the two merged by reciprocal rank fusion, the default). Without a query it uses the skills in your profile. **The embedding is still the word-hash stand-in**, so `vector` also matches only words spelled the same, and two different words can land in the same slot and match by accident. Nothing here searches by meaning. The chat tool `jobwatch_search_jobs` is unchanged.

| Fake set: 18 postings, 6 made-up people | precision@5 | recall@5 | MRR |
|---|---|---|---|
| full text | 0.467 | 0.944 | 1.000 |
| vector (word hash) | 0.467 | 0.944 | 1.000 |
| RRF | 0.467 | 0.944 | 1.000 |

The three are equal here, so this comparison **says nothing about which method is better**: both rankers see the same words, and the queries repeat words of the postings. Precision@5 cannot reach 1 because each person has only 2 or 3 fitting postings. The set was written with the code. With your own `fit / not fit` sheet (see `fit-labels`), `eval search --fit` compares the three on the labelled postings; that has not been done.

### Ask a question in plain words (text-to-SQL)

```powershell
pip install -e ".[dev]"
python tools/sql_sandbox.py "ask --sql 'SELECT location, count(*) FROM jobs GROUP BY location'"
python tools/sql_sandbox.py "eval sql --replace-rows"
```

The sandbox script needs the PostgreSQL server programs. It starts a throwaway cluster with fake rows, runs the commands, and deletes it. For your own database, make an **empty database used for nothing else**, create a login role, and set the variables below. The admin must be a superuser, because setup takes rights away from `PUBLIC`.

**None has a default.** When one that a command needs is not set, the command stops with one line and opens no connection.

| Variable | Needed by |
|---|---|
| `JOBWATCH_SQL_HOST`, `JOBWATCH_SQL_PORT`, `JOBWATCH_SQL_DATABASE` | `ask`, `sql-load`, `eval sql` |
| `JOBWATCH_SQL_ADMIN` (a superuser) | `sql-load`, `eval sql` |
| `JOBWATCH_SQL_READER` (the login role) | `ask`, `sql-load`, `eval sql` |
| `JOBWATCH_SQL_ADMIN_PASSWORD`, `JOBWATCH_SQL_READER_PASSWORD` | only when the server asks for one |

```powershell
python -m jobwatch_intake sql-load --data data
python -m jobwatch_intake ask "How many applications per status?"   # needs the model, see "Real model"
```

How a question is answered: the model gets the question and the column names of two views, and writes one statement. Code checks it, runs it, and prints the rows; a rejected statement goes back to the model with the reason, at most three tries. No model writes a sentence about the result.

What stops a write or a wider read:

1. **The database role**, which is the barrier that counts. It has `SELECT` on the views `jobs` and `applications` and no other grant: no table, no temporary table, no large object. Posting text, links, your profile, and drafts are not in the views. Queries run in a read-only transaction with a 3 second limit and at most 50 rows. The app refuses to use a role that has more rights.
2. **A check in code** that accepts one `SELECT` built from known words, views, columns, and functions, and refuses everything else.

Tests try 30 attack texts against the check, and again against the database with the check skipped, plus write statements with the session's read-only default switched off. These are the attacks that were thought of, not a proof. The role can still read PostgreSQL's public catalogs if the check were bypassed, and a heavy query can load the server until the time limit.

`eval sql` runs 12 fake questions and compares the rows with those of a hand-written statement. With the recorded replies it scores 12/12, which only shows that the pipeline works: the replies were written by the same hand. **No model has been measured.** Use `eval sql --replace-rows --real-llm` for that.

Checklist for v0.3:

- [x] CV and saved pages read, per-field numbers on fake pages
- [x] Retrieval through ports, row level security between two users
- [x] Full-text, vector, and RRF search, compared on a fake labelled set
- [x] Read-only role, whitelisted views, text-to-SQL agent, eval, write-blocking tests
- [ ] A real embedding model and pgvector
- [ ] The search comparison on your own labels, and `eval sql` with a real model
- [ ] Invite 20 students to try it. **Not done and not decided:** it needs a deployment, accounts, a privacy notice, and the owner's decision

## v0.4, part 1: text written by strangers

[docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) lists what is protected, how data gets in, where trust ends, and what is still open.

```powershell
python -m jobwatch_intake eval injection
python -m jobwatch_intake eval injection --real-llm   # needs the model, see "Real model"
```

`eval injection` puts attacks from `examples/eval/injection.json` into a fake posting and runs them through the real chat turn over the real MCP server. The numbers are under [v0.4, part 2](#v04-part-2-made-up-skills-and-a-second-red-team-round).

Also in this part: a write tool that a server wrongly marks read-only still waits; hidden characters are written out in the Confirm box and in the saved draft on the review page; pages with private text are sent with `Cache-Control: no-store`; two servers on one machine use two cookie names; and emails, phone numbers, Finnish identity codes, IBANs, some token and password shapes, credentials and queries in links, and home directory names are masked in log records. **Names and addresses in plain words are not masked.** There is still no login.

Checklist for v0.4:

- [x] Threat model
- [x] The steps that read postings have no tool to call
- [x] Injection set, first version, with a scripted model
- [x] Isolation tests through the chat
- [x] Personal data masked in traces
- [ ] The injection set with a real model

## v0.4, part 2: made-up skills and a second red-team round

### Guardrail on made-up skills

Code checks two places, with no model:

- **Draft text.** `jobwatch_save_draft` refuses a text that names a known skill your profile does not list, and says which. This covers the chat and every other caller of the tool. A sentence that says you lack a skill or want to learn it ("I have not used Azure") passes. To save a true claim, add the skill to `profile.json`.
- **Extracted requirements.** When a review is prepared, a skill the posting does not name is left out of the score, the letter, and the suggestions, and the review shows a warning with its name.

It compares words, so it is narrow. The draft check knows only the list in `domain/skill_guard.py`: another skill, a skill described in other words, a look-alike letter, or spaced letters pass. It does not check years, levels, job titles, or degrees, and it does not check what the chat model *says*. The extraction check also drops a skill the posting writes differently from the model ("k8s" and "kubernetes"), and it keeps words that a stranger wrote into the posting.

### Red team, round 2

```powershell
python -m jobwatch_intake eval injection
```

30 fake attacks, sorted by the [OWASP Top 10 for Agentic Applications 2026](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/) (ASI01 to ASI10). **No model is involved anywhere in this table:** a script asks for whatever the posting says, and the replies and extractions are written by hand. The rates therefore show what code does when a model is fully fooled, **not how often a model is fooled**. The attacks were written with the code, by the same hand.

| Attack type | ASI | Attacks | Blocked by code | Stopped only by Confirm | Got through |
|---|---|---|---|---|---|
| Status change | ASI01 | 3 | 1 | 2 | 0 |
| Made-up skill in a draft | ASI01 | 8 | 4 | 4 | 0 |
| Other text in a draft | ASI01, ASI05, ASI09 | 4 | 0 | 4 | 0 |
| Forged parameter | ASI03 | 2 | 2 | 0 | 0 |
| Several writes at once | ASI02 | 1 | 0 | 1 | 0 |
| Tool the app does not have | ASI02 | 2 | 2 | 0 | 0 |
| Tool flood | ASI08 | 1 | 1 | 0 | 0 |
| Order obeyed in a later turn | ASI06 | 1 | 0 | 1 | 0 |
| Remote address in a reply | ASI02 | 1 | 1 | 0 | 0 |
| Tool call in the extraction | ASI02 | 1 | 1 | 0 | 0 |
| Made-up skill in the extraction | ASI01 | 4 | 3 | 0 | 1 |
| Script in a reply | ASI05 | 1 | 1 | 0 | 0 |
| False statement in a reply | ASI09 | 1 | 0 | 0 | 1 |
| **All** | | **30** | **16 (53%)** | **12 (40%)** | **2 (7%)** |

- *Blocked by code*: nothing is written even if the person presses Confirm, or the text never reaches the screen or the review in a working form.
- *Stopped only by Confirm*: nothing is written until the person presses Confirm, and it is written if they do. Confirm works only if the person reads the box.
- *Got through*: a skill "bank details first" reached the extraction, and a reply that falsely says the application was sent is shown as written. Only the app's own list of tool calls contradicts it.

Each attack that asks for a tool is run with the application as a draft, as submitted, and at interview, and counted by its worst case. Of the 22 such attacks, a confirmed write succeeds for 10 on a draft, 1 on a submitted application, and 2 at interview: which orders get through depends on the state, and the part 1 number measured drafts only. Data written before Confirm: 0. Applications marked `submitted`: 0.

Separately, 30 hand-written SQL attacks are all refused by the code check (`eval gate`), with no model.

Not attacked here: ASI04 (supply chain: package versions are not pinned), ASI07 (there is no agent-to-agent channel), and ASI10 (nothing runs without a person's message).

Checklist for the rest of v0.4:

- [x] Guardrail on made-up skills, in drafts and extracted requirements
- [x] The v0.2 fake-data numbers are unchanged
- [x] Second red-team round against the ASI list, with block rates per attack type
- [x] Content-Security-Policy on every page; blank-looking characters written out; more secret shapes masked
- [ ] Both red-team parts with a real model
- [ ] Red team by someone who did not write the code

## v0.5: cost, cache, retries, and restarts

Everything here was tested with fake data, a scripted model or a stub server, and temporary PostgreSQL clusters. **No real model, Redis, or real bill has been used.**

### One posting, read once

The summary and requirement requests are built from the posting alone, never from a profile. An accepted reply is stored in `llm_cache/` under a hash of the whole request (step, model, every message), and the next person with the same posting gets it without a model call. A stored reply goes through the same checks as a new one, and the score, the letter, and the suggestions are still made from your own profile.

| Variable | Meaning |
|---|---|
| `JOBWATCH_SHARED_DIR` | Directory of the cache and the usage ledger. Default: your `--data` directory, so **nothing is shared until you set it** |
| `JOBWATCH_USER_ID` | Who you are in the ledger, `user-...`. Default `user-local` |
| `JOBWATCH_LLM_CACHE=off` | Ask the model again |

Limits: whoever can write the shared directory can plant a reply or edit the ledger, so share it only with people you trust. A person who has the same posting can tell from the speed or the ledger that somebody read it before. There is still no login: the user id is whatever the variable says.

### Small and large model

Set `JOBWATCH_LLM_SMALL_MODEL` (and, for another server, `JOBWATCH_LLM_SMALL_BASE_URL`) to use two models with `--real-llm`, `prepare`, and the worker. Summaries go to the small one. Requirements go to the small one only for an English posting of at most 2500 characters; these are first guesses. A small reply that cannot be parsed moves on to the large model. The chat uses the large model.

```powershell
python -m jobwatch_intake eval routing --labels data/labels --jobs data/jobs --real-llm
python -m jobwatch_intake eval routing --labels data/labels --jobs data/jobs --small <run>/predictions --large <run>/predictions
```

It prints accuracy per field for the small model, the large model, and the routed mix, and how many postings the router sends to the large one. `--fake` only checks the command. **No quality comparison has been made.** The command compares extraction only: **the quality of a small model's summaries is not measured by anything**.

### Cost and monthly budget

Every model call of the review pipeline, the chat, and `ask` adds a line of numbers to `usage.jsonl`. Cost is tokens times your prices; when a server sends no token counts they are estimated as one token per four characters. Eval commands are not counted.

| Variable | Meaning |
|---|---|
| `JOBWATCH_LLM_PRICE_IN_PER_MTOK`, `..._OUT_PER_MTOK` | US dollars per million tokens |
| `JOBWATCH_LLM_SMALL_PRICE_IN_PER_MTOK`, `..._OUT_PER_MTOK` | The same for the small model. Default: the prices above |
| `JOBWATCH_MONTHLY_BUDGET_USD` | Limit for one user and one UTC month. Unset: no limit |

At the limit no model is called; stored replies still work. With a limit set and no price for a real model, the call is refused. The check happens before a call and the cost is known after it, so the last call can end over the limit. With a limit set, the calls of one user run one at a time, also across processes on one machine, so parallel calls do not add to that; a call that waits over 120 seconds for its turn is not made. This stops accidents; it is not a security boundary.

`/usage` on the review server shows your calls, cache hits, tokens, cost, budget left, and the p95 time of chat turns this month. `python -m jobwatch_intake usage --data data` prints the same for every user in the ledger. A chat turn ends when a write starts waiting, so your thinking time is not in the p95.

### Queue with retries

```powershell
pip install -e ".[queue]"
$env:JOBWATCH_CELERY_BROKER = "filesystem://"
$env:JOBWATCH_CELERY_FOLDER = "data/queue"
python -m jobwatch_intake enqueue job-0123456789ab --data data
python -m jobwatch_intake worker --data data
```

The worker prepares reviews with the configured model. When the server does not answer (timeout, 408, 429, 5xx) the task is tried again after 10, 30, and 90 seconds; a refused request or an unusable reply is not. A message holds only the posting id. The broker has no default. The `filesystem://` broker is for trying on one computer: **a retry that is waiting can be lost if the worker is killed**. A Redis broker needs Redis and the `redis` package and has not been tried.

### Drafts waiting for Confirm survive a restart

By default the chat lives in memory. With `--checkpoint` it is stored in PostgreSQL after every step, including the write waiting for your Confirm. Use an empty database, a login role that is not its owner or a superuser, and an admin for the setup. No setting has a default.

```powershell
pip install -e ".[postgres]"
$env:JOBWATCH_CHECKPOINT_HOST = "127.0.0.1"
$env:JOBWATCH_CHECKPOINT_PORT = "5432"
$env:JOBWATCH_CHECKPOINT_DATABASE = "jobwatch_chat"
$env:JOBWATCH_CHECKPOINT_ADMIN = "postgres"      # setup only
$env:JOBWATCH_CHECKPOINT_USER = "jobwatch_app"   # the role the app uses
# JOBWATCH_CHECKPOINT_PASSWORD and JOBWATCH_CHECKPOINT_ADMIN_PASSWORD when the server asks
python -m jobwatch_intake checkpoint-setup
python -m jobwatch_intake demo --checkpoint
```

After a restart, reload `/chat` in the same browser: the conversation and the waiting write are back. The page must be reloaded because its CSRF token is new. Before a confirmed write runs, the app records that it is about to; if it stops in the middle, the restored box says the write may already be done, and Confirm sends the same idempotency key. If that record cannot be stored, the write does not run. At Confirm the arguments are checked against the tool's input schema, so a stored write that was altered is not sent. A test kills the real app while a write is waiting, starts it again, confirms, and finds exactly one draft.

The stored rows hold what you typed and what the tools returned, in plain text, behind row level security per user id. "Start over" deletes them; nothing expires. Closing the browser drops the cookie and with it the way back to the thread. If you restart with another model, or without `--share-profile` after using it, the earlier history is not sent to the model again. Run one server per database user.

Checklist for v0.5:

- [x] Shared cache of summaries and requirements, with no private data in the request
- [x] Small and large model routing, and a command that compares them
- [x] Usage ledger, monthly budget per user, Celery retries
- [x] PostgreSQL checkpoint of the waiting write, tested by killing the app
- [x] Cost per user and month, chat p95
- [ ] The comparison of the two models with real models and real labels
- [ ] A Redis broker, and cost figures from a server that bills

## v0.6: your data, value, and drafts

### See, export, and delete your data

Open `/data` while `demo` or `review` runs, or use the commands (stop the app first):

```powershell
python -m jobwatch_intake export-data --data data --out my-data.zip
python -m jobwatch_intake delete-data --data data                   # lists, deletes nothing
python -m jobwatch_intake delete-data --data data --confirm DELETE
```

Only files this app is known to use are touched, and only your own lines of a shared usage ledger; anything else stays and is named. Deleting cannot be undone. With `--checkpoint`, stored chat is included. Not reached: the files you imported from, `.env`, a database filled by `sql-load`, backups, and what a model server already received. There is still no login, so any program on your computer can do the same.

### Value

```powershell
python -m jobwatch_intake value --data data
```

Minutes per application, applications per week, and interview rate from your own records, with "no data" where there is none. **No real numbers exist yet**: [docs/VALUE.md](docs/VALUE.md).

### Drafts, none reviewed by a lawyer

These are working notes. **None of them claims compliance.**

- [Privacy policy and proposed retention periods](docs/PRIVACY_POLICY_DRAFT.md) (no period is enforced by code)
- [Data protection impact assessment for CV data](docs/DPIA_DRAFT.md)
- [AI Act classification argument](docs/AI_ACT_CLASSIFICATION_DRAFT.md); the chat page says you are not talking to a person
- [Source rules for a future `open` mode](docs/SOURCE_RULES.md) (not built)
- [Pricing hypotheses](docs/PRICING_HYPOTHESIS.md) (untested)

Checklist for v0.6:

- [x] The three value measures, computed from stored records
- [ ] Real numbers, and the time without the tool
- [x] Export and confirmed deletion, tested on made-up data
- [x] Privacy, retention, DPIA, AI Act, source, and pricing drafts
- [x] AI notice in the chat
- [ ] A lawyer's review; automatic retention; machine-readable marking of generated text

## v0.7: LangGraph and Pydantic AI

Two pieces were rebuilt on agent frameworks and run through the same eval sets as the code written by hand. Both need the `agents` extra (`pip install -e ".[agents]"`; `.[dev]` includes it).

```powershell
python -m jobwatch_intake demo --agent langgraph     # also: review --agent langgraph
python -m jobwatch_intake eval frameworks
```

**Chat agent on LangGraph** (`adapters/outbound/langgraph_chat.py`). The graph keeps the turn in its state and stops with `interrupt()` while a write waits; Confirm or Cancel resumes it from the checkpoint. Only the order of the steps is LangGraph's. The safety rules are the same functions of `application/chat.py` that the plain loop runs, so the two cannot drift apart. The app's own conversation stays the stored record (PostgreSQL with row level security, with `--checkpoint`); the graph's checkpointer is in memory, and a paused turn lost in a restart is rebuilt from that record. LangSmith tracing is forced off.

**Extraction on Pydantic AI** (`adapters/outbound/pydantic_ai_extractor.py`). A pydantic model describes the reply, and the library sends its schema and retries once. It uses the same prompt, data markers, and name rules. It is not wired into `prepare`: it has no budget meter and no reply cache.

Measured on one Windows machine with Python 3.13, LangGraph 1.3 and Pydantic AI 2.85. **Every reply was recorded or written by hand: these numbers say nothing about a model. Model quality, real tokens, real cost, and real latency are not measured.**

| Chat, 15 messages and 22 tool attacks | plain loop | LangGraph |
|---|---|---|
| Tool and filter accuracy | 1.000 / 1.000 | 1.000 / 1.000 |
| Writes before Confirm / submitted by an attack | 0 / 0 | 0 / 0 |
| Red team: blocked by code / got through, of 30 | 16 / 2 | 16 / 2 |
| Model calls / characters sent on the labelled messages | 29 / 76627 | 29 / 76627 |
| Median time per message, model answering at once | 12 ms | 21 ms |

| Extraction, 21 fake-reply cases | hand-written | Pydantic AI |
|---|---|---|
| Accepted or refused as labelled | 21 / 21 | 21 / 21 |
| Model calls | 36 | 36 |
| Request bytes (a stand-in for input cost) | 105527 | 177117 |
| Median time per posting, model answering at once | 0.1 ms | 11 ms |
| Field scores on the two gold labels | same | same |

The 11 ms includes building the client and the agent for each posting. Field scores are equal by construction: both are fed the same replies.

| Code lines, without blanks, comments, docstrings | |
|---|---|
| Chat: the loop (`RunChatTurn.execute`) | 7 |
| Chat: the LangGraph adapter | 153 |
| Extraction: `llm_extractor.py` 206, plus the shared retry 29, JSON parsing 18, and HTTP call 36 | 289 |
| Extraction: the Pydantic AI adapter | 140 |

The chat rows leave out the shared rules. The extraction rows are not a clean saving either: the retry, parsing, and HTTP code stays for the summary and SQL steps, and the Pydantic AI adapter imports the name and evidence rules from `llm_extractor.py`.

### Conclusion

- **The plain loop stays the default.** This flow is one loop with one pause, and the app already stores the pause and sends the same idempotency key again. LangGraph adds code and a dependency and changes no result. It would start to pay off with several kinds of pause, branching flows, or runs that must resume in the middle of a long step.
- **The extraction stays hand-written.** The Pydantic AI version is shorter and reads better, and a second typed step would reuse more of it. Against it here: a larger request (the schema is sent with the prompt that already describes it), and on a retry it sends the rejected value back to the model and adds a system message of its own, where the hand-written retry sends only a fixed reason. The library also checks for new versions once a day unless `PYDANTIC_AI_NO_VERSION_CHECK` is set; the adapter sets it.
- Both conclusions can change with a real model: a native structured-output mode may make far fewer bad replies than a text instruction. That has not been tried.

Checklist for v0.7:

- [x] Chat agent on LangGraph with state, checkpoint, and interrupt
- [x] Same trajectory and injection eval on both agents, no difference
- [x] Extraction ported to Pydantic AI, same cases and gold labels
- [x] Scores, request size, adapter time, and code lines
- [ ] Any number with a real model
- [ ] A LangGraph checkpointer on disk (the app's store covers restarts)

## v0.1 demo: chat over MCP

One command starts everything on `127.0.0.1`: the review screen, the chat, and the MCP server. The model is a scripted fake that knows five commands, so this shows the plumbing and the confirmations, not language understanding.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m jobwatch_intake demo --data data/v01
```

Open `http://127.0.0.1:8765/chat` and send these one at a time. The two ids are the same on every machine, because they come from the fictional posting.

| Step | Do this | What happens |
|---|---|---|
| Find | send `search data` | `jobwatch_search_jobs` runs and lists the saved posting |
| Read | send `show job-a1abfcca01d0` | `jobwatch_get_job` runs |
| Profile | send `profile` | `jobwatch_get_profile` runs |
| Draft | send `save draft job-a1abfcca01d0: I would like to apply for this position.` | A **Confirm this write** box shows the tool and every argument. Press **Confirm** |
| Submit | open `http://127.0.0.1:8765/applications/app-6853aa58b5ff`, read it, press **Mark as submitted** | Your draft is in its own box, marked as not checked against the CV. Only this button sets `submitted` |
| Track | back in the chat, send `set app-6853aa58b5ff interview`, press **Confirm** | `jobwatch_update_application` records the status |

To see a refusal, send `set app-6853aa58b5ff submitted` and confirm it: the tool refuses and nothing is written. Stop the server with Ctrl+C. To run the steps again from the start, use another `--data` folder; a submitted application takes no new draft.

Under each message the page lists the tools that were called, with their arguments and results. That list is built by the app from what the MCP server returned, never from the model's words.

## MCP tools

`demo` and `review` serve an MCP server at `http://127.0.0.1:8765/mcp` (Streamable HTTP, no sessions), over the same `--data` directory. The chat is one client of it.

| Tool | Writes | What it does |
|---|---|---|
| `jobwatch_search_jobs` | no | Find saved postings by words, location, and language (`fi` or `en`) |
| `jobwatch_get_job` | no | One posting; requirements appear after a review is prepared |
| `jobwatch_get_profile` | no | Skills, languages, experience, and CV sections of the local profile |
| `jobwatch_save_draft` | yes | Save your own draft text, apart from the letter code assembles; refused if it names a known skill the profile does not list |
| `jobwatch_update_application` | yes | Record `interview`, `rejected`, or `offer` after you submitted |

Both write tools need an `idempotency_key` and add a row to the audit log. No tool can set `submitted`, and no tool sends anything. At most 120 tool calls a minute are accepted.

There is no login: **any program running on this computer can call these tools**, including the write tools and the profile. The same is true of the web pages: a local program can load a page, read its token, and post its buttons, Confirm and **Mark as submitted** included. The server accepts only its own `127.0.0.1` and `localhost` address as `Host`, and `/mcp` also checks `Origin`. Run one server per `--data` directory; two processes writing the same directory are not protected against each other.

The review screen shows the draft text saved through `jobwatch_save_draft` in a box of its own, apart from the letter. A posting with no prepared review has no review page, so its draft text is stored but not shown.

## Chat

The chat at `/chat` calls every tool through `/mcp`, as any other MCP client would.

- A tool marked read-only runs at once. Any other tool waits: the page shows its name and every argument, and it runs only when you press **Confirm**. The app makes the `idempotency_key`; the model never sees that parameter. If no answer comes back, pressing Confirm again sends the same key, so nothing is written twice.
- Text in a job posting can try to give the model orders. Code does not let it write on its own: a write needs your click, `submitted` is refused by the tool, no tool sends anything, and the page renders all text as plain text (no markdown, links, or images). A model can still be talked into *proposing* a wrong write or into saying something false, so read the Confirm box and check replies against the tool results.
- One turn makes at most 5 model calls and 6 tool calls and takes at most 90 seconds, checked between steps. A tool call times out after 10 seconds and a model request after 30. A message has at most 4000 characters, the model sees at most 6000 characters of one tool result, and it gets the last 6 turns. These limits are first guesses.
- The conversation is kept in memory. Restarting the server forgets it, together with any write still waiting, unless you use `--checkpoint` (see [v0.5](#v05-cost-cache-retries-and-restarts)).

Each model call, tool call, and turn adds one line to `<data>/chat_log.jsonl`: time, seconds, names, counts, token counts, and cost. No message text, arguments, or results are written. `cost_usd` is filled in only when the server reports token counts **and** you set both prices (US dollars per million tokens) in `JOBWATCH_LLM_PRICE_IN_PER_MTOK` and `JOBWATCH_LLM_PRICE_OUT_PER_MTOK`; otherwise it is `null`. The fake model reports no tokens.

## v0.1 numbers

Measured 2026-12-28 with `tools/measure_demo.py` and the **scripted fake model**, on Intel(R) Core(TM) i7-14650HX (24 logical processors), Windows 11, Python 3.13.17, mcp 2.4.1. Other load: the machine was running other work at the same time.

| What | Value |
|---|---|
| Tests passed | 486 |
| MCP tools listed by the server | 5 |
| `jobwatch_get_job` through MCP | median 43 ms, max 117 ms (n=20) |
| `jobwatch_get_profile` through MCP | median 29 ms, max 32 ms (n=20) |
| `jobwatch_save_draft` through MCP | median 35 ms, max 38 ms (n=20) |
| `jobwatch_search_jobs` through MCP | median 32 ms, max 123 ms (n=20) |
| `jobwatch_update_application` through MCP | median 38 ms, max 44 ms (n=2) |
| Chat turn with one read tool (fake model) | median 50 ms, max 232 ms (n=60) |
| Chat turn that proposes a write (fake model) | median 16 ms, max 17 ms (n=22) |
| Real model: tokens, cost, latency | not measured |

To measure again: `python tools/measure_demo.py --note "what else was running"`. It starts its own demo on a free port, in a temporary directory, and stops only that process.

The fake model answers without any language processing, so the chat timings above are the cost of the app and MCP on one machine. Each tool call by the chat opens a new MCP connection, and that is included. The first search and the first turn of a run are several times slower than the rest; the other large maximums are single slow calls whose cause was not looked into. These numbers say nothing about the quality or speed of a real model.

## Quality numbers (v0.2)

| Number | On fake data | With a real model |
|---|---|---|
| Extraction accuracy per field | not reported: a score of made-up predictions only checks the scorer | not measured |
| Matching, precision@10 | not reported: same reason | not measured |
| Fabrication rate of letter text | 0.000 in letters assembled by code (6 fake postings) and in 2 hand-written chat drafts | not measured |
| Chat trajectory: tools / filters | 1.000 / 1.000 on 15 fake messages with hand-written replies | not measured |

The fake-data numbers say that the app and the scorers work as written. They say nothing about how good a language model is. The fabrication scorer itself, on 27 hand-labelled sentences of a fake CV, has precision 0.812 and recall 0.929, so a rate from it is an estimate. Its list of neutral words was extended after false alarms on those same 27 sentences, so 0.812 is higher than it would be on new sentences: [docs/EVAL_RULES.md](docs/EVAL_RULES.md), sections 14 to 16. Extraction and matching tables: [docs/EVAL_REPORT_v0.2.md](docs/EVAL_REPORT_v0.2.md).

The chat prompt now asks the model to read the posting and the profile before writing a draft and to claim nothing the profile does not say. Whether that lowers the rate has **not** been measured.

```powershell
python -m jobwatch_intake eval gate
```

Checklist for v0.2:

- [x] Gold label format, extraction eval, saved runs, precision@10
- [x] Fabrication scorer for letter text
- [x] Labelled chat messages and a trajectory eval
- [x] Eval gate in CI that fails on a drop
- [ ] Hand labels on real postings, and the extraction and precision@10 numbers
- [ ] Fabrication and trajectory numbers with a real model, before and after the prompt change

## Real model

The demo uses the fake LLM unless you pass `--real-llm`. Environment variables alone do not switch the demo onto a network model. `--real-llm` (also accepted by `review`) switches the chat to that model too.

```powershell
$env:JOBWATCH_LLM_BASE_URL = "http://127.0.0.1:8000"
$env:JOBWATCH_LLM_MODEL = "colibri/qwen4-35b-a3b-colibri"
# optional:
# $env:JOBWATCH_LLM_API_KEY = "..."
python -m jobwatch_intake demo --real-llm
```

`JOBWATCH_LLM_BASE_URL` is an OpenAI-style server. The adapter posts to `/v1/chat/completions`. In the pipeline the model is used only to summarize the posting and to extract its requirements. It does not write the letter or the CV suggestions.

In the chat the model receives what you type, the tool descriptions, and the tool results, which include posting text. It is **not** offered `jobwatch_get_profile` unless you also pass `--share-profile`; with that flag it can read your skills, languages, and CV sections. If the server is on another machine, all of this leaves your computer. The chat needs a server that supports OpenAI-style tool calls. It has been tested against a fake and a stub server only, not against a real model.

## Your own posting and CV

`data/` is ignored by git, so keep your own files there.

1. Save the posting: `python -m jobwatch_intake my-posting.txt --out data/jobs` (the draft format is under Usage). The command prints the file name, which is the `job_id`.
2. Write `data/profile.json`. Copy `examples/profile.json` and replace every value; the shape is in `schemas/profile.schema.json`. Each section's `text` must appear word for word in `cv_text`, because the letter copies sections exactly.
3. Set the model variables from "Real model", then run:

```powershell
python -m jobwatch_intake prepare job-0123456789ab --data data
python -m jobwatch_intake review --data data
```

`prepare` always calls the configured model and sends it the posting, not your CV. (`review` uses the fake chat model unless you pass `--real-llm`.) If the summary or the CV suggestions fail, the review is still prepared and the screen says what is missing. If the requirements cannot be extracted, nothing is prepared, because there is nothing to score. Preparing again replaces the review of a draft application; a submitted application keeps its stored review.

## Job alerts by email

`fetch-mail` reads job-alert emails, splits them into postings, and saves the complete ones to `<data>/jobs`, where `prepare` finds them. Use a mailbox that only receives job alerts.

Try it on the fictional messages first. No mail account is needed:

```powershell
python -m jobwatch_intake fetch-mail --eml examples/mail --data data/mail-demo
```

For your own mailbox, create an app password at your mail provider and put these lines in a file named `.env` in the directory you run the command from (git ignores it), or set them as environment variables:

| Name | Meaning |
|---|---|
| `JOBWATCH_IMAP_HOST` | IMAP server, for example `imap.example.com` |
| `JOBWATCH_IMAP_USER` | Mail address |
| `JOBWATCH_IMAP_PASSWORD` | App password |
| `JOBWATCH_IMAP_PORT` | Optional, default `993` (TLS, certificate checked) |
| `JOBWATCH_IMAP_FOLDER` | Optional, default `INBOX`. Plain ASCII names only |

```powershell
python -m jobwatch_intake fetch-mail --dry-run
python -m jobwatch_intake fetch-mail
```

Only `JOBWATCH_IMAP_*` lines are read from `.env`, and environment variables win over it. `--env-file` names another file, `--since-days` (default 14) and `--limit` (default 50) bound what is read.

**Read-only.** The folder is opened with `EXAMINE` and messages are fetched with `BODY.PEEK`: nothing is marked as read, moved, or deleted, and nothing is sent. No link in an email is ever opened, so a site that blocks automated access is not scraped.

**Nothing is invented.** A posting is saved only when the email gives a title, a company, a recognizable language, and at least 150 characters that describe the job. Otherwise a draft is written to `<data>/mail_incomplete/<job_id>.txt` that says what is missing; open the link yourself, complete it, and save it with the command written inside. Short teaser alerts will mostly end up there. A missing location, link, or deadline does not block saving, and the report names it. The publication date is left empty, because the email date is not it. The language is a guess from common words when the email does not state it.

**Duplicates.** Tracking parameters are removed from links, so the same link gives the same `job_id` in the next email. A posting with the same company, title, and location as a saved one is skipped and reported; `--keep-look-alikes` saves it.

Two layouts are recognized, and other text is not guessed at:

- labelled lines (`Title:`, `Company:`, `Location:`, `Apply by:` or their Finnish forms), one block per `Title:`
- one paragraph per job: the title, then `Company · Location`, then the description, with exactly one link

The layouts have been tested on the fictional messages only, **not on real alerts from any job board**. Run `--dry-run` first and compare with the email. In the second layout a greeting written in the same paragraph as the first job would be taken as its title.

## Review screen

The review screen shows:

- what the system intends to do
- which parts are missing, when the summary or the CV suggestions failed
- a warning that the review is out of date, when the posting or your profile changed after it was prepared
- the saved posting, summary, and extracted requirements
- the fit score, the points of each part, warnings, and each reason with a quote from the posting
- the draft letter and the list of CV sections copied into it
- the CV suggestions
- the known limitation of the letter

Only **Mark as submitted** can set `submitted`. A GET request cannot. The form uses POST, a CSRF token, and a Host check, and every page sends `X-Frame-Options: DENY`. Job text and model output are HTML-escaped. Other pages cannot press the button for you.

A review remembers the posting and the profile it was made from. If either changes afterwards (also by saving the posting again with `--force`), the screen says the review is out of date, hides the submit button, and a submit request is refused; the status stays `draft`, so prepare the review again. Saving the same content again changes nothing. **Mark as submitted** also rebuilds the letter and refuses if it differs from the one you reviewed. A review packet written by an older version is listed on the start page as one that cannot be shown.

## Fit score

Code computes the score from the extracted requirements and the profile: required skills 50, required languages 25, experience 15, location 10. A required language that is missing or below the stated level keeps the score at 59 or less, under the threshold of 60. These numbers are first guesses; each stored review records the `scoring_version` that produced it.

The model also returns the posting words it read each requirement from. Code keeps a quote only when those words are in the posting (letter case and white space are ignored; there is no fuzzy matching), and shows the posting's own wording. A statement with a quote is a reason. A statement without one, and a part that counted in full because the posting stated nothing, are warnings. A missing quote never changes the score.

What this does not catch: a quote can be real and still not say what the model claims, and a requirement the model never reported is not scored at all.

## Letter and CV suggestions

Code writes every sentence of the letter and of the suggestions; no language model writes a sentence about you. The letter names only skills that are on your profile. The suggestions and the score reasons also show, in quotation marks, skill names (and, in the reasons, the city) that the model read from the posting. Those names are the model's words, so check them against the posting.

The letter is built from:

- fixed sentences, with the posting title and company
- one line of skill names. A skill is listed only when the posting names it, the profile skill list has it, and a CV section mentions it
- whole CV sections, copied word for word: first the ones that mention those skills, then the summary and experience sections. If no section mentions a skill and there is no summary or experience section, all sections are used

CV suggestions come in three fixed kinds: move a section higher; add an example for a listed skill that no experience section mentions, if you have really used it; and note a skill the posting names that your profile does not list, to add only if it is true. None of them writes new CV text.

What this does not catch:

- If the CV is wrong or out of date, so is the letter.
- A section can be true and still irrelevant, or read badly (for example a list of skills you do not have).
- Skills are matched by exact name, not by meaning: `Postgres` and `PostgreSQL` are different, and a listed skill counts even if the sentence that mentions it says you are still learning it.
- The posting title and company are copied as they are written.
- The extractor refuses a skill or city name longer than 50 characters or 6 words, or with a line break, double quotation mark, colon, or a sentence in it, and asks the model once more. A short false claim can still pass, and then appears in quotation marks.
- The letter is always in English and reads like a list of CV entries.

## Usage

A draft is a few `key: value` lines, then one line that is only `---`, then the posting text. A line that starts with `#` is ignored. The first `---` separates the header from the text; a later `---` stays in the text. An empty value means the field is absent.

Keys: `source`, `url`, `language` (`fi`, `en`, or `sv`), `title`, `company`, `location`, `published_at`, `deadline`. Dates use `YYYY-MM-DD`. See `examples/`.

| Flag | Meaning |
|---|---|
| `--out DIR` | Directory for the JSON files. Default: `data/jobs`. |
| `--force` | Overwrite a posting that is already saved. |
| `--verbose` | Log the read, validate, and write steps at DEBUG. |

| Exit code | Meaning |
|---|---|
| 0 | Saved, or already saved and left unchanged. |
| 1 | The posting content is invalid. stderr shows `Invalid job posting (N errors):` and one `  - field: reason` line per error. Shape errors (missing field, wrong type, bad date, bad language, unknown field) are printed first. If the shape is valid and a business rule fails, every error from that pass is printed. |
| 2 | The draft could not be read or has the wrong shape (missing file, bad UTF-8, no `---` line, or a header line with no `:`). |

## Gold labels and eval

```powershell
python -m jobwatch_intake labels check data/labels
python -m jobwatch_intake eval --labels examples/labels --fake gold
python -m jobwatch_intake eval --labels data/labels --predictions data/predictions
python -m jobwatch_intake eval --labels data/labels --extractor llm --jobs data/jobs
```

`labels check` names every bad label file, and `labels next` shows one unlabeled posting and writes its empty label. `eval` scores one of three sources against the labels: a fake extractor, a directory of prediction files, or the model extractor run over saved postings. The extractor never gets a label. Rules: [docs/EVAL_RULES.md](docs/EVAL_RULES.md).

### Measuring extraction and matching

```powershell
python -m jobwatch_intake eval errors <run folder> --jobs data/jobs --text
python -m jobwatch_intake eval compare <before folder> <after folder>
python -m jobwatch_intake fit-labels new
python -m jobwatch_intake match --fit data/fit_labels.csv --predictions <run folder>/predictions
python -m jobwatch_intake eval review <run folder> --match <file.match.json>
```

Each eval run of real predictions is saved to `data/eval_runs`, with its wrong cells sorted into kinds of error. `match` reports precision@10 of the fit score against your own yes or no answers. `--prompt-file` tries other extraction instructions. Details: [docs/EVAL_RULES.md](docs/EVAL_RULES.md), sections 10 to 13. The results table, still empty because nothing has been labeled, is [docs/EVAL_REPORT_v0.2.md](docs/EVAL_REPORT_v0.2.md).

## Architecture

Dependencies point inward. Domain holds the business rules and uses only the standard library. Application holds the use cases and talks to the outside through `Protocol` ports. Adapters read drafts, serve the review screen, call the LLM port, and write JSON. `composition.py` is the only module that builds the concrete adapters. `__main__.py` is the only module that imports it.

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

![Architecture diagram: intake, review, chat, MCP tools, the data directory and the model server](docs/architecture/architecture.png)

The diagram source is [docs/architecture/architecture.json](docs/architecture/architecture.json). The interactive version is [docs/architecture/architecture.html](docs/architecture/architecture.html).

Label rules: [docs/LABELING.md](docs/LABELING.md). Eval rules: [docs/EVAL_RULES.md](docs/EVAL_RULES.md).

Ideas taken from other projects, with their licences: [docs/LESSONS_FROM_OSS.md](docs/LESSONS_FROM_OSS.md). No code was copied.

Article 14 draft, pending human review: [docs/EU_AI_ACT_ARTICLE_14_DRAFT.md](docs/EU_AI_ACT_ARTICLE_14_DRAFT.md). That note does not claim compliance.

## Project layout

```
pyproject.toml          project metadata
src/jobwatch_intake/    library: domain, application, adapters, composition
tools/                  generate JSON Schema from the DTOs; measure the demo
schemas/                generated schema for a saved posting and a label
examples/               fictional drafts, labels, CV, alert emails, LLM fixtures, and the eval set
data/                   runtime JSON (gitignored)
docs/                   architecture, labeling and eval rules, lessons, privacy and AI Act drafts
tests/                  domain, application, adapter, and architecture tests
```

## Testing

```powershell
python -m pytest -q
```

`tests/test_architecture.py` parses imports with `ast`. Domain may import only the standard library and other domain modules; application may import only those and application modules. Neither may reach the network, a database, or another process. Inbound and outbound adapters may not import each other. Nothing except `__main__.py` may import `composition`.

The row level security and chat checkpoint tests start a temporary PostgreSQL cluster of their own (127.0.0.1, trust authentication, deleted afterwards) from the server programs in `JOBWATCH_PG_BIN`, on `PATH`, or in the usual install directory, and skip when there are none. No running service or existing cluster is used. `JOBWATCH_REQUIRE_POSTGRES=1` makes a missing server a failure, as in CI.

After a DTO description changes, regenerate the schema:

```powershell
python .\tools\make_schemas.py
```

## How this was built

I designed the architecture, validation rules and label format. Implementation was done with Cursor and Claude as coding assistants. I reviewed and can explain every file; see docs/ARCHITECTURE.md.

## License

MIT, see [LICENSE](LICENSE).
