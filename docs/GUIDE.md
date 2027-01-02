# Guide

How to run each part of Jobwatch. Commands run from the repository root. Start with the [README](../README.md); measured numbers are in [RESULTS.md](RESULTS.md).

## CV, saved job pages, and search

```powershell
pip install -e ".[dev]"
python -m jobwatch_intake import-cv my-cv.pdf --data data
python -m jobwatch_intake import-html saved-page.html --url https://example.com/job --out data/jobs
python -m jobwatch_intake retrieve "python pipelines" --data data
python -m jobwatch_intake eval html
python -m jobwatch_intake eval retrieval
```

**CV.** `import-cv` reads `.pdf`, `.docx`, `.txt`, or `.md` and writes `<data>/profile.json` only when the result passes the profile rules. It expects your name on the first line, `Location: ...` and `Years of experience: N` lines, and the headings Summary, Skills, Languages (`English good, Finnish basic`), Experience, Projects, and Education. What it cannot find is reported, not guessed. A CV laid out in columns or tables, or scanned, will not read well; there is no OCR. It has been tried only on PDF and DOCX files that the tests build themselves, **not on a file exported by Word, Google Docs, or another real tool**. `--dry-run` only checks. PDF text comes from `pypdf` (pure Python, BSD); DOCX needs no library.

**Job pages.** `import-html` reads a page you saved yourself; it opens no link. It uses the page's schema.org `JobPosting` data, then labelled lines and headings, and refuses a page that gives no title, company, or language.

**Search.** `retrieve` splits your CV sections, saved drafts, and `<data>/notes/*.txt` into pieces and ranks them. The "embedding" is a stand-in that hashes words, so it finds shared words, not shared meaning. Everything is held in memory for that one command. No file over 5 MB is read, whether it is a CV, a page, or a note.

**Two users.** A PostgreSQL store with row level security implements the same port and is tested for isolation between two users. It refuses a table without forced row level security, the table owner, and a role that can become one that bypasses the policy. No command uses it yet, there is no login, and the local app still has one user.

## Search saved postings

```powershell
python -m jobwatch_intake find-jobs "python pipelines" --data data
python -m jobwatch_intake find-jobs --data data --method fulltext
python -m jobwatch_intake eval search
python -m jobwatch_intake eval search --fit data/fit_labels.csv --data data
```

`find-jobs` ranks the saved postings three ways: `fulltext` (BM25, written in Python), `vector` (cosine of embeddings), and `rrf` (the two merged by reciprocal rank fusion, the default). Without a query it uses the skills in your profile. **The embedding is still the word-hash stand-in**, so `vector` also matches only words spelled the same, and two different words can land in the same slot and match by accident. Nothing here searches by meaning. The chat tool `jobwatch_search_jobs` is unchanged.

## Ask a question in plain words (text-to-SQL)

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

## Chat demo over MCP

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
- The conversation is kept in memory. Restarting the server forgets it, together with any write still waiting, unless you use `--checkpoint` (see [below](#drafts-waiting-for-confirm-survive-a-restart)).

Each model call, tool call, and turn adds one line to `<data>/chat_log.jsonl`: time, seconds, names, counts, token counts, and cost. No message text, arguments, or results are written. `cost_usd` is filled in only when the server reports token counts **and** you set both prices (US dollars per million tokens) in `JOBWATCH_LLM_PRICE_IN_PER_MTOK` and `JOBWATCH_LLM_PRICE_OUT_PER_MTOK`; otherwise it is `null`. The fake model reports no tokens.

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

Without API mode, code writes every sentence of the letter and of the suggestions; no language model writes a sentence about you. In [API mode](#api-mode-optional-paid) Claude writes the letter's paragraphs and code checks them. The letter names only skills that are on your profile. The suggestions and the score reasons also show, in quotation marks, skill names (and, in the reasons, the city) that the model read from the posting. Those names are the model's words, so check them against the posting.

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

## Edit the letter and download a PDF

The **Letter** part of a review is a text box holding the current version, with a line above it that says which version it is. Edit it, fill in the contact line (your profile has no email or phone field, so it starts with your location), and press **Download as PDF**.

The PDF is one A4 page: your name and contact line, the date, the company and position, the text exactly as you left it (greeting, body, closing), then "Sincerely," and your name. The type shrinks from 11 to 9 points to fit; a longer letter is refused, as is a character the font cannot draw (for example Chinese). Vietnamese and Finnish letters are covered by the embedded DejaVu Sans. Edits are not saved, the file is not stored by the app, and nothing is sent to anyone. It works with API mode off. A review that is out of date has no export.

## Profile page, CV export, and job alerts on screen

The web app (`review` or `demo`) has two more pages.

**Profile** (`/profile`). View and edit your skills, spoken languages, years, city, and CV sections (experience, projects, and the rest). For each saved posting it lists the skills the profile has and lacks. They come from the review of that posting if there is one, else from the job alert, else from a word search against a fixed list of skill names, which can miss skills. The page says which. Saving a change makes earlier reviews out of date; prepare them again.

**CV for one posting.** On a current review, "Arrange your CV for this posting" shows your CV sections in the order for that posting, plus the skills it asks for that a section mentions. Code adds no skill, number, or sentence, and moves no line from one section to another. Edit the text, then download PDF (up to three A4 pages) or DOCX. Text of your CV outside the profile's sections is not included. The letter can be downloaded as DOCX too; the DOCX uses the fonts of the program that opens it. Downloads are not saved, and nothing is sent or submitted.

**What a download refuses.** The edited letter or CV is refused when it names a skill that is not on your profile (from the same fixed list of skill names as above, so another skill passes) or a number that neither your CV nor a profile section holds. Text copied word for word from a section passes. To use a true one, add it to the profile first. Your original CV text is never changed by the profile page; a section you add or rewrite is stored beside it and marked "added by you".

**Job alerts** (`/mail`). The mail counters, a "Fetch mail now" button, and the short listings that still need a description, each with a box to paste it. A short listing is not enough to write from: no review, letter, CV, or text draft is made for it until it has a description.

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

## API mode (optional, paid)

Off by default. With it on, you can ask Claude Haiku 5.5 (`claude-haiku-5-5`) to write the letter for one posting from its job description and your CV, and to suggest a CV order. Summaries and requirement extraction still use the model of "Real model".

```powershell
pip install -e ".[api]"
$env:JOBWATCH_API_MODE = "on"
$env:JOBWATCH_ANTHROPIC_API_KEY = "<your key>"   # from the Claude Console
$env:JOBWATCH_API_MONTHLY_BUDGET_USD = "1"       # optional, default 1
python -m jobwatch_intake review --data data     # button on the review page
python -m jobwatch_intake tailor app-0123456789ab --data data
```

Set the key in your own shell or system settings. The app reads it from the environment only, not from `.env`, and does not write it to a file or a log. `JOBWATCH_ANTHROPIC_API_KEY` has its own name so that a key set for another tool is not used by accident.

**What is sent**, only when you press the button or run `tailor`: the job description (title, company, full text, and the skills read from it), the skills on your profile that the posting names, and the titles and text of your CV sections. Emails, phone numbers, and id numbers that match a pattern are masked first; **a name or address written inside a CV section is sent as it is**. The profile's name, location, languages, and years fields, your applications, your chat, and other files are not sent. Your CV is personal data, and once it leaves your computer Anthropic's terms apply to it.

**What comes back** is two or three paragraphs of prose, each sentence naming the CV lines it rests on, plus lists of line ids, section ids, and skill names. Code adds the greeting, the opening line with the title and company, and the closing. The paragraphs are used only if every sentence passes:

- each word is in the CV lines the sentence cites (or their section titles), or on a fixed list of connecting words that name no skill, duty, result, amount, or level
- each number is in those lines, and no years or language level is above your profile
- no known skill is named that is not on your profile
- no cited line says you lack something or want to learn it

If one sentence fails, none of the paragraphs is used. The letter then falls back to CV sentences and list items the model chose, copied word for word; the review page says which version you have and why. With no key or API mode off, the letter is the one code assembles. A reply that names a line or section your CV does not have, or a skill that is not both on your profile and in the posting, is refused whole.

The check is on words, not meaning: words from your CV can still be put together into something untrue ("I built" from a line about studying), so read every sentence. The check is also strict, so an honest sentence with another word than your CV's is rejected too.

**Mark as submitted** still checks the code-made letter, not your edited text. The stored result (`<data>/tailored/`: ids, skill names, and the paragraphs) is not used after the posting or CV changes.

**Cost.** Price used: $0.10 per million input tokens and $0.50 per million output tokens (prompts up to 100,000 tokens; [pricing](https://platform.claude.com/docs/en/about-claude/pricing), read 2027-01-02). A request is limited to 80,000 bytes and 8,000 output tokens, so one call costs at most about $0.013. Before a call, the most it could cost is added to this month's API spend (UTC); if that passes the cap, nothing is sent. `JOBWATCH_MONTHLY_BUDGET_USD`, when set, applies too. A call that gets no answer is counted at its maximum. The figures are estimates from token counts, not an invoice; set a spend limit in the Claude Console as well.

**Limits.** No real call has been made: tests use a fake model, so how often a real model passes the check is not known. Choosing lines can also mislead by leaving context out.

For another export (for example the CV), `application/tailor.py` has `LoadTailored.execute(application_id)`, which returns the letter and the ordered CV sections with or without API mode, and `adapters/outbound/pdf_document.py` has `render_one_page`.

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

`fetch-mail` reads job-alert emails, splits them into postings, and saves them to `<data>/jobs`. It reads **one Gmail label only**, never the whole mailbox.

Try it on the fictional messages first. No mail account is needed:

```powershell
python -m jobwatch_intake fetch-mail --eml examples/mail --data data/mail-demo
python -m jobwatch_intake fetch-mail --eml examples/mail-digest --data data/mail-demo
python -m jobwatch_intake mail-stats --data data/mail-demo
```

### Your own Gmail

1. In Gmail, create a label (the default name is `jobwatch`) and a filter that puts your job alerts under it. Keep "Show in IMAP" on for the label.
2. Create an app password for your Google account (it needs 2-step verification).
3. Set the variables yourself. `Read-Host` keeps the password out of your shell history. Windows stores user environment variables unencrypted.

```powershell
[Environment]::SetEnvironmentVariable('JOBWATCH_IMAP_USER', (Read-Host 'Gmail address'), 'User')
[Environment]::SetEnvironmentVariable('JOBWATCH_IMAP_PASSWORD', (Read-Host 'App password'), 'User')
```

Open a new terminal afterwards. A `.env` file in the directory you run from (git ignores it) works too; environment variables win over it.

| Name | Meaning |
|---|---|
| `JOBWATCH_IMAP_USER` | Mail address |
| `JOBWATCH_IMAP_PASSWORD` | App password |
| `JOBWATCH_IMAP_FOLDER` | The label. Default `jobwatch`. Plain ASCII names only; `INBOX` and `[Gmail]/...` are refused |
| `JOBWATCH_IMAP_HOST` | Optional, default `imap.gmail.com` |
| `JOBWATCH_IMAP_PORT` | Optional, default `993` (TLS, certificate checked) |

### Run by hand, and on a schedule

```powershell
python -m jobwatch_intake fetch-mail --dry-run    # report only, writes and counts nothing
python -m jobwatch_intake fetch-mail
.\scripts\fetch-mail.ps1                           # same, and appends to data\mail_fetch.log
.\scripts\register-mail-task.ps1 -EveryHours 6 -WhatIf   # preview
.\scripts\register-mail-task.ps1 -EveryHours 6           # register the Windows task
.\scripts\register-mail-task.ps1 -Remove
```

Nothing registers the task for you. It runs from the checkout you register it in, as your user, while you are signed in. If it does not see the variables, sign out and in once. `--since-days` (default 14) and `--limit` (default 50, the script uses 200) bound what is read.

**Read-only.** The label is opened with `EXAMINE` and messages are fetched with `BODY.PEEK`: nothing is marked as read, moved, or deleted, and nothing is sent. No link in an email is ever opened, so a site that blocks automated access is not scraped.

### What gets saved

**Nothing is invented.**

- **Full posting:** a title, a company, a recognizable language, and at least 150 characters that describe the job.
- **Summary posting** (`summary_only: true`): a title and a company, but no description. It keeps the location, salary, skills, and link the email shows. It is not enough to write a cover letter from. Paste the description to make it a full posting:

  ```powershell
  python -m jobwatch_intake complete-job job-0123456789ab description.txt
  ```

  The language is guessed from the pasted text; `--language fi|en|sv|vi` overrides it.
- **Draft:** anything else goes to `<data>/mail_incomplete/<job_id>.txt`, which says what is missing and how to save it. A missing location, link, or deadline does not block saving.

The publication date is left empty, because the email date is not it.

**Duplicates.** Tracking parameters are removed from links, so the same link gives the same `job_id` in the next email. A posting with the same company, title, and location as a saved one is skipped and reported; `--keep-look-alikes` saves it. A later email does not change a posting that is already saved.

**Counters.** `mail-stats` shows messages read, full postings saved, summary postings, drafts, and duplicates. Each message is counted once, however often a run reads it again; only a hash of it is kept, in `<data>/mail_stats.json`. A draft or summary you finish later stays in its first count. Two runs never overlap.

### Layouts

- **LinkedIn, ITviec, TopCV digests:** many jobs in one email, recognized by the address of each job link. All become summary postings. A link that goes through a tracking redirect is not recognized.
- labelled lines (`Title:`, `Company:`, `Location:`, `Apply by:` or their Finnish forms), one block per `Title:`
- one paragraph per job: the title, then `Company · Location`, then the description, with exactly one link

The layouts have been tested on fictional messages only, **not on real alerts from any job board**. Run `--dry-run` first and compare with the email. In the last layout a greeting written in the same paragraph as the first job would be taken as its title.

### Endpoints

The review server (`review`, `demo`) also serves these. The two writes take a form with the screen's `csrf_token`.

| Endpoint | Does |
|---|---|
| `GET /mail/stats` | Totals, last run, and the summary postings waiting for a description |
| `POST /mail/fetch` | Run a fetch now (409 while another one runs) |
| `POST /jobs/{job_id}/description` | Fields `description` and optional `language` |

## Text written by strangers

[docs/THREAT_MODEL.md](THREAT_MODEL.md) lists what is protected, how data gets in, where trust ends, and what is still open.

```powershell
python -m jobwatch_intake eval injection
python -m jobwatch_intake eval injection --real-llm   # needs the model, see "Real model"
```

`eval injection` puts attacks from `examples/eval/injection.json` into a fake posting and runs them through the real chat turn over the real MCP server. The numbers are in [RESULTS.md](RESULTS.md#red-team).

Also in this part: a write tool that a server wrongly marks read-only still waits; hidden characters are written out in the Confirm box and in the saved draft on the review page; pages with private text are sent with `Cache-Control: no-store`; two servers on one machine use two cookie names; and emails, phone numbers, Finnish identity codes, IBANs, some token and password shapes, credentials and queries in links, and home directory names are masked in log records. **Names and addresses in plain words are not masked.** There is still no login.

## Guardrail on made-up skills

Code checks two places, with no model:

- **Draft text.** `jobwatch_save_draft` refuses a text that names a known skill your profile does not list, and says which. This covers the chat and every other caller of the tool. A sentence that says you lack a skill or want to learn it ("I have not used Azure") passes. To save a true claim, add the skill to `profile.json`.
- **Extracted requirements.** When a review is prepared, a skill the posting does not name is left out of the score, the letter, and the suggestions, and the review shows a warning with its name.

It compares words, so it is narrow. The draft check knows only the list in `domain/skill_guard.py`: another skill, a skill described in other words, a look-alike letter, or spaced letters pass. It does not check years, levels, job titles, or degrees, and it does not check what the chat model *says*. The extraction check also drops a skill the posting writes differently from the model ("k8s" and "kubernetes"), and it keeps words that a stranger wrote into the posting.

## Cost, cache, retries, and restarts

Everything here was tested with fake data, a scripted model or a stub server, and temporary PostgreSQL clusters. **No real model, Redis, or real bill has been used.**

#### One posting, read once

The summary and requirement requests are built from the posting alone, never from a profile. An accepted reply is stored in `llm_cache/` under a hash of the whole request (step, model, every message), and the next person with the same posting gets it without a model call. A stored reply goes through the same checks as a new one, and the score, the letter, and the suggestions are still made from your own profile.

| Variable | Meaning |
|---|---|
| `JOBWATCH_SHARED_DIR` | Directory of the cache and the usage ledger. Default: your `--data` directory, so **nothing is shared until you set it** |
| `JOBWATCH_USER_ID` | Who you are in the ledger, `user-...`. Default `user-local` |
| `JOBWATCH_LLM_CACHE=off` | Ask the model again |

Limits: whoever can write the shared directory can plant a reply or edit the ledger, so share it only with people you trust. A person who has the same posting can tell from the speed or the ledger that somebody read it before. There is still no login: the user id is whatever the variable says.

#### Small and large model

Set `JOBWATCH_LLM_SMALL_MODEL` (and, for another server, `JOBWATCH_LLM_SMALL_BASE_URL`) to use two models with `--real-llm`, `prepare`, and the worker. Summaries go to the small one. Requirements go to the small one only for an English posting of at most 2500 characters; these are first guesses. A small reply that cannot be parsed moves on to the large model. The chat uses the large model.

```powershell
python -m jobwatch_intake eval routing --labels data/labels --jobs data/jobs --real-llm
python -m jobwatch_intake eval routing --labels data/labels --jobs data/jobs --small <run>/predictions --large <run>/predictions
```

It prints accuracy per field for the small model, the large model, and the routed mix, and how many postings the router sends to the large one. `--fake` only checks the command. **No quality comparison has been made.** The command compares extraction only: **the quality of a small model's summaries is not measured by anything**.

#### Cost and monthly budget

Every model call of the review pipeline, the chat, and `ask` adds a line of numbers to `usage.jsonl`. Cost is tokens times your prices; when a server sends no token counts they are estimated as one token per four characters. Eval commands are not counted.

| Variable | Meaning |
|---|---|
| `JOBWATCH_LLM_PRICE_IN_PER_MTOK`, `..._OUT_PER_MTOK` | US dollars per million tokens |
| `JOBWATCH_LLM_SMALL_PRICE_IN_PER_MTOK`, `..._OUT_PER_MTOK` | The same for the small model. Default: the prices above |
| `JOBWATCH_MONTHLY_BUDGET_USD` | Limit for one user and one UTC month. Unset: no limit |

At the limit no model is called; stored replies still work. With a limit set and no price for a real model, the call is refused. The check happens before a call and the cost is known after it, so the last call can end over the limit. With a limit set, the calls of one user run one at a time, also across processes on one machine, so parallel calls do not add to that; a call that waits over 120 seconds for its turn is not made. This stops accidents; it is not a security boundary.

`/usage` on the review server shows your calls, cache hits, tokens, cost, budget left, and the p95 time of chat turns this month. `python -m jobwatch_intake usage --data data` prints the same for every user in the ledger. A chat turn ends when a write starts waiting, so your thinking time is not in the p95.

#### Queue with retries

```powershell
pip install -e ".[queue]"
$env:JOBWATCH_CELERY_BROKER = "filesystem://"
$env:JOBWATCH_CELERY_FOLDER = "data/queue"
python -m jobwatch_intake enqueue job-0123456789ab --data data
python -m jobwatch_intake worker --data data
```

The worker prepares reviews with the configured model. When the server does not answer (timeout, 408, 429, 5xx) the task is tried again after 10, 30, and 90 seconds; a refused request or an unusable reply is not. A message holds only the posting id. The broker has no default. The `filesystem://` broker is for trying on one computer: **a retry that is waiting can be lost if the worker is killed**. A Redis broker needs Redis and the `redis` package and has not been tried.

#### Drafts waiting for Confirm survive a restart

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

## See, export, and delete your data

Open `/data` while `demo` or `review` runs, or use the commands (stop the app first):

```powershell
python -m jobwatch_intake export-data --data data --out my-data.zip
python -m jobwatch_intake delete-data --data data                   # lists, deletes nothing
python -m jobwatch_intake delete-data --data data --confirm DELETE
```

Only files this app is known to use are touched, and only your own lines of a shared usage ledger; anything else stays and is named. Deleting cannot be undone. With `--checkpoint`, stored chat is included. Not reached: the files you imported from, `.env`, a database filled by `sql-load`, backups, and what a model server already received. There is still no login, so any program on your computer can do the same.

## Value measures

```powershell
python -m jobwatch_intake value --data data
```

Minutes per application, applications per week, and interview rate from your own records, with "no data" where there is none. **No real numbers exist yet**: [docs/VALUE.md](VALUE.md).

## Draft notes, none reviewed by a lawyer

These are working notes. **None of them claims compliance.**

- [Privacy policy and proposed retention periods](PRIVACY_POLICY_DRAFT.md) (no period is enforced by code)
- [Data protection impact assessment for CV data](DPIA_DRAFT.md)
- [AI Act classification argument](AI_ACT_CLASSIFICATION_DRAFT.md); the chat page says you are not talking to a person
- [Source rules for a future `open` mode](SOURCE_RULES.md) (not built)
- [Pricing hypotheses](PRICING_HYPOTHESIS.md) (untested)

## Draft format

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

`labels check` names every bad label file, and `labels next` shows one unlabeled posting and writes its empty label. `eval` scores one of three sources against the labels: a fake extractor, a directory of prediction files, or the model extractor run over saved postings. The extractor never gets a label. Rules: [docs/EVAL_RULES.md](EVAL_RULES.md).

### Measuring extraction and matching

```powershell
python -m jobwatch_intake eval errors <run folder> --jobs data/jobs --text
python -m jobwatch_intake eval compare <before folder> <after folder>
python -m jobwatch_intake fit-labels new
python -m jobwatch_intake match --fit data/fit_labels.csv --predictions <run folder>/predictions
python -m jobwatch_intake eval review <run folder> --match <file.match.json>
```

Each eval run of real predictions is saved to `data/eval_runs`, with its wrong cells sorted into kinds of error. `match` reports precision@10 of the fit score against your own yes or no answers. `--prompt-file` tries other extraction instructions. Details: [docs/EVAL_RULES.md](EVAL_RULES.md), sections 10 to 13. The results table, still empty because nothing has been labeled, is [docs/EVAL_REPORT_v0.2.md](EVAL_REPORT_v0.2.md).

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
