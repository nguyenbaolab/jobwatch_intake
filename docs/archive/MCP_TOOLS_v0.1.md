# Week 1 · Day 4: reading note and a sketch of 5 MCP tools

Reading: Anthropic, *Writing effective tools for agents* (https://www.anthropic.com/research/writing-tools-for-agents)

Translated from Vietnamese. It is the design sketch made before the tools were written; the code is the authority.

---

## Part 1. Reading note

### Three main ideas

**1. A tool is a contract between a deterministic system and a non-deterministic agent.**
An ordinary function always gives the same result for the same input. An agent may call a tool, answer from what it already knows, or ask the user again, and sometimes it uses a tool wrongly. So tools have to be designed for agents, not just wrap an API the way one would for programmers.

**2. A few tools that do the right job beat many tools that wrap an API.**
- An agent has limited context. A `list_*` tool that returns the whole list wastes it. Prefer a `search_*` tool that returns only the relevant part.
- Merge steps that usually go together into one tool (for example one `schedule_event` instead of list, list, create).
- Each tool has a clear and separate purpose. Overlapping tools make the agent choose wrongly.
- Namespace by service or resource (for example `asana_search`, `jira_search`). Prefix or suffix gives different results by model, so choose with an eval.

**3. Return little but enough; describe a tool as you would to a new colleague.**
- Return names and file types instead of UUIDs or technical codes. Turning UUIDs into plain language reduces made-up retrievals.
- A `response_format` parameter with `concise` and `detailed` can help. Concise drops IDs needed only for follow-up calls (one measurement: about 72 against 206 tokens).
- Paginate, filter, and truncate with sensible defaults. When truncating, say how to narrow the query.
- An error message must say how to fix the problem, not return an error code or a traceback.
- Parameter names must not be ambiguous: `user_id` is better than `user`. Make clear the query formats and terms a newcomer would not know.

### The article's process for improving tools

1. Build a quick prototype and try it locally (a local MCP server).
2. Write evals from real, multi-step tasks. A weak task (one step, parameters already known) does not test a tool.
3. Every task has a checkable result. Avoid a verifier so strict that it rejects a right answer only for its format.
4. Run with a simple loop: one loop per task. Measure accuracy, time, number of tool calls, tokens, number of errors.
5. Read the raw transcripts, not only the agent's explanation. What the agent does not say can matter more than what it says.
6. Fix the tool descriptions, run again, and check on a held-out set so as not to overfit.

Reading the numbers: many repeated calls suggest adjusting pagination or token limits; many parameter errors mean the description or examples are unclear.

### Link to Jobwatch

| Idea from the article | Use here |
|---|---|
| Tool annotations declare which tools write or destroy data | Used to classify side effects in part 2 |
| Eval with real multi-step tasks, without forcing one path | Leads to the trajectory eval (A11 week 4, A12 week 5) |
| Errors with guidance, truncated results with a hint | Written into the spec of each tool |

---

## Part 2. Sketch of 5 MCP tools

The prefix `jobwatch_` avoids name clashes when an agent connects several MCP servers. No code yet; this sketch goes into spec v0.1 (built in Week 3).

### Summary

| # | Tool | Purpose | Side effect | Proposed annotation |
|---|---|---|---|---|
| 1 | `jobwatch_search_jobs` | Find postings by keyword, place, language | None (read only) | `readOnlyHint=true` |
| 2 | `jobwatch_get_job` | Details of one posting | None (read only) | `readOnlyHint=true` |
| 3 | `jobwatch_get_profile` | Profile of the signed-in user | None (read only, but holds PII) | `readOnlyHint=true` |
| 4 | `jobwatch_save_draft` | Save a letter or application draft, sent nowhere | Internal write, reversible | `readOnlyHint=false`, `destructiveHint=false`, `idempotentHint=true` |
| 5 | `jobwatch_update_application` | Change the status of an application | Writes status, needs an audit log | `readOnlyHint=false`, `destructiveHint=false`, `idempotentHint=true` |

### Each tool

**1. `jobwatch_search_jobs`**
- Parameters: `query` (string), `location` (optional), `language` (`fi` | `en`, optional), `limit` (default 10), `response_format` (`concise` | `detailed`, default `concise`).
- Returns (concise): a list of `job_id`, title, company, location, publication date. Not the full posting text.
- Truncation: with too many results, return the first `limit` and suggest narrowing with `location` or `language`.
- Why separate from `get_job`: a tool must not return a whole list of full texts; this saves context.

**2. `jobwatch_get_job`**
- Parameters: `job_id`, `response_format`.
- Returns: title, company, requirements, deadline, language, original link. Detailed adds the raw fields.
- Error on a wrong `job_id`: say it does not exist and suggest `jobwatch_search_jobs` to find a valid `job_id`.
- Security note: posting content is written by outsiders, so it is **untrusted data**, not instructions (preparation for Week 8).

**3. `jobwatch_get_profile`**
- Parameters: `sections` (optional list: skills, experience, education...), `response_format`.
- Returns: the profile of **the signed-in user**; no `user_id` from the agent is accepted (so the agent cannot read someone else's profile).
- Note: holds PII; isolation per user comes in Week 6 (RLS).

**4. `jobwatch_save_draft`**
- Parameters: `job_id`, `draft_text`, `idempotency_key`.
- Behaviour: create or update the application draft for that posting. **Nothing is sent out.** A repeat with the same `idempotency_key` creates no duplicate.
- Returns: `draft_id`, status, time saved.

**5. `jobwatch_update_application`**
- Parameters: `application_id`, `new_status` (`draft` | `submitted` | `interview` | `rejected` | `offer`), `idempotency_key`.
- Behaviour: change the application status and write an audit log (who, when, from which status to which).
- Rule: `submitted` only after the user confirmed (the "submitted" button). The user submits the real application by hand.
- Error on an invalid status: list the valid `new_status` values.

### By side effect

| Group | Tools | Rule |
|---|---|---|
| Read only | `search_jobs`, `get_job`, `get_profile` | The posting-reading step of Week 8 may open only this group |
| Internal write, reversible | `save_draft` | Needs an idempotency key |
| Status write, needs approval and audit | `update_application` | Needs an idempotency key, an audit log, and user confirmation for `submitted` |
| Sending out | (no tool) | The user submits by hand |

This matches the version checklist: every write tool has an idempotency key and an audit log.

---

### Template for a "do I understand the code" note

- What the runner does (one sentence):
- Which steps one posting goes through (label file → fake extractor → comparison → score):
- Why accuracy is computed per field:
- What the fake extractor is for, and what its score does and does not prove:
- What change would break it (name one concrete place):
