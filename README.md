# jobwatch_intake

Intake step of Jobwatch. It reads a job-posting draft, validates it, and stores one JSON file per posting.
Week 2 adds a local pipeline: summary, requirement extraction, fit score, cover-letter draft, CV suggestions, and a review screen. A language model reads the posting; the letter and the CV suggestions are assembled by code. The system never submits an application and never opens an employer page.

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

The demo uses the fictional posting, the fictional CV, and a scripted fake LLM. No model server is required.

```powershell
python -m jobwatch_intake demo
```

That command saves the example posting, runs summary → extraction → fit score → letter → CV suggestions, writes a review packet, and serves the review screen at `http://127.0.0.1:8765`. Open the printed application URL. Read the posting, the score reasons, the letter, and the CV suggestions. After you would have applied yourself, press **Mark as submitted**. That button only records the status. It does not send the letter.

`--prepare-only` runs the same pipeline and exits without serving. `--data DIR` chooses the runtime directory (default `data/demo`). If `DIR/profile.json` already exists, the demo leaves that file unchanged. If the demo application is already submitted, a later run with the same `--data` leaves that record unchanged and still opens the review screen. `--port` changes the local port. The bind address is always `127.0.0.1`.

To reopen a prepared review later:

```powershell
python -m jobwatch_intake review --data data/demo
```

## MCP tools

`demo` and `review` also serve an MCP server at `http://127.0.0.1:8765/mcp` (Streamable HTTP, no sessions), over the same `--data` directory.

| Tool | Writes | What it does |
|---|---|---|
| `jobwatch_search_jobs` | no | Find saved postings by words, location, and language (`fi` or `en`) |
| `jobwatch_get_job` | no | One posting; requirements appear after a review is prepared |
| `jobwatch_get_profile` | no | Skills, languages, experience, and CV sections of the local profile |
| `jobwatch_save_draft` | yes | Save your own draft text, apart from the letter code assembles |
| `jobwatch_update_application` | yes | Record `interview`, `rejected`, or `offer` after you submitted |

Both write tools need an `idempotency_key` and add a row to the audit log. No tool can set `submitted`, and no tool sends anything. At most 120 tool calls a minute are accepted.

There is no login: **any program running on this computer can call these tools**, including the write tools and the profile. The server accepts only its own `127.0.0.1` and `localhost` address as `Host` and `Origin`. Run one server per `--data` directory; two processes writing the same directory are not protected against each other.

The review screen does not show draft text saved through `jobwatch_save_draft` yet.

## Real model

The demo uses the fake LLM unless you pass `--real-llm`. Environment variables alone do not switch the demo onto a network model.

```powershell
$env:JOBWATCH_LLM_BASE_URL = "http://127.0.0.1:8000"
$env:JOBWATCH_LLM_MODEL = "colibri/qwen4-35b-a3b-colibri"
# optional:
# $env:JOBWATCH_LLM_API_KEY = "..."
python -m jobwatch_intake demo --real-llm
```

`JOBWATCH_LLM_BASE_URL` is an OpenAI-style server. The adapter posts to `/v1/chat/completions`. The model is used only to summarize the posting and to extract its requirements. It does not write the letter or the CV suggestions.

## Your own posting and CV

`data/` is ignored by git, so keep your own files there.

1. Save the posting: `python -m jobwatch_intake my-posting.txt --out data/jobs` (the draft format is under Usage). The command prints the file name, which is the `job_id`.
2. Write `data/profile.json`. Copy `examples/profile.json` and replace every value; the shape is in `schemas/profile.schema.json`. Each section's `text` must appear word for word in `cv_text`, because the letter copies sections exactly.
3. Set the model variables from "Real model", then run:

```powershell
python -m jobwatch_intake prepare job-0123456789ab --data data
python -m jobwatch_intake review --data data
```

`prepare` always calls the configured model and sends it the posting, not your CV. If the summary or the CV suggestions fail, the review is still prepared and the screen says what is missing. If the requirements cannot be extracted, nothing is prepared, because there is nothing to score. Preparing again replaces the review of a draft application; a submitted application keeps its stored review.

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

`labels check` names every bad label file. `eval` scores one of three sources against the labels: a fake extractor, a directory of prediction files, or the model extractor run over saved postings. The extractor never gets a label. Rules: [docs/EVAL_RULES.md](docs/EVAL_RULES.md).

## Architecture

Dependencies point inward. Domain holds the business rules and uses only the standard library. Application holds the use cases and talks to the outside through `Protocol` ports. Adapters read drafts, serve the review screen, call the LLM port, and write JSON. `composition.py` is the only module that builds the concrete adapters. `__main__.py` is the only module that imports it.

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

Label rules: [docs/LABELING.md](docs/LABELING.md). Eval rules: [docs/EVAL_RULES.md](docs/EVAL_RULES.md).

Ideas taken from other projects, with their licences: [docs/LESSONS_FROM_OSS.md](docs/LESSONS_FROM_OSS.md). No code was copied.

Article 14 draft, pending human review: [docs/EU_AI_ACT_ARTICLE_14_DRAFT.md](docs/EU_AI_ACT_ARTICLE_14_DRAFT.md). That note does not claim compliance.

## Project layout

```
pyproject.toml          project metadata
src/jobwatch_intake/    library: domain, application, adapters, composition
tools/                  generate JSON Schema from the DTOs
schemas/                generated schema for a saved posting and a label
examples/               fictional drafts, labels, CV, and LLM fixtures
data/                   runtime JSON (gitignored)
docs/                   architecture, labeling and eval rules, lessons, Article 14 draft
tests/                  domain, application, adapter, and architecture tests
```

## Testing

```powershell
python -m pytest -q
```

`tests/test_architecture.py` parses imports with `ast`. Domain may import only the standard library and other domain modules; application may import only those and application modules. Neither may reach the network, a database, or another process. Inbound and outbound adapters may not import each other. Nothing except `__main__.py` may import `composition`.

After a DTO description changes, regenerate the schema:

```powershell
python .\tools\make_schemas.py
```

## How this was built

I designed the architecture, validation rules and label format. Implementation was done with Cursor and Claude as coding assistants. I reviewed and can explain every file; see docs/ARCHITECTURE.md.

## License

MIT, see [LICENSE](LICENSE).
