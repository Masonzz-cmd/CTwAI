# Skill 03 — Dịch thuật 2 vòng, Glossary & Chế độ Recap / Reaction

## 1. Hợp đồng dữ liệu JSON gắn ID (Chống lệch dòng tuyệt đối)
Tuyệt đối KHÔNG dùng mảng chuỗi thuần (`["câu 1", "câu 2"]`) vì nếu LLM gộp 2 câu và tách nhầm 1 câu khác, tổng số phần tử vẫn bằng `N` nhưng toàn bộ phụ đề phía sau sẽ lệch khỏi nhân vật.
- Đầu vào mỗi batch (20–30 câu) gắn rõ `id` và `slot_duration_ms`, kèm tối đa 3 câu trước và 3 câu sau ở mục `context_only` (chỉ đọc ngữ cảnh, không dịch lại).
- Yêu cầu LLM trả về **Structured JSON** có `id` tường minh:
```json
{
  "items": [
    {"id": "seg_0001", "text": "Bản dịch tiếng Việt tự nhiên", "keep": true}
  ]
}
```
- **Bộ kiểm định sau khi nhận phản hồi (Post-Validator):**
  1. Kiểm tra tập `id` trả về khớp 100% và đúng thứ tự với tập `id` đã gửi (không trùng, không thiếu, không thừa).
  2. Không câu nào rỗng khi `keep == true`.
  3. Nếu lỗi cấu trúc hoặc sai tập `id`: retry tối đa 2 lần kèm thông báo lỗi cụ thể; nếu vẫn lỗi, tự động **chia đôi batch (binary split)** cho đến khi xử lý thành công từng câu.

## 2. Pipeline Dịch 2 vòng (Học từ `VideoLingo`)
- **Vòng 1 (`extract_glossary`):** Gộp toàn bộ `source_text` (nếu dài trên 12.000 ký tự thì lấy mẫu đều đầu/giữa/cuối), yêu cầu LLM trích xuất JSON lưu vào `workspaces/{project_id}/glossary.json`:
  - `characters`: tên nhân vật và bản dịch thống nhất.
  - `pronouns`: quy tắc xưng hô giữa các nhân vật (VD: `"Nam chính -> phản diện": "tôi - hắn"`).
  - `terms`: thuật ngữ đặc thù thể loại (tu tiên, mạt thế, kỹ thuật).
  - Cho phép người dùng chỉnh `glossary.json` trước khi chạy Vòng 2.
- **Vòng 2 (`translate_batch`):** Chèn `glossary.json` vào System Prompt kèm ràng buộc độ dài: *"Độ dài câu dịch phải khớp thời lượng `slot_duration_ms`, ưu tiên văn nói ngắn gọn tự nhiên để lồng tiếng, không dịch sát từng chữ gây tràn thoại."*

## 3. Chế độ Recap (Tóm tắt phim) & Reaction (Bình luận)
- **Recap:**
  1. Gom các câu thoại gốc thành các khối cảnh (scene blocks) dài 15–30 giây kèm `[block_id, start_ms, end_ms, summary_text]`.
  2. Gửi lên LLM cùng `narrator_pov` (`first_person`: "tôi", `third_person`: "anh ta/cô ấy") và `target_duration_ratio` (VD: tóm tắt còn 40% thời lượng).
  3. LLM trả về danh sách các đoạn kể chuyện mới gắn trực tiếp với `source_start_ms` và `source_end_ms` cần giữ lại (`keep = true`); các đoạn thừa tự động đưa vào `timeline_cuts`.
- **Reaction:**
  - Giữ lại luồng thoại gốc (hoặc hạ âm lượng thoại gốc theo cấu hình), chỉ định LLM chèn các câu bình luận ngắn vào các khoảng trống (`gap_ms > 2000`) hoặc sau các cao trào, đánh dấu `speaker_id = "reactor"` để gán giọng đọc riêng biệt.

## 4. Đa nhà cung cấp qua Adapter Pattern
- `OpenAICompatibleAdapter`: dùng `openai` SDK hỗ trợ DeepSeek, OpenRouter, Ollama (`http://localhost:11434/v1`), LM Studio chỉ bằng việc đổi `base_url` và `api_key`.
- `GeminiOfficialAdapter`: dùng SDK **`google-genai`** mới (`from google import genai`), tận dụng `response_mime_type="application/json"` và `response_schema` để ép chuẩn JSON ngay ở tầng giải mã; tên model luôn đọc từ `profile`/`overrides`, cấm ghi cứng tên model lỗi thời.
- `EchoTranslate` (`translate.echo`): plugin không cần mạng (`tgt = f"[{tgt_lang}] {src}"`), đặt `commercial_ok=True, license_verified=True`, chuyên dùng chạy test tự động.
