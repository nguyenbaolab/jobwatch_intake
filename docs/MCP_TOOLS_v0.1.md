# Tuần 1 · Ngày 4 — A5 và phác 5 tool MCP

Tài liệu: Anthropic, *Writing effective tools for agents* (https://www.anthropic.com/research/writing-tools-for-agents)

---

## Phần 1. Ghi chú A5

### Ba khái niệm chính

**1. Tool là hợp đồng giữa hệ thống xác định và agent không xác định.**
Hàm thường luôn cho cùng kết quả với cùng đầu vào. Agent thì có thể gọi tool, trả lời từ kiến thức sẵn có, hoặc hỏi lại người dùng, và đôi khi dùng sai tool. Vì vậy phải thiết kế tool cho agent, không chỉ bọc lại API như viết cho lập trình viên.

**2. Ít tool nhưng đúng việc tốt hơn nhiều tool bọc API.**
- Agent có context giới hạn. Tool kiểu `list_*` trả cả danh sách là phí context. Nên có tool kiểu `search_*` chỉ trả phần liên quan.
- Gộp các bước hay đi liền nhau thành một tool (ví dụ một tool `schedule_event` thay cho ba tool list, list, create).
- Mỗi tool có mục đích rõ và riêng. Tool trùng chức năng làm agent chọn sai.
- Đặt namespace theo dịch vụ hoặc tài nguyên (ví dụ `asana_search`, `jira_search`). Prefix hay suffix cho kết quả khác nhau tùy model, nên chọn bằng eval.

**3. Trả về ít nhưng đủ nghĩa; mô tả tool như giải thích cho nhân viên mới.**
- Trả tên, loại file, thay vì UUID hay mã kỹ thuật. Đổi UUID thành ngôn ngữ dễ hiểu giúp giảm bịa khi truy xuất.
- Có thể thêm tham số `response_format` với `concise` và `detailed`. Bản concise bỏ các ID chỉ cần cho lệnh gọi tiếp theo (bài đo khoảng 72 so với 206 token).
- Có phân trang, lọc, cắt bớt với giá trị mặc định hợp lý. Nếu cắt thì kèm gợi ý cách thu hẹp truy vấn.
- Thông báo lỗi phải nói rõ cách sửa, không trả mã lỗi hay traceback.
- Tên tham số không mơ hồ: `user_id` tốt hơn `user`. Làm rõ định dạng truy vấn và thuật ngữ mà người mới sẽ không biết.

### Quy trình cải thiện tool theo bài

1. Dựng prototype nhanh, thử cục bộ (MCP server cục bộ).
2. Viết eval từ task thật, nhiều bước. Task yếu (một bước, đã biết sẵn tham số) không thử được tool.
3. Mỗi task có kết quả kiểm chứng được. Tránh verifier quá cứng, từ chối đáp án đúng chỉ vì khác định dạng.
4. Chạy bằng vòng lặp đơn giản: một vòng cho mỗi task. Đo: accuracy, thời gian, số tool call, token, số lỗi.
5. Đọc transcript thô, không chỉ lời giải thích của agent. Điều agent không nói đôi khi quan trọng hơn điều nó nói.
6. Sửa mô tả tool, chạy lại, kiểm bằng tập giữ lại (held-out) để không overfit.

Gợi ý đọc số liệu: nhiều lần gọi trùng lặp thì chỉnh phân trang hoặc giới hạn token; nhiều lỗi tham số thì mô tả hoặc ví dụ chưa rõ.

### Liên hệ với Jobwatch

| Ý của bài | Áp dụng |
|---|---|
| Tool annotation khai báo tool nào ghi hoặc phá hủy dữ liệu | Dùng để phân loại tác dụng phụ ở phần 2 |
| Eval với task thật nhiều bước, không ép một đường giải | Nối sang eval trajectory (A11 tuần 4, A12 tuần 5) |
| Lỗi có hướng dẫn, kết quả cắt bớt có gợi ý | Ghi vào spec của từng tool |

---

## Phần 2. Phác 5 tool MCP

Prefix `jobwatch_` để tránh trùng tên khi agent nối nhiều MCP server. Chưa viết code; đây là bản phác để đưa vào spec v0.1 (Tuần 3 sẽ làm).

### Bảng tổng hợp

| # | Tool | Mục đích | Tác dụng phụ | Annotation đề xuất |
|---|---|---|---|---|
| 1 | `jobwatch_search_jobs` | Tìm tin theo từ khóa, địa điểm, ngôn ngữ | Không (chỉ đọc) | `readOnlyHint=true` |
| 2 | `jobwatch_get_job` | Lấy chi tiết một tin | Không (chỉ đọc) | `readOnlyHint=true` |
| 3 | `jobwatch_get_profile` | Lấy hồ sơ của user đang đăng nhập | Không (chỉ đọc, nhưng có PII) | `readOnlyHint=true` |
| 4 | `jobwatch_save_draft` | Lưu thư hoặc bản nháp đơn, chưa gửi đi đâu | Ghi nội bộ, đảo ngược được | `readOnlyHint=false`, `destructiveHint=false`, `idempotentHint=true` |
| 5 | `jobwatch_update_application` | Đổi trạng thái đơn ứng tuyển | Ghi trạng thái, cần audit log | `readOnlyHint=false`, `destructiveHint=false`, `idempotentHint=true` |

### Chi tiết từng tool

**1. `jobwatch_search_jobs`**
- Tham số: `query` (chuỗi), `location` (tùy chọn), `language` (`fi` | `en`, tùy chọn), `limit` (mặc định 10), `response_format` (`concise` | `detailed`, mặc định `concise`).
- Trả về (concise): danh sách gồm `job_id`, tiêu đề, công ty, địa điểm, ngày đăng. Không trả toàn văn tin.
- Cắt bớt: nếu quá nhiều kết quả, trả `limit` kết quả đầu và nhắc thu hẹp bằng `location` hoặc `language`.
- Vì sao tách khỏi `get_job`: tránh tool trả cả danh sách toàn văn, tiết kiệm context.

**2. `jobwatch_get_job`**
- Tham số: `job_id`, `response_format`.
- Trả về: tiêu đề, công ty, yêu cầu, hạn nộp, ngôn ngữ, link gốc. Bản detailed có thêm các trường thô.
- Lỗi khi `job_id` sai: nói rõ không tồn tại và gợi ý dùng `jobwatch_search_jobs` để tìm `job_id` hợp lệ.
- Lưu ý bảo mật: nội dung tin do bên ngoài viết, coi là **dữ liệu không đáng tin**, không phải chỉ dẫn (chuẩn bị cho Tuần 8).

**3. `jobwatch_get_profile`**
- Tham số: `sections` (danh sách tùy chọn: kỹ năng, kinh nghiệm, học vấn...), `response_format`.
- Trả về: hồ sơ của **user đang đăng nhập**, không nhận `user_id` do agent truyền vào (tránh agent đọc hồ sơ người khác).
- Lưu ý: chứa PII; cách ly theo user sẽ làm ở Tuần 6 (RLS).

**4. `jobwatch_save_draft`**
- Tham số: `job_id`, `draft_text`, `idempotency_key`.
- Hành vi: tạo hoặc cập nhật bản nháp của đơn cho tin đó. **Không gửi gì ra ngoài.** Gọi lại cùng `idempotency_key` không tạo bản trùng.
- Trả về: `draft_id`, trạng thái, thời điểm lưu.

**5. `jobwatch_update_application`**
- Tham số: `application_id`, `new_status` (`draft` | `submitted` | `interview` | `rejected` | `offer`), `idempotency_key`.
- Hành vi: đổi trạng thái đơn và ghi audit log (ai, lúc nào, từ trạng thái nào sang trạng thái nào).
- Quy tắc: chuyển sang `submitted` chỉ khi người dùng đã xác nhận (nút "đã nộp"). Việc nộp đơn thật do người dùng làm tay.
- Lỗi khi trạng thái không hợp lệ: liệt kê các giá trị `new_status` hợp lệ.

### Phân loại theo tác dụng phụ

| Nhóm | Tool | Quy tắc |
|---|---|---|
| Chỉ đọc | `search_jobs`, `get_job`, `get_profile` | Bước đọc tin ở Tuần 8 chỉ được mở nhóm này |
| Ghi nội bộ, đảo ngược được | `save_draft` | Cần idempotency key |
| Ghi trạng thái, cần duyệt và audit | `update_application` | Cần idempotency key, audit log, người dùng xác nhận khi sang `submitted` |
| Gửi ra ngoài | (không có tool nào) | Nộp đơn do người dùng làm tay |

Khớp checklist phiên bản: tool ghi nào cũng có idempotency key và audit log.

---

### Mẫu ghi chú Hiểu code

- Runner làm gì (một câu):
- Một tin đi qua những bước nào (file nhãn → extractor giả → so khớp → điểm):
- Vì sao tính độ chính xác theo từng trường:
- Extractor giả dùng để làm gì, và điểm của nó chứng minh được gì / không chứng minh được gì:
- Đổi chỗ nào thì vỡ (nêu một chỗ cụ thể):
