# Gold labels and the eval runner in Clean Architecture

Study note, Week 1, v0.1, Day 3. Read together with `docs/EVAL_RULES.md`.

Translated from Vietnamese. It describes the repository as it was on Day 3; later weeks changed it.

Convention used here:
- **Exists:** found in the repo (Day 3 survey report).
- **Proposed:** no code yet; file and class names are only suggestions.

---

## 1. What a gold label is

A gold label is **the answer a real person filled in** for one job posting.
It is the standard the extractor is scored against. We treat it as right, even though a labeler can sometimes be wrong.

| In an exam | In Jobwatch |
|---|---|
| The question sheet | The job posting |
| The answer key a teacher wrote | **Gold label** |
| A student's answers | **Prediction**: the output of the extractor (LLM) |
| The teacher marking | **Eval runner** |
| The score sheet | Accuracy report per field |

**Why it is needed:** only with gold can we *measure* how good the LLM is.
When the prompt or the model changes, we know from numbers, not from a feeling, whether the score went up or down.

---

## 2. One posting as an example

**Job posting (the question sheet):**

> Etsimme Python-kehittäjää Helsinkiin. Hybridityö. Vähintään 3 vuoden kokemus. Hyvä suomen kielen taito.

In English: Looking for a Python developer in Helsinki. Hybrid work. At least 3 years of experience. Good Finnish.

**Gold label:** the labeler reads the posting and fills in `labels/job-a1abfcca01d0.json`:

```json
{
  "job_id": "job-a1abfcca01d0",
  "labeler": "an",
  "labeled_at": "2026-11-26",
  "skills_required": ["python"],
  "experience_years_min": 3,
  "city": "helsinki",
  "work_mode": "hybrid",
  "finnish": {"requirement": "required", "level": "good"}
}
```

**Prediction:** the LLM reads the same posting and fills in the same fields:

```json
{
  "job_id": "job-a1abfcca01d0",
  "skills_required": ["Python"],
  "experience_years_min": 3,
  "city": "Helsinki",
  "work_mode": "onsite",
  "finnish": {"requirement": "required", "level": "fluent"}
}
```

**Scoring per field** (by the rules in `EVAL_RULES.md`):

| Field | Gold | Prediction | Result |
|---|---|---|---|
| `skills_required` | [python] | [Python] | ✓ (after `lower`, compared as sets) |
| `experience_years_min` | 3 | 3 | ✓ |
| `city` | helsinki | Helsinki | ✓ (after `strip` + `lower`) |
| `work_mode` | hybrid | onsite | ✗ |
| `finnish.requirement` | required | required | ✓ |
| `finnish.level` | good | fluent | ✗ |

One posting only gives right or wrong per cell. **The accuracy of a field** needs many postings: postings right in that field / all postings.

---

## 3. Where it goes in Clean Architecture

**Principle:** rules live inside, reading and writing files lives outside.
An inner layer does not know that JSON files or a CLI exist.
Dependencies point inwards only: adapters → application → domain.

| Layer | Role | Exists | Proposed (Day 4) |
|---|---|---|---|
| **domain** | What an answer looks like; the scoring rules. Pure logic, no I/O. | `domain/gold_label.py`: `GoldLabel`, rules for a valid answer (`_clean_skills`, the `not_mentioned` + `level` check) | `domain/scoring.py`: compare one field, the null policy, accuracy and precision/recall (sections 3–5 of `EVAL_RULES.md`). `Extraction`: `job_id` plus the scored fields; a bad prediction is not refused. |
| **application** | The scenario: take answers, take predictions, pair them, call the rules, return the scores | `application/ports.py`: only `JobRepository`, `Clock` | Use case `EvaluateExtractor` takes the `list[GoldLabel]` the CLI passes in. One port only: `PredictionSource`. |
| **adapters/outbound** | Where the use case calls out for predictions | no label reader for eval yet | A fake extractor implementing `PredictionSource`: takes gold, returns an identical `Extraction` in memory. `predictions/*.json` is not read yet. |
| **adapters/inbound** | The entrance for the user | `adapters/inbound/dto.py`: `GoldLabelFileDTO` turns JSON into `GoldLabel`; `adapters/inbound/cli.py`: the command that saves a posting | CLI `eval` reads `labels/`, uses `GoldLabelFileDTO`, checks that the `job_id` in the file name matches the JSON (stops if not), passes `list[GoldLabel]`, prints the scores. |
| **composition** | Puts the pieces together | exists for the save command | Connects `EvaluateExtractor` to the fake extractor. |

Why this changed (Day 4): the port `GoldLabelSource` was dropped. Gold is input the user gives through the CLI, so it belongs to inbound; a prediction is something the use case fetches from outside, so it belongs to outbound.

### Flow (proposed)

```
CLI eval                          (adapters/inbound)
  → read labels/*.json            (GoldLabelFileDTO; job_id in the name matches the JSON, else stop)
  → list[GoldLabel]
  → EvaluateExtractor             (application)
      → PredictionSource          (port)
          → fake extractor        (adapters/outbound, in memory)
      → pair by job_id
      → compare each cell, score  (domain/scoring.py)
  → print the scores              (adapters/inbound)
```

### Why the scoring rules live in domain

- **The rules are business meaning.** "Does null/null count as right" is a decision about measurement, not a technical matter.
- **Easy to test.** Pass in two Python objects and check the result, no files needed. The 3-posting example in section 7 of `EVAL_RULES.md` becomes a unit test of `scoring.py` directly.
- **A new data source does not touch the rules.** If predictions later come from an API or a database, only one more adapter is written.

---

## 4. What Day 3 and Day 4 do

| Day | Work | Result |
|---|---|---|
| 3 | Write the scoring rules (the design for `domain/scoring.py`) | `docs/EVAL_RULES.md` + this note |
| 4 | Code the "Proposed" parts of section 3; run with 3 fake extractors | The runner produces the hand-computed numbers of section 7 of `EVAL_RULES.md` |

---

## 5. Check yourself

You pass if you can answer without looking at the file:

1. How does a gold label differ from a prediction? Who makes each?
2. Why does a single posting not give an "accuracy"?
3. In which layer does the rule "null/null counts as right" live? Why not in the adapter that reads files?
4. To read predictions from an API instead of files, which layer must change, and which stays?
