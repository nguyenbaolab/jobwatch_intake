# Privacy policy (DRAFT, not reviewed by a lawyer)

This is a working draft. It is not legal advice and does not state that Jobwatch complies with the GDPR or any other law. It describes the local app as the code is today.

## Who is responsible

Today one person runs Jobwatch on their own computer for their own job search. The authors of the code receive nothing: the app has no server of theirs and sends them no data. If someone runs it for other people, that operator is responsible for their data, must fill in their name and contact here, and needs a legal basis and this notice before the first user. **Operator and contact: not set.**

## What is stored, and why

| Data | Where | Why |
|---|---|---|
| CV and profile | `<data>/profile.json` | Score postings, assemble letters and suggestions |
| Saved postings, unfinished mail postings, your notes | `<data>/jobs`, `mail_incomplete`, `notes` | The jobs you look at |
| Applications, reviews, drafts, audit log | `<data>/applications`, `reviews`, `drafts`, `audit.jsonl` | Track what you applied for, and what changed it |
| Your fit answers and matching results | `<data>/fit_labels.csv`, `eval_runs` | Measure the score |
| Chat timing and model usage | `<data>/chat_log.jsonl`, `usage.jsonl` | Cost and speed. Numbers and names, no message text |
| Chat text, with `--checkpoint` | PostgreSQL `chat_checkpoints` | Keep a conversation across a restart |
| API mode results (ids, skill names, and the paragraphs Claude wrote, which repeat CV words) | `<data>/tailored` | Show the tailored letter again |
| Cached model replies about postings | `llm_cache/` | Not ask twice. Made without anyone's profile |

Files are plain text on the disk. There is no encryption of ours and no login.

## Who else receives it

- **A model server**, only with a real model configured. It gets posting text, and in the chat what you type and the tool results. Your profile is not offered to the chat model unless you pass `--share-profile`. If the server is on another machine, that data leaves your computer under that provider's terms.
- **Anthropic**, only with API mode on, and only when you ask for one application: the job description (title, company, text, skills), the skills on your profile that the posting names, and the titles and text of your CV sections. Emails, phone numbers, and id numbers matching a pattern are masked; a name or address inside a section is sent. The data leaves your computer under Anthropic's terms. The provider bills your own key. A letter you export as PDF is made on your computer and is not stored by the app.
- **Your mail provider**, which the app reads in read-only mode when you run `fetch-mail`.
- **A PostgreSQL server you configure**, for `--checkpoint` and `sql-load`.

Nothing is sent to employers. Nothing is sold. There is no analytics or advertising.

## Your choices

- **See and take a copy:** the `/data` page, or `export-data --data <dir> --out <file.zip>`.
- **Delete:** the `/data` page, or `delete-data --data <dir> --confirm DELETE`. It needs the typed word, removes only the files listed above and your own lines in a shared usage ledger, and names what it left.
- **Correct:** edit `profile.json`, or import the CV again with `--force`.

Export and delete do not reach: the CV file or pages you imported from, `.env`, a database filled by `sql-load`, stored chat when the app runs without `--checkpoint`, eval folders other than matching results, backups, and whatever a model server or Anthropic already received.

## How long it is kept (proposed, not enforced)

**No code deletes anything on a timer today.** Data stays until you delete it. These are the periods proposed for an operated service; none has been checked with a lawyer.

| Data | Proposed period |
|---|---|
| CV and profile | Until you delete it, or 12 months without use |
| Postings without an application | 6 months after the deadline or the capture date |
| Applications, reviews, drafts, audit log | 24 months after the last change |
| Stored chat | 30 days after the last message |
| Chat timing log | 6 months |
| Usage ledger | 13 months |
| Cached replies | 6 months |
| After a delete request, copies in backups | Gone within 30 days |

## Questions and complaints

With an operator: their contact above, and the data protection authority of your country.
