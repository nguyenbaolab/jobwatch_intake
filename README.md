# jobwatch_intake

A local job-application assistant, built as a portfolio project (version 0.7). It collects job postings, extracts what each one asks for, compares that with your profile, and helps you prepare a cover letter and CV for it. You review everything on your own machine and decide what to send: the app never submits an application or opens an employer page.

The engineering points:

- **The model reads, code decides.** A local language model summarizes the posting and extracts its requirements. Code scores the fit, assembles the letter, and orders the CV.
- **Claims are checked.** Generated and edited text is checked against your profile before it is used or downloaded.
- **Writes need a person.** The chat works through MCP tools, every write waits for **Confirm**, and only a button on the review screen records `submitted`.
- **Clean Architecture.** Domain and application code have no network or database access, and a test enforces the dependency rules.

The demo uses a scripted fake model, and **no real model has been measured**.

## Architecture

![Architecture diagram: Gmail label and saved postings into intake, review and export, profile page, chat and MCP tools, the data directory, the local model server and the optional Claude API](docs/architecture/architecture.png)

The diagram source is [docs/architecture/architecture.json](docs/architecture/architecture.json). The interactive version is [docs/architecture/architecture.html](docs/architecture/architecture.html).

## Try it

Python 3.11 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # macOS and Linux: source .venv/bin/activate
pip install -e ".[dev]"
python -m jobwatch_intake demo
```

The demo prepares a review of a fictional posting for a fictional person and serves it at `http://127.0.0.1:8765`, with the chat at `/chat` and the MCP server at `/mcp`. No model server is needed.

## What it does

- **Collects postings** from files you write, job pages you saved, and job-alert mail in [one Gmail label](docs/GUIDE.md#job-alerts-by-email), read-only over IMAP. Digest emails become short listings until you paste the description.
- **Prepares a review:** summary, requirements, fit score with reasons, cover-letter draft, and CV suggestions.
- **Keeps your profile:** view and edit skills, languages, and CV sections, and see which skills each saved posting asks for that you have or lack.
- **Exports per posting:** edit the [letter](docs/GUIDE.md#edit-the-letter-and-download-a-pdf) or the [arranged CV](docs/GUIDE.md#profile-page-cv-export-and-job-alerts-on-screen) and download it as PDF or DOCX. A download that names a known skill or a number your profile does not support is refused.
- **Optional API mode** (paid, off by default): Claude Haiku 5.5 writes the letter's paragraphs and suggests a CV order. Code checks the reply and falls back to copied CV lines, under a monthly cost cap. It [sends the job description and your CV sections to Anthropic](docs/GUIDE.md#api-mode-optional-paid).
- **Chat** over five MCP tools, with confirmation for every write.
- **Search and questions:** full-text, word-hash vector, and fused search; text-to-SQL behind a read-only database role and a code check.
- **Operations:** reply cache, small and large model routing, monthly budget, retry queue, restart-safe chat in PostgreSQL, data export and deletion.
- **Agent frameworks:** the chat loop on LangGraph and extraction on Pydantic AI, compared with the hand-written code.

Details and every command: [docs/GUIDE.md](docs/GUIDE.md).

## Results

All on fake data, with scripted or hand-written model replies. Full tables and how to read them: [docs/RESULTS.md](docs/RESULTS.md).

| What | Result |
|---|---|
| Tests (with PostgreSQL) | 1101 passed |
| 30 attacks on the chat and extraction, model fully fooled by script | 16 blocked by code, 12 stopped only by Confirm, 2 got through |
| 30 hand-written SQL attacks on the code check | 30 refused |
| Fabrication scorer, 27 sentences | precision 0.812, recall 0.929; its word list was tuned on the same 27 sentences, so precision on new ones would be lower |
| Anything with a real model | not measured |

## Limits

This is a single-user local app with no login, tested on made-up data only. The full list of limits and what is not done: [docs/LIMITS.md](docs/LIMITS.md).

## Your own data

The repository is public. Keep your files in `data/`, which git ignores. `.gitignore` also covers the file names used in the examples (`*.pdf`, `*.docx`, `*.zip`, `*.eml`, `my-*`, `saved-page.html`, `profile.json`, `.env`), but not a file with another name: check `git status` before you commit.

## Documentation

| Topic | File |
|---|---|
| Commands and behaviour | [docs/GUIDE.md](docs/GUIDE.md) |
| Limits and what is not done | [docs/LIMITS.md](docs/LIMITS.md) |
| Measured numbers | [docs/RESULTS.md](docs/RESULTS.md), [docs/EVAL_REPORT_v0.2.md](docs/EVAL_REPORT_v0.2.md) |
| Architecture | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Threat model | [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) |
| Eval and labelling rules | [docs/EVAL_RULES.md](docs/EVAL_RULES.md), [docs/LABELING.md](docs/LABELING.md) |
| Ideas from other projects | [docs/LESSONS_FROM_OSS.md](docs/LESSONS_FROM_OSS.md) |
| Draft privacy, DPIA, and AI Act notes (no compliance claim) | [privacy](docs/PRIVACY_POLICY_DRAFT.md), [DPIA](docs/DPIA_DRAFT.md), [classification](docs/AI_ACT_CLASSIFICATION_DRAFT.md), [Article 14](docs/EU_AI_ACT_ARTICLE_14_DRAFT.md) |
| Older plans and diagrams | [docs/archive/](docs/archive/) |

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

## How this was built

I designed the architecture, validation rules and label format. Implementation was done with Cursor and Claude as coding assistants.

## License

MIT, see [LICENSE](LICENSE). The bundled DejaVu Sans font has [its own licence](src/jobwatch_intake/adapters/outbound/fonts/LICENSE-DejaVu.txt).
