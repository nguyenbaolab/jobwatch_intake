# SPEC v0.1 — thẻ nghiệp vụ Jobwatch

Ngày 5. Nguồn: `docs/BPMN_v0.1.html`, `docs/MCP_TOOLS_v0.1.md`, `docs/EVAL_RULES.md`, `docs/ARCHITECTURE.md`.

BPMN vẽ ngày 26/11/2026. Bước 15 (so từng field) và bước 16 (báo cáo) trên sơ đồ vẫn ghi "dự kiến / không chắc". Code nay đã có: `domain/scoring.py` và lệnh `eval`. Bước 14 (extractor LLM) chưa có.

Tên test dưới đây lấy từ `pytest --collect-only`. Dòng ghi `(chưa có)` là test dự kiến, chưa có file test.

## Danh sách thẻ

| Mã | Tên | Code |
|---|---|---|
| JW-01 | Lưu một tin | Đã có |
| JW-02 | Gán nhãn vàng và chạy eval | Một phần đã có |
| JW-03 | Trích yêu cầu qua port | Chưa có LLM |
| JW-04 | Tóm tắt tin | Chưa có |
| JW-05 | Chấm điểm phù hợp, kèm lý do | Chưa có |
| JW-06 | Soạn thư, truy được về CV | Chưa có |
| JW-07 | Màn hình duyệt | Chưa có |
| JW-08 | Nút "đã nộp" | Chưa có |
| JW-09 | Năm tool MCP | Chưa có |
| JW-10 | Audit log | Chưa có |
| JW-11 | Idempotency key cho tool ghi | Chưa có |

## Thứ tự đề xuất

JW-01 → JW-02 → JW-03 → JW-04 → JW-05 → JW-06 → JW-07 → JW-08.

JW-09 đi cùng JW-06 và JW-08: tool đọc phục vụ màn hình, tool ghi phục vụ nháp và trạng thái đơn. JW-10 và JW-11 đi cùng hai tool ghi trong JW-09. Lưu tin và eval không chờ MCP.

## Ngoài phạm vi v0.1

- Gửi đơn ra ngoài. `docs/MCP_TOOLS_v0.1.md` không có tool nào gửi thư hay nộp hộ.
- Điểm tổng và fuzzy match. `docs/EVAL_RULES.md` mục 5 và mục 9.
- Kho Postgres. `docs/ARCHITECTURE.md` chỉ nêu cách thêm sau.
- Năm yêu cầu Điều 14 EU AI Act. Điền ở Tuần 2, xem JW-07.
- Eval trajectory, RLS, và cách xử lý tin là dữ liệu không đáng tin. MCP ghi các tuần 4, 5, 6 và 8.
- Chọn nhà cung cấp LLM và gọi model thật. JW-03 chỉ chừa port.

---

## JW-01 — Lưu một tin

**Mục tiêu.** Người dùng đưa một file draft và nhận một file JSON cho tin đó. Cùng URL thì không tạo bản thứ hai.

**Tiêu chí chấp nhận.**

- Lệnh là `python -m jobwatch_intake <draft> [--out] [--force] [--verbose]`.
- Draft sai shape hoặc sai rule thì không ghi file, exit 1.
- Draft không đọc được thì exit 2.
- Lần chạy lại không `--force` in đã tồn tại, exit 0, file cũ giữ nguyên.
- Có `--force` thì ghi đè.
- File ghi xong là JSON đủ, không để file `.tmp`.

**Task.**

- Đọc draft `key: value`, bỏ dòng `#`, giữ `---` sau trong phần text.
  Tests: `tests/adapters/test_draft_reader.py::test_comment_is_skipped_and_later_separator_stays_in_text`
- Từ chối draft không có `---`, thiếu `:`, hoặc không phải UTF-8.
  Tests: `tests/adapters/test_draft_reader.py::test_missing_separator`; `tests/adapters/test_draft_reader.py::test_header_line_without_colon`; `tests/adapters/test_draft_reader.py::test_not_utf8`; `tests/adapters/test_cli.py::test_missing_separator_exit_2`; `tests/adapters/test_cli.py::test_header_line_without_colon_exit_2`; `tests/adapters/test_cli.py::test_not_utf8_exit_2`; `tests/adapters/test_cli.py::test_missing_file_exit_2`
- Từ chối field lạ, ngày sai, ngôn ngữ sai, company thiếu, text quá ngắn, deadline trước ngày đăng.
  Tests: `tests/adapters/test_dto.py::test_unknown_draft_field_is_rejected`; `tests/adapters/test_dto.py::test_iso_date_is_parsed_and_a_bad_date_is_rejected`; `tests/adapters/test_cli.py::test_unknown_header_key_exit_1`; `tests/adapters/test_cli.py::test_bad_language_exit_1`; `tests/adapters/test_cli.py::test_missing_company_exit_1`; `tests/adapters/test_cli.py::test_text_too_short_exit_1`; `tests/adapters/test_cli.py::test_deadline_before_published_exit_1`; `tests/domain/test_job_posting.py::test_reports_every_length_url_and_deadline_error`
- Tạo `job_id` ổn định từ URL đã chuẩn hoá. Không có URL thì lấy company, title và đầu text.
  Tests: `tests/domain/test_job_posting.py::test_job_id_is_stable_and_url_normalized`; `tests/domain/test_job_posting.py::test_url_may_be_missing`; `tests/domain/test_job_posting.py::test_http_url_is_accepted`
- Ghi JSON nguyên tử, giữ chữ Phần Lan, không để file tạm.
  Tests: `tests/adapters/test_json_job_repository.py::test_save_keeps_finnish_letters_and_leaves_no_temp_file`; `tests/adapters/test_cli.py::test_no_temp_file_left_behind`; `tests/adapters/test_cli.py::test_finnish_letters_round_trip`; `tests/adapters/test_cli.py::test_valid_english_posting_is_saved`
- Lần hai không ghi đè, trừ khi có `--force`.
  Tests: `tests/application/test_save_job.py::test_second_save_reports_exists_and_keeps_the_first_copy`; `tests/application/test_save_job.py::test_force_overwrites_the_stored_job`; `tests/adapters/test_cli.py::test_second_run_is_idempotent`; `tests/adapters/test_cli.py::test_same_url_new_text_keeps_id_and_needs_force`
- Tin sai rule không được ghi.
  Tests: `tests/application/test_save_job.py::test_invalid_job_raises_and_does_not_save`; `tests/domain/test_job_posting.py::test_bad_id_is_rejected`
- Đồng hồ và id được gắn lúc lưu.
  Tests: `tests/application/test_save_job.py::test_saves_a_new_job_with_the_fixed_clock`; `tests/adapters/test_cli.py::test_verbose_logs_the_three_steps`
- Việc người làm tay: thêm draft thật cho đến khoảng 45 file `data/jobs/*.json`.
  Tests: không có test máy; kiểm bằng lệnh đếm file data/jobs/*.json

**Phụ thuộc.** Không.

**Tác dụng phụ.** Đọc file draft. Ghi `data/jobs/<job_id>.json`. Thư mục này bị `.gitignore`.

**Người duyệt.** Không. Máy kiểm draft. Người chỉ soạn file.

## JW-02 — Gán nhãn vàng và chạy eval

**Mục tiêu.** Người điền đáp án cho từng tin. Runner so prediction với đáp án và in điểm từng trường, để biết extractor sai ở đâu.

**Đã có.**

- Luật nhãn: `domain/gold_label.py`. Shape file: `GoldLabelFileDTO`.
- Luật chấm: `docs/EVAL_RULES.md` và `domain/scoring.py`.
- Lệnh `python -m jobwatch_intake eval --labels <dir> --fake gold`.
- CLI đọc nhãn, kiểm tên file trùng `job_id`. Extractor giả trong bộ nhớ trả đúng gold. (Updated 2027-01-01) `predictions/*.json` is now read by `eval --predictions` (`adapters/outbound/json_predictions.py`).

**Chưa có.** Nhãn thật trong `data/labels/` (thư mục chỉ có `.gitkeep`). Hai extractor giả còn lại trong mục 8 của EVAL_RULES: trả rỗng, và đảo thứ tự skill. Extractor LLM là JW-03.

**Tiêu chí chấp nhận.**

- Nhãn sai rule bị từ chối. Nhãn đúng ra `GoldLabel`.
- Eval in `acc_all`, `acc_gold_nonempty`, precision/recall/F1 của hai list skill, ô sai, `missing_predictions`, `unlabeled_predictions`.
- Không có điểm tổng.
- `unspecified` và `not_mentioned` là giá trị rỗng: đúng ở `acc_all`, và `acc_gold_nonempty` là n/a khi gold rỗng hết.
- Skill trùng trong prediction không làm crash. So skill bằng set.

**Task.**

- Nhãn tối thiểu hợp lệ, skill được `strip` và `lower`.
  Tests: `tests/domain/test_gold_label.py::test_gold_label_minimal_is_valid_and_skills_are_lowercased`
- Ngôn ngữ `required` được có level. `not_mentioned` kèm level khác `unspecified` thì bị từ chối.
  Tests: `tests/domain/test_gold_label.py::test_required_language_may_carry_a_level`; `tests/domain/test_gold_label.py::test_not_mentioned_with_level_is_rejected`
- Skill rỗng, skill trùng trong một list, hoặc skill ở cả hai list thì bị từ chối. Số năm ngoài 0..30 thì bị từ chối. `None` được giữ.
  Tests: `tests/domain/test_gold_label.py::test_empty_skill_is_rejected`; `tests/domain/test_gold_label.py::test_duplicate_skill_is_rejected`; `tests/domain/test_gold_label.py::test_skill_in_both_lists_is_rejected`; `tests/domain/test_gold_label.py::test_experience_years_stay_in_range_or_empty`; `tests/domain/test_gold_label.py::test_short_labeler_and_bad_job_id_are_both_reported`
- File nhãn có field lạ hoặc key sai trong khối ngôn ngữ thì bị từ chối.
  Tests: `tests/adapters/test_dto.py::test_unknown_label_field_is_rejected`; `tests/adapters/test_dto.py::test_typo_inside_language_block_is_rejected`
- Hai nhãn ví dụ khớp draft ví dụ về `job_id` và deadline.
  Tests: `tests/adapters/test_cli.py::test_example_labels_validate_and_match_example_drafts`
- Số mục 7 của EVAL_RULES: accuracy từng trường và micro skill.
  Tests: `tests/domain/test_scoring.py::test_section_7_field_accuracy_matches_the_hand_score`; `tests/domain/test_scoring.py::test_section_7_skill_micro_scores_match_the_hand_score`; `tests/domain/test_scoring.py::test_section_7_only_the_four_wrong_cells_are_listed`
- Giá trị rỗng tính đúng, và không chia cho 0 ở nhóm gold rỗng.
  Tests: `tests/domain/test_scoring.py::test_unspecified_and_not_mentioned_count_as_correct_and_nonempty_is_na`
- Prediction xấu vẫn được chấm.
  Tests: `tests/domain/test_scoring.py::test_a_bad_prediction_is_scored_instead_of_rejected`; `tests/domain/test_scoring.py::test_repeated_skill_in_prediction_is_scored`
- Tầng không import ngược.
  Tests: `tests/test_architecture.py::test_domain_imports_only_stdlib_and_domain`; `tests/test_architecture.py::test_application_does_not_import_adapters_or_pydantic`; `tests/test_architecture.py::test_inbound_and_outbound_do_not_import_each_other`; `tests/test_architecture.py::test_only_main_imports_composition`
- Extractor giả trả rỗng làm `acc_gold_nonempty` bằng 0 trên mọi trường.
  Tests: (chưa có) `tests/domain/test_scoring.py::test_empty_extractor_scores_zero_on_nonempty_gold`
- Extractor giả đảo thứ tự skill ra cùng điểm với extractor trả đúng gold.
  Tests: (chưa có) `tests/adapters/test_cli.py::test_shuffled_skills_match_echo_gold`
- Tên file nhãn lệch `job_id` thì lệnh eval dừng.
  Tests: (chưa có) `tests/adapters/test_cli.py::test_label_filename_must_match_job_id`

**Phụ thuộc.** JW-01 khi nhãn gắn với tin đã lưu. Eval ví dụ chạy trên `examples/labels/` không cần `data/jobs/`.

**Tác dụng phụ.** Đọc `labels/*.json`. In báo cáo ra stdout. (Changed 2027-01-01, decision D10) Each run from `--predictions` or `--extractor` also writes `<run folder>/report.json` and `predictions/<job_id>.json` under `eval_runs/` beside the label directory, so two runs can be compared. `--no-save` turns this off; `--runs DIR` changes the place; a `--fake` run is saved only with `--runs`. An earlier run is never overwritten, and no posting text is stored. Rules: `docs/EVAL_RULES.md` section 10.

**Người duyệt.** Có. Người gán nhãn trước khi xem output của model (`docs/LABELING.md`). Nhãn không hợp lệ thì người sửa rồi kiểm lại.

## JW-03 — Trích yêu cầu qua port

**Mục tiêu.** Một extractor đọc tin đã lưu và điền các trường được chấm trong EVAL_RULES. Domain không gọi LLM. Adapter nằm sau port `PredictionSource`.

**Tiêu chí chấp nhận.**

- Use case chỉ thấy `PredictionSource` và `Extraction`.
- Đổi adapter LLM không sửa `score_pairs`.
- Extractor không đọc thư mục nhãn.
- Output thiếu key thì nhận default giống gold, theo EVAL_RULES mục 1.
- Chưa gọi model thật trong v0.1 này.

**Task.**

- Giữ `Extraction` tách khỏi `GoldLabel` để prediction xấu không bị `InvalidGoldLabel`.
  Tests: `tests/domain/test_scoring.py::test_a_bad_prediction_is_scored_instead_of_rejected`
- Adapter LLM đọc một `data/jobs/<job_id>.json` và trả `Extraction`.
  Tests: (chưa có) `tests/adapters/test_llm_extractor.py::test_reads_saved_job_and_returns_extraction`
- Domain và application không import SDK của nhà cung cấp model.
  Tests: (chưa có) `tests/test_architecture.py::test_domain_and_application_do_not_import_an_llm_sdk`
- Use case chỉ thấy `PredictionSource` và `Extraction`, không import adapter.
  Tests: `tests/test_architecture.py::test_application_does_not_import_adapters_or_pydantic`
- `score_pairs` không import adapter, nên đổi adapter LLM không sửa hàm chấm.
  Tests: `tests/test_architecture.py::test_domain_imports_only_stdlib_and_domain`
- Adapter extractor không đọc thư mục nhãn.
  Tests: (chưa có) `tests/adapters/test_llm_extractor.py::test_extractor_does_not_read_the_label_directory`
- Prediction thiếu key thì nhận default của `Extraction`.
  Tests: (chưa có) `tests/domain/test_scoring.py::test_extraction_fills_missing_keys_from_defaults`

**Phụ thuộc.** JW-01 để có file tin. JW-02 để có luật chấm.

**Tác dụng phụ.** Đọc `data/jobs/<job_id>.json`. Không ghi nhãn. (Updated 2027-01-01) Eval runs write `predictions/<job_id>.json`; see JW-02 and EVAL_RULES section 10.

**Người duyệt.** Không cho từng lần gọi port. Người duyệt nhãn ở JW-02, không duyệt từng token của model.

## JW-04 — Tóm tắt tin

**Mục tiêu.** Người đọc một đoạn ngắn của tin đã lưu trước khi xem điểm phù hợp và thư.

**Tiêu chí chấp nhận.**

- v0.1 chỉ kiểm dây nối: hàm tóm tắt nhận một tin đã lưu và trả một chuỗi, qua port, không gọi model trong domain.

Tính trung thực (chỉ nói điều có trong text, không thêm lương, quyền lợi hay kỹ năng) kiểm bằng eval ở Tuần 4. v0.1 không có test cho việc đó.

**Task.**

- Dây nối: port nhận tin đã lưu và trả một chuỗi. Domain không gọi model.
  Tests: (chưa có) `tests/application/test_summarize_job.py::test_summary_port_returns_a_string_for_a_saved_job`

**Phụ thuộc.** JW-01.

**Tác dụng phụ.** Đọc tin đã lưu. Chưa chọn có ghi tóm tắt xuống đĩa hay không.

**Người duyệt.** Người đọc tóm tắt trên JW-07 trước khi bấm "đã nộp". Không có bước duyệt riêng trước đó.

## JW-05 — Chấm điểm phù hợp, kèm lý do

**Mục tiêu.** Người thấy tin này hợp hồ sơ của mình đến đâu, và vì sao. Mỗi lý do truy được về tin hoặc về hồ sơ.

**Tiêu chí chấp nhận.**

- Mỗi trích dẫn trong lý do là chuỗi con nguyên văn của text tin đã lưu.
- Lý do không có trích dẫn thì bị từ chối.

**Task.**

- Trích dẫn phải nằm nguyên văn trong text tin.
  Tests: (chưa có) `tests/domain/test_fit.py::test_reason_quote_is_a_verbatim_substring_of_the_job_text`
- Từ chối lý do không có đoạn trích.
  Tests: (chưa có) `tests/domain/test_fit.py::test_reason_without_a_quote_is_rejected`

**Phụ thuộc.** JW-01 và JW-03. Hồ sơ chưa có thẻ lưu trữ riêng.

**Tác dụng phụ.** Đọc tin và hồ sơ. Không ghi đơn.

**Người duyệt.** Người xem lý do trên JW-07. Công thức điểm cần bạn chốt trước khi code. Xem Giả định.

## JW-06 — Soạn thư, truy được về CV

**Mục tiêu.** Có một bản nháp thư xin việc. Mỗi câu nói về người dùng truy được về CV. Câu không có chỗ trong CV thì không được viết.

**Tiêu chí chấp nhận.**

- Thư là nháp. Không gửi đi.
- Mỗi khẳng định về ứng viên có trích dẫn là chuỗi con nguyên văn của CV.
- Không có CV thì không tạo thư.
- Lưu nháp đi qua tool `jobwatch_save_draft`.

**Task.**

- Trích dẫn phải là chuỗi con nguyên văn của CV. Câu không có trích dẫn thì bị bỏ.
  Tests: (chưa có) `tests/domain/test_letter.py::test_claim_quote_is_a_verbatim_substring_of_the_cv`
- Không có CV thì không tạo thư.
  Tests: (chưa có) `tests/domain/test_letter.py::test_letter_is_not_created_without_a_cv`
- Lưu nháp không gửi ra ngoài.
  Tests: (chưa có) `tests/application/test_save_letter.py::test_draft_is_stored_and_not_sent`
- Lưu nháp gọi `jobwatch_save_draft`.
  Tests: (chưa có) `tests/application/test_save_letter.py::test_draft_is_saved_through_jobwatch_save_draft`

**Phụ thuộc.** JW-01, JW-09 (`jobwatch_save_draft`), JW-11. CV chưa có trong repo.

**Tác dụng phụ.** Ghi nháp nội bộ. Không gọi mạng để gửi thư.

**Người duyệt.** Có. Người đọc thư trên JW-07 rồi mới được bấm JW-08.

## JW-07 — Màn hình duyệt

**Mục tiêu.** Một chỗ để người xem tin, tóm tắt, điểm phù hợp, lý do, và thư trước khi xác nhận đã nộp.

**Tiêu chí chấp nhận.**

- Màn hình hiện tin đã lưu, tóm tắt JW-04, lý do JW-05, và thư JW-06.
- Nút JW-08 không bấm được trước khi màn hình này đã hiện cho đúng đơn đó.

**Task.**

- Màn hình liệt kê tin đã lưu, tóm tắt, lý do phù hợp và thư.
  Tests: (chưa có) `tests/adapters/test_review_screen.py::test_screen_lists_job_summary_fit_and_letter`
- Nút JW-08 không bấm được trước khi màn hình hiện cho đúng đơn.
  Tests: (chưa có) `tests/adapters/test_review_screen.py::test_submit_button_stays_off_until_the_review_screen_is_shown`

**Phụ thuộc.** JW-04, JW-05, JW-06.

**Tác dụng phụ.** Chỉ đọc. Không đổi trạng thái đơn.

**Người duyệt.** Có. Đây là bước người đọc. Máy không tự xác nhận.

## Điều 14 EU AI Act — 5 yêu cầu: điền ở Tuần 2 sau khi đọc văn bản gốc (A19)

## JW-08 — Nút "đã nộp"

**Mục tiêu.** Người tự nộp đơn ở ngoài hệ thống, rồi bấm nút để ghi là đã nộp. Hệ thống không nộp hộ.

**Tiêu chí chấp nhận.**

- Bấm nút gọi `jobwatch_update_application` với `new_status=submitted`.
- Không có lệnh gọi nào khác chuyển đơn sang `submitted`.
- Chưa bấm nút thì trạng thái không thành `submitted`.
- Cùng thao tác không gửi thư ra ngoài.

**Task.**

- Bấm nút gọi `jobwatch_update_application` với `new_status=submitted`.
  Tests: (chưa có) `tests/application/test_mark_submitted.py::test_button_calls_update_application_with_submitted`
- Lời gọi không phải nút không đặt `submitted`.
  Tests: (chưa có) `tests/application/test_mark_submitted.py::test_submitted_requires_the_button`
- Chưa bấm nút thì trạng thái không thành `submitted`.
  Tests: (chưa có) `tests/application/test_mark_submitted.py::test_status_stays_unsubmitted_until_the_button`
- Cùng thao tác không gửi thư ra ngoài.
  Tests: (chưa có) `tests/adapters/test_mcp_tools.py::test_submitted_does_not_send_out`

**Phụ thuộc.** JW-07, JW-09 (`jobwatch_update_application`), JW-10, JW-11.

**Tác dụng phụ.** Ghi trạng thái đơn. Ghi audit log. Không gửi mạng.

**Người duyệt.** Có. Nút là hành động của người.

## JW-09 — Năm tool MCP

**Mục tiêu.** Agent làm việc với tin, hồ sơ, nháp và trạng thái đơn qua đúng năm tool đã đặt tên. Không thêm tool thứ sáu trong v0.1.

Tên dưới đây lấy nguyên từ bảng trong `docs/MCP_TOOLS_v0.1.md`.

**Tiêu chí chấp nhận.**

- `jobwatch_search_jobs`: chỉ đọc. Tham số `query`, `location` tùy chọn, `language` là `fi` hoặc `en` và tùy chọn, `limit` mặc định 10, `response_format` là `concise` hoặc `detailed` và mặc định `concise`. Bản concise trả `job_id`, tiêu đề, công ty, địa điểm, ngày đăng. Không trả toàn văn. Quá nhiều kết quả thì trả `limit` dòng và nhắc thu hẹp bằng `location` hoặc `language`.
- `jobwatch_get_job`: chỉ đọc. Tham số `job_id`, `response_format`. Trả tiêu đề, công ty, yêu cầu, hạn nộp, ngôn ngữ, link gốc. `job_id` sai thì báo không tồn tại và gợi ý `jobwatch_search_jobs`.
- `jobwatch_get_profile`: chỉ đọc. Tham số `sections` tùy chọn và `response_format`. Không nhận `user_id` từ agent. Trả hồ sơ của user đang đăng nhập.
- `jobwatch_save_draft`: ghi nội bộ, đảo ngược được. Tham số `job_id`, `draft_text`, `idempotency_key`. Không gửi ra ngoài. Trả `draft_id`, trạng thái, thời điểm lưu.
- `jobwatch_update_application`: ghi trạng thái. Tham số `application_id`, `new_status` (`draft`, `submitted`, `interview`, `rejected`, `offer`), `idempotency_key`. `submitted` chỉ sau JW-08. Trạng thái lạ thì liệt kê các giá trị hợp lệ.

**Task.**

- Đăng ký đúng năm tên tool, không tên khác.
  Tests: (chưa có) `tests/adapters/test_mcp_tools.py::test_tool_names_match_the_v01_table`
- `jobwatch_search_jobs` không trả toàn văn. Quá `limit` thì cắt và nhắc thu hẹp.
  Tests: (chưa có) `tests/adapters/test_mcp_tools.py::test_search_jobs_concise_omits_the_full_text`; (chưa có) `tests/adapters/test_mcp_tools.py::test_search_jobs_truncates_and_suggests_a_narrower_query`
- `jobwatch_get_job` trả tiêu đề, công ty, yêu cầu, hạn nộp, ngôn ngữ và link gốc.
  Tests: (chưa có) `tests/adapters/test_mcp_tools.py::test_get_job_returns_the_listed_fields`
- `jobwatch_get_job` với `job_id` sai thì báo không có và gợi ý `jobwatch_search_jobs`.
  Tests: (chưa có) `tests/adapters/test_mcp_tools.py::test_get_job_unknown_id_suggests_search`
- Ba tool chỉ đọc không ghi file.
  Tests: (chưa có) `tests/adapters/test_mcp_tools.py::test_read_tools_do_not_write`
- `jobwatch_get_profile` bỏ qua `user_id` nếu agent gửi kèm, và trả hồ sơ user đang đăng nhập.
  Tests: (chưa có) `tests/adapters/test_mcp_tools.py::test_get_profile_ignores_a_supplied_user_id`; (chưa có) `tests/adapters/test_mcp_tools.py::test_get_profile_returns_the_signed_in_user`
- `jobwatch_save_draft` không gửi ra ngoài, và trả `draft_id`, trạng thái, thời điểm lưu.
  Tests: (chưa có) `tests/adapters/test_mcp_tools.py::test_save_draft_does_not_send`; (chưa có) `tests/adapters/test_mcp_tools.py::test_save_draft_returns_id_status_and_time`
- `jobwatch_update_application` từ chối status lạ và liệt kê status hợp lệ. `submitted` chỉ sau JW-08.
  Tests: (chưa có) `tests/adapters/test_mcp_tools.py::test_update_application_lists_valid_statuses`; (chưa có) `tests/adapters/test_mcp_tools.py::test_update_application_rejects_submitted_without_the_button`

**Phụ thuộc.** JW-01 cho tin. JW-06 cho nháp. JW-08 cho `submitted`. Hồ sơ cho `jobwatch_get_profile` chưa có trong repo.

**Tác dụng phụ.** Ba tool đầu chỉ đọc. `jobwatch_save_draft` ghi nháp. `jobwatch_update_application` ghi trạng thái. Không tool nào gửi ra ngoài.

**Người duyệt.** Có khi `new_status` là `submitted` (JW-08). Các tool đọc không cần người duyệt từng lần gọi.

## JW-10 — Audit log

**Mục tiêu.** Mỗi lần đổi trạng thái đơn còn một dòng: ai, lúc nào, từ trạng thái nào, sang trạng thái nào.

**Tiêu chí chấp nhận.**

- `jobwatch_update_application` ghi một dòng audit khi trạng thái đổi.
- Dòng audit có bốn mục: ai, lúc nào, trạng thái cũ, trạng thái mới.
- Không xóa dòng audit trong v0.1.

**Task.**

- Ghi một dòng khi đổi trạng thái.
  Tests: (chưa có) `tests/application/test_audit_log.py::test_status_change_appends_who_when_from_to`
- Dòng audit có bốn mục: ai, lúc nào, trạng thái cũ, trạng thái mới.
  Tests: (chưa có) `tests/application/test_audit_log.py::test_status_change_appends_who_when_from_to`
- Gọi lặp cùng idempotency key không thêm dòng audit thứ hai.
  Tests: (chưa có) `tests/application/test_audit_log.py::test_same_idempotency_key_does_not_append_again`
- Không xóa dòng audit trong v0.1.
  Tests: (chưa có) `tests/application/test_audit_log.py::test_audit_rows_are_not_deleted`

**Phụ thuộc.** JW-09, JW-11.

**Tác dụng phụ.** Ghi thêm vào nhật ký. Không gửi ra ngoài.

**Người duyệt.** Không cho từng dòng log. Người duyệt việc nộp ở JW-08. Log chỉ ghi lại việc đó.

`docs/MCP_TOOLS_v0.1.md` câu checklist nói mọi tool ghi đều có audit log. Phần chi tiết chỉ mô tả audit cho `jobwatch_update_application`. Cách spec đang ghi: xem Giả định.

## JW-11 — Idempotency key cho tool ghi

**Mục tiêu.** Gọi lại một tool ghi với cùng key không tạo thêm bản ghi.

**Tiêu chí chấp nhận.**

- `jobwatch_save_draft` và `jobwatch_update_application` đều bắt buộc `idempotency_key`.
- Cùng key và cùng nội dung thì trả lại kết quả lần đầu, không tạo nháp thứ hai, không đổi trạng thái lần thứ hai.
- Ba tool chỉ đọc không có key này.

**Task.**

- Từ chối lời gọi tool ghi khi thiếu key.
  Tests: (chưa có) `tests/adapters/test_mcp_tools.py::test_write_tool_requires_an_idempotency_key`
- Cùng key không tạo nháp thứ hai.
  Tests: (chưa có) `tests/application/test_idempotency.py::test_same_key_returns_the_first_draft`
- Cùng key không ghi hai lần chuyển trạng thái.
  Tests: (chưa có) `tests/application/test_idempotency.py::test_same_key_does_not_apply_status_twice`
- Ba tool chỉ đọc không nhận `idempotency_key`.
  Tests: (chưa có) `tests/adapters/test_mcp_tools.py::test_read_tools_do_not_take_an_idempotency_key`

**Phụ thuộc.** JW-09.

**Tác dụng phụ.** Đọc key đã lưu. Lần đầu thì ghi nháp hoặc ghi trạng thái. Lần sau với cùng key thì không ghi thêm.

**Người duyệt.** Không. Key là việc của máy. Người vẫn phải bấm JW-08 cho lần `submitted` đầu tiên.

Lưu tin JW-01 đã có "chạy lại không tạo file thứ hai", nhưng đó là so `job_id`, không phải key của MCP. Test đó không chứng minh thẻ này.

---

## Giả định

[CẦN MÌNH QUYẾT] Phụ thuộc vòng: JW-06 và JW-08 phụ thuộc JW-09, còn JW-09 lại ghi phụ thuộc JW-06 và JW-08.

- Phương án A: tách JW-09 thành tool đọc và tool ghi. Thư và nút nộp chỉ phụ thuộc phần ghi. Phần ghi không phụ thuộc thư.
- Phương án B: giữ một thẻ JW-09. Phụ thuộc chỉ một chiều: JW-06 và JW-08 phụ thuộc JW-09. Xoá chiều ngược.
- Gợi ý: A. Tool đọc không cần thư. Tool ghi không được chờ chính thư mà nó lưu.

[CẦN MÌNH QUYẾT] Chưa thẻ nào nói thực thể đơn ứng tuyển (`application`): ai tạo, lúc nào, lưu ở đâu. JW-08 và `jobwatch_update_application` đã dùng `application_id`.

- Phương án A: thêm một thẻ. Hệ thống tạo đơn lúc lưu nháp lần đầu. Lưu một file JSON riêng, không ghi vào file tin.
- Phương án B: để đơn ngoài phạm vi v0.1. JW-08 chưa code được cho đến khi có thẻ đó.
- Gợi ý: A. Không có chỗ sinh `application_id` thì nút nộp không có id để gửi.

[CẦN MÌNH QUYẾT] Hồ sơ và CV chưa có trong repo. JW-05 và JW-06 cần dữ liệu đó.

- Phương án A: thêm một thẻ nạp và lưu hồ sơ. JW-05 và JW-06 phụ thuộc thẻ đó.
- Phương án B: ghi hồ sơ/CV ngoài phạm vi v0.1. Hai thẻ đó chỉ là hợp đồng, chưa code trong v0.1.
- Gợi ý: B cho code tuần này, vì nguồn tài liệu chưa mô tả hồ sơ. A nếu bạn muốn thư truy được về CV ngay trong v0.1.

[CẦN MÌNH QUYẾT] Cách ép "chỉ nút JW-08 mới đặt `submitted`" trong `jobwatch_update_application`. Spec chưa chọn cơ chế.

- Phương án A: tool nhận thêm một cờ xác nhận. `submitted` bị từ chối khi cờ sai. Chỉ nút gửi cờ đúng.
- Phương án B: tool từ chối `new_status=submitted`. Chỉ một hàm của nút JW-08 được đặt trạng thái đó.
- Gợi ý: B. Agent không gửi được cờ giả qua tool.

[CẦN MÌNH QUYẾT] Cùng `idempotency_key` nhưng nội dung khác lần đầu. JW-11 chỉ nói cùng key và cùng nội dung.

- Phương án A: trả lỗi, không ghi nội dung mới.
- Phương án B: trả kết quả cũ và bỏ nội dung mới.
- Gợi ý: A. Trả kết quả cũ dễ che một lần gọi nhầm.

[CẦN MÌNH QUYẾT] Cột "ai" trong audit log. v0.1 chưa có đăng nhập.

- Phương án A: ghi chuỗi cố định `local-user` cho đến khi có đăng nhập.
- Phương án B: để trống cột "ai". Test v0.1 chỉ kiểm lúc nào, từ trạng thái nào, sang trạng thái nào.
- Gợi ý: B. Không bịa tên người dùng.

[CẦN MÌNH QUYẾT] Thứ tự thẻ là JW-01 đến JW-08, rồi JW-09, JW-10, JW-11 gắn với thư và nút nộp. JW-09 không chặn JW-01 hay JW-02.

[CẦN MÌNH QUYẾT] Các thẻ chưa có code vẫn nằm trong spec v0.1. Chúng chưa được code trong ngày này. Ngoài phạm vi code hôm nay: LLM thật, tóm tắt, điểm phù hợp, thư, màn hình, nút nộp, MCP.

[CẦN MÌNH QUYẾT] Checklist MCP nói mọi tool ghi có audit log. Chi tiết tool chỉ kể audit cho `jobwatch_update_application`. JW-10 chỉ bắt audit cho tool đó. `jobwatch_save_draft` chưa bị buộc audit. Nếu bạn muốn cả nháp cũng ghi audit, JW-10 phải thêm task.

[CẦN MÌNH QUYẾT] `jobwatch_search_jobs` chỉ có `language` `fi` hoặc `en`, đúng bảng MCP. Tin trong code còn nhận `sv`. Spec không thêm `sv` vào tool.

[CẦN MÌNH QUYẾT] Mốc dữ liệu tuần 1 trong lời bạn là khoảng 45 tin trong `data/jobs/`. `docs/LABELING.md` nói bộ khoảng 100 nhãn. Spec không đổi 45 thành 100 và không đổi 100 thành 45.

[CẦN MÌNH QUYẾT] Điểm phù hợp chưa có công thức. JW-05 chỉ buộc lý do có chỗ trích. Không chọn thang điểm.

[CẦN MÌNH QUYẾT] JW-04 chưa có độ dài và ngôn ngữ của tóm tắt trong tài liệu nguồn. Spec không chọn số câu. Không có nguồn tài liệu nào khác cho độ dài hay ngôn ngữ.

Giả định không đổi phạm vi thẻ:

- Không có draft mới trong yêu cầu ngày 5, nên không chạy lệnh lưu tin và không tạo file JSON.
- Hồ sơ và CV không có trong repo. JW-05 và JW-06 không nêu tên trường CV.
- Bước 15 và 16 của BPMN được ghi là đã có code trong JW-02. File HTML của BPMN không bị sửa hôm nay.
- `test_second_run_is_idempotent` thuộc JW-01. Nó không thay cho JW-11.
- Nhãn ví dụ ở `examples/labels/` không được tính là nhãn thật trong `data/labels/`.

## Câu hỏi

- Điểm phù hợp tính bằng gì, và thang nào?
- Tóm tắt dài mấy câu, viết theo `language` của tin hay theo ngôn ngữ của người dùng?
- `sv` có được đưa vào `jobwatch_search_jobs` không?
- `jobwatch_save_draft` có ghi audit log không?
- Mốc tuần này là khoảng 45 tin đã lưu, hay khoảng 100 nhãn?
- Màn hình duyệt là trang web hay chỉ là lệnh in ra terminal?
- Thư nháp lưu ở đâu: cùng JSON với đơn, hay file riêng?
