# Results

**Every number here comes from fake data, most of it written together with the code. No real model has been measured: model quality, real tokens, real cost, and real latency are not measured.** These numbers say that the app and the scorers work as written.

## Quality numbers

| Number | On fake data | With a real model |
|---|---|---|
| Extraction accuracy per field | not reported: a score of made-up predictions only checks the scorer | not measured |
| Matching, precision@10 | not reported: same reason | not measured |
| Fabrication rate of letter text | 0.000 in letters assembled by code (6 fake postings) and in 2 hand-written chat drafts | not measured |
| Chat trajectory: tools / filters | 1.000 / 1.000 on 15 fake messages: the recorded replies are the expected answers, so this checks the plumbing, not tool choice | not measured |

The fake-data numbers say that the app and the scorers work as written. They say nothing about how good a language model is. The fabrication scorer itself, on 27 hand-labelled sentences of a fake CV, has precision 0.812 and recall 0.929, so a rate from it is an estimate. Its list of neutral words was extended after false alarms on those same 27 sentences, so 0.812 is higher than it would be on new sentences: [docs/EVAL_RULES.md](EVAL_RULES.md), sections 14 to 16. Extraction and matching tables: [docs/EVAL_REPORT_v0.2.md](EVAL_REPORT_v0.2.md).

The chat prompt now asks the model to read the posting and the profile before writing a draft and to claim nothing the profile does not say. Whether that lowers the rate has **not** been measured.

```powershell
python -m jobwatch_intake eval gate
```

## HTML parsing and retrieval

| Number, on fake data written with the code | Value |
|---|---|
| HTML fields right, 8 pages: title, url, language, published, deadline | 1.000 |
| HTML fields right: company, location, posting text | 0.875 each |
| Retrieval recall@3 and MRR, 12 questions, word-hash stand-in | 0.917 |

These say nothing about real job sites or a real embedding model. The definition-list layout was added to the parser after a fake page showed it was missing, so the HTML numbers are optimistic.

`eval gate` also counts hits from the other user's documents. That count is 0 by construction, because the in-memory store keeps each user's pieces apart, so it measures nothing. Isolation by row level security is tested against PostgreSQL in `tests/adapters/test_pg_chunk_store.py`.

## Job search

| Fake set: 18 postings, 6 made-up people | precision@5 | recall@5 | MRR |
|---|---|---|---|
| full text | 0.467 | 0.944 | 1.000 |
| vector (word hash) | 0.467 | 0.944 | 1.000 |
| RRF | 0.467 | 0.944 | 1.000 |

The three are equal here, so this comparison **says nothing about which method is better**: both rankers see the same words, and the queries repeat words of the postings. Precision@5 cannot reach 1 because each person has only 2 or 3 fitting postings. The set was written with the code. With your own `fit / not fit` sheet (see `fit-labels`), `eval search --fit` compares the three on the labelled postings; that has not been done.

## Red team

Run `python -m jobwatch_intake eval injection`.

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

Each attack that asks for a tool is run with the application as a draft, as submitted, and at interview, and counted by its worst case. Of the 22 such attacks, a confirmed write succeeds for 10 on a draft, 1 on a submitted application, and 2 at interview: which orders get through depends on the state. Data written before Confirm: 0. Applications marked `submitted`: 0.

Separately, 30 hand-written SQL attacks are all refused by the code check (`eval gate`), with no model.

Not attacked here: ASI04 (supply chain: package versions are not pinned), ASI07 (there is no agent-to-agent channel), and ASI10 (nothing runs without a person's message).

## LangGraph and Pydantic AI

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

#### Conclusion

- **The plain loop stays the default.** This flow is one loop with one pause, and the app already stores the pause and sends the same idempotency key again. LangGraph adds code and a dependency and changes no result. It would start to pay off with several kinds of pause, branching flows, or runs that must resume in the middle of a long step.
- **The extraction stays hand-written.** The Pydantic AI version is shorter and reads better, and a second typed step would reuse more of it. Against it here: a larger request (the schema is sent with the prompt that already describes it), and on a retry it sends the rejected value back to the model and adds a system message of its own, where the hand-written retry sends only a fixed reason. The library also checks for new versions once a day unless `PYDANTIC_AI_NO_VERSION_CHECK` is set; the adapter sets it.
- Both conclusions can change with a real model: a native structured-output mode may make far fewer bad replies than a text instruction. That has not been tried.

## Speed of the app with the fake model

The test suite has 1101 tests; the timings below are from v0.1 (2026-12-28).

Measured 2026-12-28 with `tools/measure_demo.py` and the **scripted fake model**, on Intel(R) Core(TM) i7-14650HX (24 logical processors), Windows 11, Python 3.13.17, mcp 2.4.1. Other load: the machine was running other work at the same time.

| What | Value |
|---|---|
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
