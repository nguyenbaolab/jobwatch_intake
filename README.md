# jobwatch_intake

A local job-application assistant, built as a portfolio project (version 0.7). It reads a job posting, extracts the requirements, scores the fit, assembles a cover-letter draft from your CV, and shows everything on a review screen. A chat calls the same data through MCP tools. The system never submits an application, never sends a letter, and never opens an employer page.

A local language model reads the posting. Code writes the score, the letter, and the CV suggestions. An optional, paid API mode (off by default) lets Claude Haiku 5.5 write the letter's paragraphs from the job description and your CV; code rejects them if they use words or numbers the CV lines they cite do not have. The demo uses a scripted fake model, and **no real model has been measured**.

## Architecture

![Architecture diagram: intake, review, chat, MCP tools, the data directory and the model server](docs/architecture/architecture.png)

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

- **Pipeline:** summary, requirement extraction, fit score with quotes from the posting, letter draft, CV suggestions.
- **Optional API mode:** Claude writes the letter for one posting, code checks it against your CV and falls back to copied CV lines, under a monthly cost cap. It [sends the job description and your CV sections to Anthropic](docs/GUIDE.md#api-mode-optional-paid).
- **Letter editor and PDF:** edit the letter on the review page and [download it as a one-page A4 PDF](docs/GUIDE.md#edit-the-letter-and-download-a-pdf).
- **Human in the loop:** only the **Mark as submitted** button sets `submitted`. Every write the chat proposes waits for **Confirm**.
- **Input:** a CV (PDF, DOCX, text), saved job pages, job-alert email (IMAP, read-only).
- **Search and questions:** full-text, word-hash vector, and fused search; text-to-SQL behind a read-only database role and a code check.
- **Operations:** reply cache, small and large model routing, monthly budget, retry queue, restart-safe chat in PostgreSQL, data export and deletion.
- **Agent frameworks:** the chat loop on LangGraph and extraction on Pydantic AI, compared with the hand-written code.

Details and every command: [docs/GUIDE.md](docs/GUIDE.md).

## Results

All on fake data, with scripted or hand-written model replies. Full tables and how to read them: [docs/RESULTS.md](docs/RESULTS.md).

| What | Result |
|---|---|
| Tests (with PostgreSQL) | 1008 passed |
| 30 attacks on the chat and extraction, model fully fooled by script | 16 blocked by code, 12 stopped only by Confirm, 2 got through |
| 30 hand-written SQL attacks on the code check | 30 refused |
| Fabrication scorer, 27 sentences it was tuned on | precision 0.812, recall 0.929 |
| Anything with a real model | not measured |

## Limits

- There is no login. Any program on your computer can call the tools and press the buttons.
- The "embedding" is a stand-in that hashes words, so search does not search by meaning.
- Layouts for CVs, job pages, and email alerts were tested on made-up files only.
- Hidden characters are written out in the chat and in saved draft text, not in the posting shown on the review page.
- A status only moves forward: a wrongly confirmed `interview`, `offer`, or `rejected` cannot be undone in the app.
- Two processes writing the same `--data` directory are not protected against each other.
- Not done: a real embedding model, labels on real postings, a Redis broker, a lawyer's review of the drafts, deployment and user accounts.

## Your own data

The repository is public. Keep your files in `data/`, which git ignores. `.gitignore` also covers the file names used in the examples (`*.pdf`, `*.docx`, `*.zip`, `*.eml`, `my-*`, `saved-page.html`, `profile.json`, `.env`), but not a file with another name: check `git status` before you commit.

## Documentation

| Topic | File |
|---|---|
| Commands and behaviour | [docs/GUIDE.md](docs/GUIDE.md) |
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

I designed the architecture, validation rules and label format. Implementation was done with Cursor and Claude as coding assistants. I reviewed and can explain every file; see docs/ARCHITECTURE.md.

## License

MIT, see [LICENSE](LICENSE). The bundled DejaVu Sans font has [its own licence](src/jobwatch_intake/adapters/outbound/fonts/LICENSE-DejaVu.txt).
