# SPEC v0.1: Jobwatch business cards

Day 5. Sources: `docs/archive/BPMN_v0.1.html`, `docs/archive/MCP_TOOLS_v0.1.md`, `docs/EVAL_RULES.md`, `docs/ARCHITECTURE.md`.

Translated from Vietnamese. It is the plan as written for v0.1; statuses such as "not yet" describe that day, not the current code.

The BPMN was drawn on 2026-11-26. Steps 15 (compare each field) and 16 (report) on the diagram still say "planned / not certain". The code now exists: `domain/scoring.py` and the `eval` command. Step 14 (the LLM extractor) does not exist yet.

The test names below come from `pytest --collect-only`. A line marked `(not yet)` is a planned test with no test file.

## Cards

| Code | Name | Code status |
|---|---|---|
| JW-01 | Save one posting | Exists |
| JW-02 | Make gold labels and run eval | Partly exists |
| JW-03 | Extract requirements through a port | No LLM yet |
| JW-04 | Summarize a posting | Not yet |
| JW-05 | Fit score with reasons | Not yet |
| JW-06 | Draft a letter traceable to the CV | Not yet |
| JW-07 | Review screen | Not yet |
| JW-08 | "Submitted" button | Not yet |
| JW-09 | Five MCP tools | Not yet |
| JW-10 | Audit log | Not yet |
| JW-11 | Idempotency key for write tools | Not yet |

## Proposed order

JW-01 → JW-02 → JW-03 → JW-04 → JW-05 → JW-06 → JW-07 → JW-08.

JW-09 goes with JW-06 and JW-08: the read tools serve the screen, the write tools serve the draft and the application status. JW-10 and JW-11 go with the two write tools of JW-09. Saving postings and eval do not wait for MCP.

## Out of scope for v0.1

- Sending an application out. `docs/archive/MCP_TOOLS_v0.1.md` has no tool that sends a letter or applies on someone's behalf.
- A total score and fuzzy matching. `docs/EVAL_RULES.md` sections 5 and 9.
- A Postgres store. `docs/ARCHITECTURE.md` only says how to add one later.
- The five requirements of Article 14 of the EU AI Act. Filled in during Week 2, see JW-07.
- Trajectory eval, RLS, and treating postings as untrusted data. MCP writes in weeks 4, 5, 6, and 8.
- Choosing an LLM provider and calling a real model. JW-03 only leaves the port.

---

## JW-01: Save one posting

**Goal.** The user gives one draft file and gets one JSON file for that posting. The same URL does not create a second copy.

**Acceptance criteria.**

- The command is `python -m jobwatch_intake <draft> [--out] [--force] [--verbose]`.
- A draft with the wrong shape or breaking a rule writes no file, exit 1.
- A draft that cannot be read, exit 2.
- A second run without `--force` prints that it already exists, exit 0, and the old file is kept.
- With `--force` it is overwritten.
- The written file is complete JSON; no `.tmp` file is left.

**Tasks.**

- Read a `key: value` draft, drop `#` lines, keep a later `---` inside the text.
  Tests: `tests/adapters/test_draft_reader.py::test_comment_is_skipped_and_later_separator_stays_in_text`
- Refuse a draft with no `---`, a missing `:`, or not UTF-8.
  Tests: `tests/adapters/test_draft_reader.py::test_missing_separator`; `tests/adapters/test_draft_reader.py::test_header_line_without_colon`; `tests/adapters/test_draft_reader.py::test_not_utf8`; `tests/adapters/test_cli.py::test_missing_separator_exit_2`; `tests/adapters/test_cli.py::test_header_line_without_colon_exit_2`; `tests/adapters/test_cli.py::test_not_utf8_exit_2`; `tests/adapters/test_cli.py::test_missing_file_exit_2`
- Refuse an unknown field, a bad date, a bad language, a missing company, too short a text, a deadline before the publication date.
  Tests: `tests/adapters/test_dto.py::test_unknown_draft_field_is_rejected`; `tests/adapters/test_dto.py::test_iso_date_is_parsed_and_a_bad_date_is_rejected`; `tests/adapters/test_cli.py::test_unknown_header_key_exit_1`; `tests/adapters/test_cli.py::test_bad_language_exit_1`; `tests/adapters/test_cli.py::test_missing_company_exit_1`; `tests/adapters/test_cli.py::test_text_too_short_exit_1`; `tests/adapters/test_cli.py::test_deadline_before_published_exit_1`; `tests/domain/test_job_posting.py::test_reports_every_length_url_and_deadline_error`
- Make a stable `job_id` from the normalized URL. Without a URL, use company, title, and the start of the text.
  Tests: `tests/domain/test_job_posting.py::test_job_id_is_stable_and_url_normalized`; `tests/domain/test_job_posting.py::test_url_may_be_missing`; `tests/domain/test_job_posting.py::test_http_url_is_accepted`
- Write JSON atomically, keep Finnish letters, leave no temporary file.
  Tests: `tests/adapters/test_json_job_repository.py::test_save_keeps_finnish_letters_and_leaves_no_temp_file`; `tests/adapters/test_cli.py::test_no_temp_file_left_behind`; `tests/adapters/test_cli.py::test_finnish_letters_round_trip`; `tests/adapters/test_cli.py::test_valid_english_posting_is_saved`
- A second run does not overwrite unless `--force` is given.
  Tests: `tests/application/test_save_job.py::test_second_save_reports_exists_and_keeps_the_first_copy`; `tests/application/test_save_job.py::test_force_overwrites_the_stored_job`; `tests/adapters/test_cli.py::test_second_run_is_idempotent`; `tests/adapters/test_cli.py::test_same_url_new_text_keeps_id_and_needs_force`
- A posting that breaks a rule is not written.
  Tests: `tests/application/test_save_job.py::test_invalid_job_raises_and_does_not_save`; `tests/domain/test_job_posting.py::test_bad_id_is_rejected`
- The clock and the id are attached at save time.
  Tests: `tests/application/test_save_job.py::test_saves_a_new_job_with_the_fixed_clock`; `tests/adapters/test_cli.py::test_verbose_logs_the_three_steps`
- Manual work: add real drafts until there are about 45 `data/jobs/*.json` files.
  Tests: no machine test; check by counting data/jobs/*.json files

**Depends on.** Nothing.

**Side effects.** Reads the draft file. Writes `data/jobs/<job_id>.json`. That folder is in `.gitignore`.

**Reviewer.** None. The machine checks the draft. A person only writes the file.

## JW-02: Make gold labels and run eval

**Goal.** A person fills in the answers for each posting. The runner compares predictions with the answers and prints a score per field, to show where the extractor is wrong.

**Exists.**

- Label rules: `domain/gold_label.py`. File shape: `GoldLabelFileDTO`.
- Scoring rules: `docs/EVAL_RULES.md` and `domain/scoring.py`.
- Command `python -m jobwatch_intake eval --labels <dir> --fake gold`.
- The CLI reads labels and checks the file name matches `job_id`. An in-memory fake extractor returns the gold exactly. (Updated 2027-01-01) `predictions/*.json` is now read by `eval --predictions` (`adapters/outbound/json_predictions.py`).

**Not yet.** Real labels in `data/labels/` (the folder holds only `.gitkeep`). The other two fake extractors of section 8 of EVAL_RULES: return nothing, and reverse the skill order. The LLM extractor is JW-03.

**Acceptance criteria.**

- A label that breaks a rule is refused. A right label becomes a `GoldLabel`.
- Eval prints `acc_all`, `acc_gold_nonempty`, precision/recall/F1 of the two skill lists, wrong cells, `missing_predictions`, `unlabeled_predictions`.
- There is no total score.
- `unspecified` and `not_mentioned` are empty values: right in `acc_all`, and `acc_gold_nonempty` is n/a when gold is empty throughout.
- A repeated skill in a prediction does not crash. Skills are compared as sets.

**Tasks.**

- A minimal valid label; skills are stripped and lower-cased.
  Tests: `tests/domain/test_gold_label.py::test_gold_label_minimal_is_valid_and_skills_are_lowercased`
- A `required` language may carry a level. `not_mentioned` with a level other than `unspecified` is refused.
  Tests: `tests/domain/test_gold_label.py::test_required_language_may_carry_a_level`; `tests/domain/test_gold_label.py::test_not_mentioned_with_level_is_rejected`
- An empty skill, a repeated skill in one list, or a skill in both lists is refused. Years outside 0..30 are refused. `None` is kept.
  Tests: `tests/domain/test_gold_label.py::test_empty_skill_is_rejected`; `tests/domain/test_gold_label.py::test_duplicate_skill_is_rejected`; `tests/domain/test_gold_label.py::test_skill_in_both_lists_is_rejected`; `tests/domain/test_gold_label.py::test_experience_years_stay_in_range_or_empty`; `tests/domain/test_gold_label.py::test_short_labeler_and_bad_job_id_are_both_reported`
- A label file with an unknown field or a wrong key inside a language block is refused.
  Tests: `tests/adapters/test_dto.py::test_unknown_label_field_is_rejected`; `tests/adapters/test_dto.py::test_typo_inside_language_block_is_rejected`
- The two example labels match the example drafts on `job_id` and deadline.
  Tests: `tests/adapters/test_cli.py::test_example_labels_validate_and_match_example_drafts`
- The numbers of section 7 of EVAL_RULES: accuracy per field and micro skill scores.
  Tests: `tests/domain/test_scoring.py::test_section_7_field_accuracy_matches_the_hand_score`; `tests/domain/test_scoring.py::test_section_7_skill_micro_scores_match_the_hand_score`; `tests/domain/test_scoring.py::test_section_7_only_the_four_wrong_cells_are_listed`
- Empty values count as right, and an empty gold group is not divided by 0.
  Tests: `tests/domain/test_scoring.py::test_unspecified_and_not_mentioned_count_as_correct_and_nonempty_is_na`
- A bad prediction is still scored.
  Tests: `tests/domain/test_scoring.py::test_a_bad_prediction_is_scored_instead_of_rejected`; `tests/domain/test_scoring.py::test_repeated_skill_in_prediction_is_scored`
- Layers do not import backwards.
  Tests: `tests/test_architecture.py::test_domain_imports_only_stdlib_and_domain`; `tests/test_architecture.py::test_application_does_not_import_adapters_or_pydantic`; `tests/test_architecture.py::test_inbound_and_outbound_do_not_import_each_other`; `tests/test_architecture.py::test_only_main_imports_composition`
- A fake extractor that returns nothing gives `acc_gold_nonempty` 0 on every field.
  Tests: (not yet) `tests/domain/test_scoring.py::test_empty_extractor_scores_zero_on_nonempty_gold`
- A fake extractor that reverses skill order scores the same as one that returns the gold.
  Tests: (not yet) `tests/adapters/test_cli.py::test_shuffled_skills_match_echo_gold`
- A label file name that differs from its `job_id` stops the eval command.
  Tests: (not yet) `tests/adapters/test_cli.py::test_label_filename_must_match_job_id`

**Depends on.** JW-01 when labels belong to saved postings. The example eval runs on `examples/labels/` and needs no `data/jobs/`.

**Side effects.** Reads `labels/*.json`. Prints the report to stdout. (Changed 2027-01-01, decision D10) Each run from `--predictions` or `--extractor` also writes `<run folder>/report.json` and `predictions/<job_id>.json` under `eval_runs/` beside the label directory, so two runs can be compared. `--no-save` turns this off; `--runs DIR` changes the place; a `--fake` run is saved only with `--runs`. An earlier run is never overwritten, and no posting text is stored. Rules: `docs/EVAL_RULES.md` section 10.

**Reviewer.** Yes. The labeler labels before seeing the model's output (`docs/LABELING.md`). An invalid label is fixed by the person and checked again.

## JW-03: Extract requirements through a port

**Goal.** An extractor reads a saved posting and fills in the fields scored by EVAL_RULES. Domain does not call an LLM. The adapter sits behind the port `PredictionSource`.

**Acceptance criteria.**

- The use case sees only `PredictionSource` and `Extraction`.
- Changing the LLM adapter does not change `score_pairs`.
- The extractor does not read the label folder.
- An output missing a key gets the same default as gold, per EVAL_RULES section 1.
- No real model is called in this v0.1.

**Tasks.**

- Keep `Extraction` separate from `GoldLabel` so a bad prediction does not raise `InvalidGoldLabel`.
  Tests: `tests/domain/test_scoring.py::test_a_bad_prediction_is_scored_instead_of_rejected`
- The LLM adapter reads one `data/jobs/<job_id>.json` and returns an `Extraction`.
  Tests: (not yet) `tests/adapters/test_llm_extractor.py::test_reads_saved_job_and_returns_extraction`
- Domain and application import no model provider's SDK.
  Tests: (not yet) `tests/test_architecture.py::test_domain_and_application_do_not_import_an_llm_sdk`
- The use case sees only `PredictionSource` and `Extraction`, and imports no adapter.
  Tests: `tests/test_architecture.py::test_application_does_not_import_adapters_or_pydantic`
- `score_pairs` imports no adapter, so changing the LLM adapter does not change the scoring function.
  Tests: `tests/test_architecture.py::test_domain_imports_only_stdlib_and_domain`
- The extractor adapter does not read the label folder.
  Tests: (not yet) `tests/adapters/test_llm_extractor.py::test_extractor_does_not_read_the_label_directory`
- A prediction missing a key gets the default of `Extraction`.
  Tests: (not yet) `tests/domain/test_scoring.py::test_extraction_fills_missing_keys_from_defaults`

**Depends on.** JW-01 for posting files. JW-02 for the scoring rules.

**Side effects.** Reads `data/jobs/<job_id>.json`. Writes no label. (Updated 2027-01-01) Eval runs write `predictions/<job_id>.json`; see JW-02 and EVAL_RULES section 10.

**Reviewer.** None per port call. A person reviews labels in JW-02, not each token of the model.

## JW-04: Summarize a posting

**Goal.** A person reads a short paragraph about a saved posting before looking at the fit score and the letter.

**Acceptance criteria.**

- v0.1 checks only the wiring: a summary function takes a saved posting and returns a string, through a port, without calling a model in domain.

Faithfulness (say only what is in the text; add no salary, benefit, or skill) is checked by an eval in Week 4. v0.1 has no test for it.

**Tasks.**

- Wiring: a port takes a saved posting and returns a string. Domain calls no model.
  Tests: (not yet) `tests/application/test_summarize_job.py::test_summary_port_returns_a_string_for_a_saved_job`

**Depends on.** JW-01.

**Side effects.** Reads the saved posting. Whether the summary is written to disk is not decided.

**Reviewer.** A person reads the summary on JW-07 before pressing "submitted". There is no separate earlier step.

## JW-05: Fit score with reasons

**Goal.** A person sees how well the posting fits their profile, and why. Each reason can be traced to the posting or the profile.

**Acceptance criteria.**

- Every quote in a reason is a verbatim substring of the saved posting text.
- A reason without a quote is refused.

**Tasks.**

- A quote must appear verbatim in the posting text.
  Tests: (not yet) `tests/domain/test_fit.py::test_reason_quote_is_a_verbatim_substring_of_the_job_text`
- Refuse a reason without a quote.
  Tests: (not yet) `tests/domain/test_fit.py::test_reason_without_a_quote_is_rejected`

**Depends on.** JW-01 and JW-03. The profile has no storage card of its own yet.

**Side effects.** Reads the posting and the profile. Writes no application.

**Reviewer.** A person reads the reasons on JW-07. You need to settle the score formula before it is coded. See Assumptions.

## JW-06: Draft a letter traceable to the CV

**Goal.** A draft cover letter exists. Every sentence about the user can be traced to the CV. A sentence with no place in the CV is not written.

**Acceptance criteria.**

- The letter is a draft. It is not sent.
- Every claim about the candidate has a quote that is a verbatim substring of the CV.
- Without a CV no letter is made.
- Saving the draft goes through the tool `jobwatch_save_draft`.

**Tasks.**

- A quote must be a verbatim substring of the CV. A sentence without a quote is dropped.
  Tests: (not yet) `tests/domain/test_letter.py::test_claim_quote_is_a_verbatim_substring_of_the_cv`
- Without a CV no letter is made.
  Tests: (not yet) `tests/domain/test_letter.py::test_letter_is_not_created_without_a_cv`
- Saving a draft sends nothing out.
  Tests: (not yet) `tests/application/test_save_letter.py::test_draft_is_stored_and_not_sent`
- Saving a draft calls `jobwatch_save_draft`.
  Tests: (not yet) `tests/application/test_save_letter.py::test_draft_is_saved_through_jobwatch_save_draft`

**Depends on.** JW-01, JW-09 (`jobwatch_save_draft`), JW-11. There is no CV in the repo yet.

**Side effects.** Writes an internal draft. No network call to send a letter.

**Reviewer.** Yes. A person reads the letter on JW-07 before they may press JW-08.

## JW-07: Review screen

**Goal.** One place to see the posting, summary, fit score, reasons, and letter before confirming it was submitted.

**Acceptance criteria.**

- The screen shows the saved posting, the JW-04 summary, the JW-05 reasons, and the JW-06 letter.
- The JW-08 button cannot be pressed before this screen has been shown for that application.

**Tasks.**

- The screen lists the saved posting, summary, fit reasons, and letter.
  Tests: (not yet) `tests/adapters/test_review_screen.py::test_screen_lists_job_summary_fit_and_letter`
- The JW-08 button cannot be pressed before the screen was shown for the right application.
  Tests: (not yet) `tests/adapters/test_review_screen.py::test_submit_button_stays_off_until_the_review_screen_is_shown`

**Depends on.** JW-04, JW-05, JW-06.

**Side effects.** Read only. Does not change the application status.

**Reviewer.** Yes. This is the step where a person reads. The machine does not confirm by itself.

## EU AI Act Article 14, 5 requirements: filled in during Week 2 after reading the original text (A19)

## JW-08: "Submitted" button

**Goal.** The user applies outside the system, then presses a button to record that they did. The system does not apply for them.

**Acceptance criteria.**

- Pressing the button calls `jobwatch_update_application` with `new_status=submitted`.
- No other call moves an application to `submitted`.
- Without pressing it, the status does not become `submitted`.
- The same action sends no letter out.

**Tasks.**

- Pressing the button calls `jobwatch_update_application` with `new_status=submitted`.
  Tests: (not yet) `tests/application/test_mark_submitted.py::test_button_calls_update_application_with_submitted`
- A call that is not the button does not set `submitted`.
  Tests: (not yet) `tests/application/test_mark_submitted.py::test_submitted_requires_the_button`
- Without pressing the button the status does not become `submitted`.
  Tests: (not yet) `tests/application/test_mark_submitted.py::test_status_stays_unsubmitted_until_the_button`
- The same action sends no letter out.
  Tests: (not yet) `tests/adapters/test_mcp_tools.py::test_submitted_does_not_send_out`

**Depends on.** JW-07, JW-09 (`jobwatch_update_application`), JW-10, JW-11.

**Side effects.** Writes the application status. Writes the audit log. No network.

**Reviewer.** Yes. The button is a person's action.

## JW-09: Five MCP tools

**Goal.** An agent works with postings, profile, drafts, and application status through exactly the five named tools. No sixth tool in v0.1.

The names below are taken from the table in `docs/archive/MCP_TOOLS_v0.1.md`.

**Acceptance criteria.**

- `jobwatch_search_jobs`: read only. Parameters `query`, optional `location`, optional `language` `fi` or `en`, `limit` default 10, `response_format` `concise` or `detailed`, default `concise`. Concise returns `job_id`, title, company, location, publication date. No full text. With too many results, return `limit` rows and suggest narrowing with `location` or `language`.
- `jobwatch_get_job`: read only. Parameters `job_id`, `response_format`. Returns title, company, requirements, deadline, language, original link. A wrong `job_id` says it does not exist and suggests `jobwatch_search_jobs`.
- `jobwatch_get_profile`: read only. Optional `sections` and `response_format`. Accepts no `user_id` from the agent. Returns the signed-in user's profile.
- `jobwatch_save_draft`: internal, reversible write. Parameters `job_id`, `draft_text`, `idempotency_key`. Sends nothing out. Returns `draft_id`, status, time saved.
- `jobwatch_update_application`: writes a status. Parameters `application_id`, `new_status` (`draft`, `submitted`, `interview`, `rejected`, `offer`), `idempotency_key`. `submitted` only after JW-08. An unknown status lists the valid values.

**Tasks.**

- Register exactly the five tool names, no others.
  Tests: (not yet) `tests/adapters/test_mcp_tools.py::test_tool_names_match_the_v01_table`
- `jobwatch_search_jobs` returns no full text. Over `limit` it truncates and suggests narrowing.
  Tests: (not yet) `tests/adapters/test_mcp_tools.py::test_search_jobs_concise_omits_the_full_text`; (not yet) `tests/adapters/test_mcp_tools.py::test_search_jobs_truncates_and_suggests_a_narrower_query`
- `jobwatch_get_job` returns title, company, requirements, deadline, language, and original link.
  Tests: (not yet) `tests/adapters/test_mcp_tools.py::test_get_job_returns_the_listed_fields`
- `jobwatch_get_job` with a wrong `job_id` says there is none and suggests `jobwatch_search_jobs`.
  Tests: (not yet) `tests/adapters/test_mcp_tools.py::test_get_job_unknown_id_suggests_search`
- The three read tools write no file.
  Tests: (not yet) `tests/adapters/test_mcp_tools.py::test_read_tools_do_not_write`
- `jobwatch_get_profile` ignores a `user_id` if the agent sends one, and returns the signed-in user's profile.
  Tests: (not yet) `tests/adapters/test_mcp_tools.py::test_get_profile_ignores_a_supplied_user_id`; (not yet) `tests/adapters/test_mcp_tools.py::test_get_profile_returns_the_signed_in_user`
- `jobwatch_save_draft` sends nothing out, and returns `draft_id`, status, and time saved.
  Tests: (not yet) `tests/adapters/test_mcp_tools.py::test_save_draft_does_not_send`; (not yet) `tests/adapters/test_mcp_tools.py::test_save_draft_returns_id_status_and_time`
- `jobwatch_update_application` refuses an unknown status and lists the valid ones. `submitted` only after JW-08.
  Tests: (not yet) `tests/adapters/test_mcp_tools.py::test_update_application_lists_valid_statuses`; (not yet) `tests/adapters/test_mcp_tools.py::test_update_application_rejects_submitted_without_the_button`

**Depends on.** JW-01 for postings. JW-06 for drafts. JW-08 for `submitted`. There is no profile for `jobwatch_get_profile` in the repo yet.

**Side effects.** The first three tools only read. `jobwatch_save_draft` writes a draft. `jobwatch_update_application` writes a status. No tool sends anything out.

**Reviewer.** Yes when `new_status` is `submitted` (JW-08). Read tools need no reviewer per call.

## JW-10: Audit log

**Goal.** Each change of application status leaves one line: who, when, from which status, to which status.

**Acceptance criteria.**

- `jobwatch_update_application` writes one audit line when the status changes.
- The line has four items: who, when, old status, new status.
- Audit lines are not deleted in v0.1.

**Tasks.**

- Write one line on a status change.
  Tests: (not yet) `tests/application/test_audit_log.py::test_status_change_appends_who_when_from_to`
- The audit line has four items: who, when, old status, new status.
  Tests: (not yet) `tests/application/test_audit_log.py::test_status_change_appends_who_when_from_to`
- A repeated call with the same idempotency key adds no second audit line.
  Tests: (not yet) `tests/application/test_audit_log.py::test_same_idempotency_key_does_not_append_again`
- Audit lines are not deleted in v0.1.
  Tests: (not yet) `tests/application/test_audit_log.py::test_audit_rows_are_not_deleted`

**Depends on.** JW-09, JW-11.

**Side effects.** Appends to a log. Sends nothing out.

**Reviewer.** None per log line. A person approves the submission in JW-08. The log only records it.

The checklist sentence in `docs/archive/MCP_TOOLS_v0.1.md` says every write tool has an audit log. The detailed part describes auditing only for `jobwatch_update_application`. How the spec records it: see Assumptions.

## JW-11: Idempotency key for write tools

**Goal.** Calling a write tool again with the same key creates no further record.

**Acceptance criteria.**

- `jobwatch_save_draft` and `jobwatch_update_application` both require `idempotency_key`.
- The same key with the same content returns the first result; no second draft and no second status change.
- The three read tools have no such key.

**Tasks.**

- Refuse a write tool call without a key.
  Tests: (not yet) `tests/adapters/test_mcp_tools.py::test_write_tool_requires_an_idempotency_key`
- The same key creates no second draft.
  Tests: (not yet) `tests/application/test_idempotency.py::test_same_key_returns_the_first_draft`
- The same key does not apply a status change twice.
  Tests: (not yet) `tests/application/test_idempotency.py::test_same_key_does_not_apply_status_twice`
- The three read tools do not take `idempotency_key`.
  Tests: (not yet) `tests/adapters/test_mcp_tools.py::test_read_tools_do_not_take_an_idempotency_key`

**Depends on.** JW-09.

**Side effects.** Reads the stored keys. The first time, writes a draft or a status. Later with the same key, writes nothing more.

**Reviewer.** None. The key is the machine's job. A person still has to press JW-08 for the first `submitted`.

JW-01 already has "running again does not create a second file", but that compares `job_id`, not an MCP key. That test does not prove this card.

---

## Assumptions

[I NEED TO DECIDE] Circular dependency: JW-06 and JW-08 depend on JW-09, while JW-09 says it depends on JW-06 and JW-08.

- Option A: split JW-09 into read tools and write tools. The letter and the submit button depend only on the write part. The write part does not depend on the letter.
- Option B: keep one JW-09 card. Dependency in one direction only: JW-06 and JW-08 depend on JW-09. Delete the reverse.
- Suggestion: A. Read tools need no letter. A write tool must not wait for the very letter it saves.

[I NEED TO DECIDE] No card says what the application entity (`application`) is: who creates it, when, and where it is stored. JW-08 and `jobwatch_update_application` already use `application_id`.

- Option A: add a card. The system creates the application when a draft is first saved. It is its own JSON file, not written into the posting file.
- Option B: leave applications out of v0.1. JW-08 cannot be coded until that card exists.
- Suggestion: A. With nowhere to create `application_id`, the submit button has no id to send.

[I NEED TO DECIDE] The repo has no profile or CV yet. JW-05 and JW-06 need that data.

- Option A: add a card that loads and stores the profile. JW-05 and JW-06 depend on it.
- Option B: declare profile and CV out of scope for v0.1. Those two cards are only contracts, not coded in v0.1.
- Suggestion: B for this week's code, because the source documents do not describe the profile. A if you want a letter traceable to the CV already in v0.1.

[I NEED TO DECIDE] How to enforce "only the JW-08 button sets `submitted`" in `jobwatch_update_application`. The spec has not chosen a mechanism.

- Option A: the tool takes an extra confirmation flag. `submitted` is refused when the flag is wrong. Only the button sends the right flag.
- Option B: the tool refuses `new_status=submitted`. Only one function of the JW-08 button may set that status.
- Suggestion: B. An agent cannot send a fake flag through the tool.

[I NEED TO DECIDE] The same `idempotency_key` with content that differs from the first time. JW-11 only speaks of the same key and the same content.

- Option A: return an error and write the new content nowhere.
- Option B: return the old result and drop the new content.
- Suggestion: A. Returning the old result easily hides a mistaken call.

[I NEED TO DECIDE] The "who" column of the audit log. v0.1 has no login.

- Option A: write the fixed string `local-user` until there is a login.
- Option B: leave "who" empty. v0.1 tests check only when, from which status, to which status.
- Suggestion: B. Do not invent a user name.

[I NEED TO DECIDE] The card order is JW-01 to JW-08, then JW-09, JW-10, JW-11 tied to the letter and the submit button. JW-09 does not block JW-01 or JW-02.

[I NEED TO DECIDE] Cards without code remain in spec v0.1. They are not coded on this day. Out of today's code scope: real LLM, summary, fit score, letter, screen, submit button, MCP.

[I NEED TO DECIDE] The MCP checklist says every write tool has an audit log. The tool details mention auditing only for `jobwatch_update_application`. JW-10 requires auditing only for that tool. `jobwatch_save_draft` is not yet required to audit. If you want drafts audited too, JW-10 needs another task.

[I NEED TO DECIDE] `jobwatch_search_jobs` has `language` `fi` or `en` only, as in the MCP table. Postings in the code also accept `sv`. The spec does not add `sv` to the tool.

[I NEED TO DECIDE] The week 1 data target in your words is about 45 postings in `data/jobs/`. `docs/LABELING.md` speaks of a set of about 100 labels. The spec does not change 45 to 100 or 100 to 45.

[I NEED TO DECIDE] The fit score has no formula yet. JW-05 only requires reasons to have a quoted place. No scale is chosen.

[I NEED TO DECIDE] The source documents give no length or language for the JW-04 summary. The spec chooses no number of sentences. No other source covers length or language.

Assumptions that do not change the scope of any card:

- There was no new draft in the Day 5 request, so the save command was not run and no JSON file was created.
- The repo holds no profile or CV. JW-05 and JW-06 name no CV fields.
- BPMN steps 15 and 16 are recorded as coded in JW-02. The BPMN HTML file was not edited today.
- `test_second_run_is_idempotent` belongs to JW-01. It does not stand in for JW-11.
- The example labels in `examples/labels/` do not count as real labels in `data/labels/`.

## Questions

- What is the fit score computed from, and on what scale?
- How many sentences is the summary, and is it in the posting's `language` or the user's?
- Should `sv` be added to `jobwatch_search_jobs`?
- Does `jobwatch_save_draft` write an audit log?
- Is this week's target about 45 saved postings, or about 100 labels?
- Is the review screen a web page or only a command that prints to the terminal?
- Where is the draft letter stored: in the same JSON as the application, or a separate file?
