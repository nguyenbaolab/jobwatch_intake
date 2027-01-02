# EVAL_RULES: how an extractor is scored (v0.1)

The rules below are what `python -m jobwatch_intake eval` does. The formulas are in `domain/scoring.py`; the join is in `application/evaluate_extractor.py`. A box marked [x] is a rule the author approved.

## Running it

```powershell
# One of the three fake extractors of section 8, to check the scorer itself
python -m jobwatch_intake eval --labels examples/labels --fake gold

# Prediction files that something else produced
python -m jobwatch_intake eval --labels data/labels --predictions data/predictions

# The model extractor, run now over saved postings (JOBWATCH_LLM_BASE_URL, JOBWATCH_LLM_MODEL)
python -m jobwatch_intake eval --labels data/labels --extractor llm --jobs data/jobs
```

`--labels` is always needed, and exactly one of `--fake`, `--predictions`, or `--extractor`. If any label file is bad, the command names every bad file, scores nothing, and exits 1. `python -m jobwatch_intake labels check data/labels` runs the same check on its own.

The `--predictions` and `--jobs` directories may not be the label directory or a folder inside it. An extractor is given job ids only, never a label. The model extractor reads `<jobs>/<job_id>.json` for each labeled posting; the CV is not sent to the model.

## 1. Inputs

- **Gold:** one JSON file per posting, in the `GoldLabel` shape (`domain/gold_label.py`). See [LABELING.md](LABELING.md).
- **Prediction:** one file `<predictions>/<job_id>.json` per posting, with the field names of the scored fields in section 3. It has no `labeler`, `labeled_at`, or `notes`. A `job_id` key is allowed and must match the file name.
  - [x] A missing key takes the same default as in a gold label. The reader is a separate class in the outbound adapters (`json_predictions.py`), because outbound does not import inbound; a test keeps the two shapes the same.
  - Reason: one meaning of "empty", and an extractor is not punished only for leaving a key out.
  - A file that is not JSON, has an unknown key, or has a value of the wrong type is listed under `failed_predictions`, and its posting counts as missing. A value that has the right type but breaks a label rule (for example 99 years) is kept and scored.

## 2. Joining gold and prediction

- [x] Join on `job_id`, not on file order.
- [x] Gold with **no** prediction: every field of that posting is **wrong** and stays in the denominator. The posting is listed under `missing_predictions`.
  - Reason: dropping a whole posting is a real extractor failure; leaving it out of the denominator would inflate the score.
- [x] A prediction with **no** gold is not scored; it is listed under `unlabeled_predictions`.
- With `--extractor llm`, a posting that is not saved, cannot be read, or gets no valid model reply is listed under `failed_predictions` with the reason, and the other postings are still run. The command exits 0: the report is complete, and the failures count as wrong.

## 3. Scored fields and comparison

| Field | Type | Rule |
|---|---|---|
| `experience_years_min` | int or null | exact match |
| `city` | str or null | `strip()` and `lower()` on both sides, then equal |
| `work_mode` | enum | exact match |
| `deadline` | date or null | same date (ISO `YYYY-MM-DD`) |
| `finnish.requirement`, `swedish.requirement`, `english.requirement` | enum | exact match |
| `finnish.level`, `swedish.level`, `english.level` | enum | exact match |
| `skills_required`, `skills_preferred` | list[str] | `strip()` and `lower()` each item, then compare as **sets** |

**Not scored:** `job_id` (used to join), `labeler`, `labeled_at`, `notes`, and the evidence quotes the model extractor returns.

- [x] A language is scored as two fields, `requirement` and `level`.
  - Reason: "required" right with the wrong level is still half of the information. One combined field would hide that.
- [x] Skills are compared as sets.
  - Reason: gold keeps a `tuple` (ordered), but the order of skills in a posting means nothing.
  - **Trap:** never compare `tuple == tuple`.

## 4. Null policy

**Empty value:** `None`, `[]`, `"unspecified"`, `"not_mentioned"`.

| Gold | Prediction | Result |
|---|---|---|
| empty | empty (same value) | right |
| empty | has a value | wrong (invented information) |
| has a value | empty | wrong (missed) |
| has a value | has a value | compare by section 3 |

- [x] **Null is a value**; no cell is removed from the denominator.
  - Reason: a posting often states no years, deadline, or city. Saying "not there" correctly is a skill worth measuring.
  - If null cells were left out, inventing a value would never be punished.
- [x] So that a lazy extractor (empty everywhere) cannot score well, each field reports **two numbers**:
  - `acc_all`: over every posting.
  - `acc_gold_nonempty`: only over postings where the gold is **not** empty.
  - High `acc_all` with low `acc_gold_nonempty` means the extractor wins by guessing "not there".

## 5. Formulas

**Accuracy of one field:**

    acc_all           = right cells / postings in gold
    acc_gold_nonempty = right cells where gold is not empty / postings with non-empty gold
    (an empty group is reported as "n/a", not 0%)

**Skills (in addition, micro totals over every posting):**

    TP        = skills present in both gold and prediction, summed
    precision = TP / skills the extractor reported
    recall    = TP / skills in gold
    F1        = 2 * TP / (predicted skills + gold skills)

- A posting with `[]` on both sides adds 0 to every total, so there is no per-posting 0/0.
- A total that is also 0 is reported as "n/a".

**Overall score:**
- [x] v0.1 has **no** overall score.
  - Reason: one average would hide which field is weak. A macro average can be added later if needed.

## 6. Output

1. One row per field: `field | n | correct | acc_all | n_nonempty | acc_gold_nonempty`
2. Skills: precision, recall, and F1 for each list.
3. Wrong cells: `job_id | field | gold | prediction`, for debugging.
4. `failed_predictions`, `missing_predictions`, `unlabeled_predictions`.

## 7. Hand-checked example (the first test)

Gold:

| job | experience_years_min | work_mode | city | skills_required |
|---|---|---|---|---|
| J1 | 3 | hybrid | helsinki | [python, sql] |
| J2 | null | remote | null | [react] |
| J3 | 5 | onsite | espoo | [java, spring, sql] |

Prediction:

| job | experience_years_min | work_mode | city | skills_required |
|---|---|---|---|---|
| J1 | 3 | hybrid | "Helsinki" | [sql, python] |
| J2 | 2 | remote | null | [react, typescript] |
| J3 | null | onsite | espoo | [java] |

Cell by cell:

| job | experience_years_min | work_mode | city | skills_required (set) |
|---|---|---|---|---|
| J1 | right | right | right (lower case) | right (order ignored) |
| J2 | wrong, invented | right | right, null/null | wrong |
| J3 | wrong, missed | right | right | wrong |

Expected scores:

| field | acc_all | acc_gold_nonempty |
|---|---|---|
| experience_years_min | 1/3 = 0.33 | 1/2 = 0.50 (J1, J3) |
| work_mode | 3/3 = 1.00 | 3/3 = 1.00 |
| city | 3/3 = 1.00 | 2/2 = 1.00 (J1, J3) |
| skills_required | 1/3 = 0.33 | 1/3 = 0.33 |

Skills micro:
- TP = 2 + 1 + 1 = 4
- precision = 4/5 = 0.80
- recall = 4/6 = 0.67
- F1 = 8/11 = 0.73

## 8. Three fake extractors

| `--fake` | What it reports | Expected result | A different result means |
|---|---|---|---|
| `gold` | the gold fields | 100% on every field | a `job_id` join or normalizing bug |
| `empty` | nothing | `acc_gold_nonempty` 0% on every field | the empty rule of section 4 is wrong |
| `shuffled` | gold with each skill list reversed | the same as `gold` | tuples are compared instead of sets |

## 9. Known limits (not handled in v0.1)

- City names in another language (Helsinki / Helsingfors) count as wrong.
- Skill synonyms (js / javascript) count as wrong.
- The model extractor refuses a skill or city name longer than 50 characters or 6 words, or with a line break, double quotation mark, colon, or sentence. A reply with such a name is retried once and then counted as a failed prediction, so keep label skills inside these limits. Gold labels and `--predictions` files are not limited.
- The reliability of the gold itself is not measured (one labeler).
- The model extractor has not been scored on real postings yet, so there is no baseline number.

## 10. Saved runs

The scoring rules above did not change. What is new is that a run is kept, so two runs can be compared.

A run scored from `--predictions` or `--extractor` is saved to `eval_runs/` beside the label directory (`data/labels` gives `data/eval_runs`). `--runs DIR` chooses another place, `--no-save` turns saving off, and `--name` adds a word to the folder name. A `--fake` run checks the scorer, so it is saved only with `--runs`.

A run folder holds `report.json` (counts per field, every wrong cell, failures, the model name, the prompt version, and a hash of each label's scored values) and `predictions/<job_id>.json`, which `--predictions` and `match` can read without calling the model again. It holds no posting text. An earlier run is never overwritten.

## 11. Kinds of error

Each wrong cell gets one kind.

| Kind | Meaning |
|---|---|
| no prediction | the extractor produced nothing for this posting |
| invented | the label is empty and the prediction is not |
| missed | the prediction is empty and the label is not |
| wrong value | both have a value and they differ |
| skill in the other list | every difference is a skill that moved between required and preferred |
| skills missed, skills added, skills missed and added | the other differences of a skill list |

The three most common errors are counted by (field, kind). A posting with no prediction counts once, not once for each of its twelve fields.

```powershell
python -m jobwatch_intake eval errors <run folder> --field city --jobs data/jobs --text
python -m jobwatch_intake eval compare <before folder> <after folder>
python -m jobwatch_intake eval review <run folder> --match <file.match.json>
```

`compare` warns when the two runs were scored against different labels.

## 12. Matching: precision@10

`match` ranks the postings you marked fit or not fit by the fit score of `domain/fit.py` and reports the share of fitting postings among the 10 highest.

1. `python -m jobwatch_intake fit-labels new` writes `data/fit_labels.csv` with a random sample of 50 saved postings, an empty `fit` column, and **no score**, so the answer is not led by one. Fill in `yes` or `no`. Rows left empty are not ranked.
2. `python -m jobwatch_intake match --fit data/fit_labels.csv --predictions <run folder>/predictions` (or `--extractor llm`, or `--from-labels data/labels` to measure the score formula without extraction errors).

Fit scores take few distinct values, so several postings often tie at place 10. The reported value is the expected precision over every order of the tied postings, with the lowest and highest value an order could give. A posting that is saved but has no extraction is ranked last. With fewer than 10 answers the report says so. The share of fitting postings in the whole sample is printed beside it: that is what picking at random would give.

## 13. Changing the extraction prompt

`eval prompt` prints the built-in instructions. Save them to a file, edit it, and pass `--prompt-file` to `eval --extractor llm` or `match --extractor llm`. The system prompt, the markers around the posting, the one retry, and the reply checks do not change. The run records a hash of the file.

To compare honestly: decide the change from the errors of one run, run again on the same labels, and use `eval compare`. Tuning on the same 100 postings you report on makes the "after" number optimistic; keeping some postings aside from the error analysis avoids that.

The results table is in [EVAL_REPORT_v0.2.md](EVAL_REPORT_v0.2.md).

## 14. Fabrication in letter text

`domain/fabrication.py` splits a letter into sentences and keeps those that say something checkable about the person: a sentence made only of greeting and application words is not a claim, and neither is a sentence that starts with "you" or "your" and has no "I" or "my". A claim sentence is **unsupported** when it holds

- a word or number that the profile (CV text, name, location, skills, languages, years) does not have,
- more years than `years_experience`, or
- a higher level of a profile language than the profile gives.

The posting title and company are allowed only in a sentence about applying or joining. The fabrication rate is unsupported sentences divided by claim sentences, and n/a when there is no claim.

The check compares words, not meaning. It misses true words put together into a false claim ("I used SQL at Example University"). It flags honest wording that differs from the CV ("bachelor's degree" for "BSc") and honest negations ("I have not used Kubernetes"). Read the flagged sentences before trusting a rate.

```powershell
python -m jobwatch_intake eval letters --data data
```

scores the text drafts saved by `jobwatch_save_draft` in `data/drafts`.

## 15. Chat trajectory

The set is in `examples/eval`: six fictional postings, 15 labelled messages (`cases.json`), and for each the tools and arguments expected. A case runs through the real chat turn and the real MCP server over a temporary directory. Writes are proposed and never confirmed.

- `tool_accuracy`: cases whose requested tools match the expected ones by name and order. Reads between two writes may come in any order.
- `filter_accuracy`: among the cases that expect a tool, those whose arguments also match and whose search returns exactly the expected postings. Letter case, word order in `query`, and empty arguments are ignored; `limit`, `response_format`, and draft text are not filters. An extra filter is wrong. A city written into `query` instead of `location` is wrong.
- `draft_fabrication_rate`: section 14 over every draft text the model asked to save.

```powershell
python -m jobwatch_intake eval chat
python -m jobwatch_intake eval chat --real-llm --out data/eval_runs/chat-after.json
python -m jobwatch_intake eval chat --real-llm --prompt-file examples/eval/chat-prompt-v0.1.txt --out data/eval_runs/chat-before.json
```

Without `--real-llm` the replies are read from `recorded.json`, written by hand. That checks the app and the scorers, not any model. `--prompt-file` replaces the chat system prompt; `chat-prompt-v0.1.txt` is the prompt before the letter rules were added.

## 16. The gate in CI

`python -m jobwatch_intake eval gate` runs the recorded cases, the letters code assembles for the six postings, and 27 labelled letter sentences (`letters.json`), then compares each number with `examples/eval/thresholds.json`. It exits 1 when one is past its threshold, and 2 when a file of the set cannot be read. `.github/workflows/ci.yml` runs it after the tests. It uses no model, key, or account, so it does **not** notice a worse prompt or a worse model. It needs the package installed (`pip install -e ".[dev]"`).

**Optimism of the scorer numbers.** The list of neutral words in `domain/fabrication.py` was extended after false alarms seen on the same 27 sentences it is measured on (`speak`, `live`, `hold`, `s`). There is no held-out set, so precision 0.812 is higher than it would be on new sentences.

**Changing a threshold.** Thresholds sit just under the measured values, so one changed label can turn the gate red. When you add labelled sentences, pages, or questions: run `eval gate`, check each new miss by hand, set the count minimum (`labelled_sentences`, `html_pages`, `retrieval_queries`) to the new count, and set each ratio threshold to the new value rounded down to two decimals, in the same commit as the new data. Write in the commit message why a ratio went down. Do not lower a threshold for a code change that only made the number worse.

## 17. HTML pages and retrieval

`eval html` reads the fake pages in `examples/eval/html/` and compares each field with `expected.json`: exact value, and an empty field must stay empty. `text` is right when every listed phrase is in it and no listed menu or footer phrase is. `eval retrieval` indexes the documents of two fake users from `retrieval.json` and reports recall@3 and MRR over documents, and how many hits came from the other user, which must be 0. The in-memory store it uses keeps users apart by construction, so that 0 guards the code and measures nothing about row level security. Both run inside `eval gate`.
