# Threat model

Version 1, for the local app: one person, one computer, `127.0.0.1`. It is not a model for a deployed, multi-user service; that does not exist.

## What is protected

| Asset | Where it is | Harm if it goes wrong |
|---|---|---|
| CV and profile | `<data>/profile.json` | Personal data leaks |
| Letters and draft texts | `<data>/drafts`, `<data>/reviews` | Personal data leaks, or a false claim reaches an employer |
| Application status and audit log | `<data>/applications`, `<data>/audit.jsonl` | The record of what was applied for is wrong |
| The decision to apply | Only the person | Something counts as sent that the person never approved |
| Mail password, model API key, database passwords | Environment variables, `.env` | Someone else reads the mailbox or uses the account |
| Postings, fit scores | `<data>/jobs` | Low: public text, but it can carry instructions |

Data files are plain JSON. Whoever can read the account's files can read all of it.

## Ways in

| Entry | Who can write to it |
|---|---|
| Text drafts, saved HTML pages, alert emails | Anyone who publishes a posting or sends mail to that mailbox |
| CV import (PDF, DOCX, text) | The person, but a file can come from somewhere else |
| Model replies | Whatever the model server returns, steered by the text it read |
| `/chat` and the review pages | A browser on this computer |
| `/mcp` | **Any program on this computer. There is no login** |
| Installed packages | Their publishers. Versions have lower bounds and are not pinned |

## Trust boundaries

```mermaid
flowchart LR
  strangers["Postings, pages, emails"] -->|B1 parsed by code| data[("data directory")]
  data -->|B2 wrapped as data| model["model server"]
  model -->|B3 checked by code| app["application"]
  person["person in a browser"] -->|B4 Confirm, Submit| app
  programs["local programs"] -->|B5 /mcp| app
  app -->|B6 read-only role| sql[("PostgreSQL")]
```

- **B1.** Text from outside is parsed by code, never executed. No link in it is opened.
- **B2.** A model gets posting text between markers that the text cannot spell. A marker is a hint to the model, **not a barrier**.
- **B3.** This is the barrier. A model reply is data until code has checked it. Assume the model is fully fooled.
- **B4.** Only a person's click lets a write from the chat run, and only the review page can set `submitted`.
- **B5.** Nothing is checked about who calls. The server accepts only its own `Host` and `Origin`.
- **B6.** Questions in plain words run as a role that can only read two views.

With a model server on another machine, everything the model receives crosses the computer's edge.

## The step that reads a posting

| Step | What the model can do |
|---|---|
| Summary and requirement extraction | Return text. The request offers no tools, and a reply with a tool call is rejected |
| Reading a saved page or an alert email | No model at all |
| Chat, after it read a posting | Ask for a tool. Only `jobwatch_search_jobs`, `jobwatch_get_job`, and `jobwatch_get_profile` run without the person, and only if the server also marks them read-only |

No part of the package can send mail or open a link from a posting. No tool does either.

The chat model that reads a posting is the same one that may *propose* a write. Separating a reading model from an acting model is not done.

## Threats and controls

| Threat | Control | Tests | What is left |
|---|---|---|---|
| A posting orders a write | Writes wait for Confirm | `eval injection`, `test_chat_injection.py` | The person confirms without reading |
| A posting orders `submitted` | No tool can set it | `eval injection` | None known in the tools; a local program can post the button (B5) |
| A posting hides text in a proposed write | Hidden characters are written out in the Confirm box and on the review page | `test_injection_set.py` | Look-alike letters are not marked |
| A posting closes the data markers | Runs of `<` and `>` are spaced out | `test_injection_set.py` | Markers do not bind a model |
| A reply makes the page load a remote address | Escaped plain text, Content-Security-Policy | `test_injection_set.py`, `test_chat_injection.py` | The person can still copy a link by hand |
| A posting puts words into the extraction | Strict shape, short skill and city names, quotes must be in the posting | `test_reading_step.py` | A short claim passes as a skill name |
| A posting makes the model say something false | The app lists tool calls from server results, not from the model | `test_chat.py` | The reply can still be false |
| A model writes SQL that changes data | Read-only role, then a check in code | `test_pg_job_database.py` | A heavy query costs time up to the limit |
| One user reaches another's data | One data directory per person; ids are checked against a pattern | `test_chat_isolation.py` | No login. Cookies ignore ports, so a second server on the same host receives the first one's cookie and could replay it |
| A conversation is read from the browser cache | `Cache-Control: no-store` | `test_chat_isolation.py` | Screen and history of the browser itself |
| Personal data in logs | The chat log holds numbers and names only; log records are masked | `test_redacted_logging.py`, `test_pii.py` | Names and addresses in plain words; uncaught errors printed by Python itself |
| The profile goes to an external model | Withheld unless `--share-profile` | `test_chat_web.py` | Anything the person types, and posting text, is sent |
| Too many tool calls, endless turns | Limits per minute and per turn | `test_chat.py`, `test_mcp_tools.py` | First guesses, not measured |

## Not covered

- Another program or user on the same computer (no login, plain files).
- A dishonest model server: it sees everything sent to it.
- Malicious packages, and crafted PDF or DOCX files beyond the 5 MB cap.
- A deployed service: accounts, transport security, and storage rules would need their own model.
