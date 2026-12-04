# Skill 05 — Tự động hóa Chrome Profile (Không API Key) Có Khả năng Phục hồi

## 1. Nguyên tắc kiến trúc & Pháp lý
Chế độ dùng Google AI Studio / Gemini qua trình duyệt Chrome (`trans_chrome_web`) là **plugin tùy chọn cho bản cá nhân** (`commercial_ok=False`), KHÔNG phải bộ dịch duy nhất. Phải triển khai chung interface `BaseTranslator` với `trans_llm_api`.

## 2. Quản lý Hồ sơ Chrome bền vững (Persistent Profile)
- Dùng `patchright` (hoặc `playwright`) gọi `launch_persistent_context(user_data_dir=profile_dir, channel="chrome", headless=False)`.
- **Tuyệt đối không** dùng chung thư mục `User Data` gốc của Chrome cá nhân người dùng (dễ khóa file SQLite và xung đột phiên). Tạo hồ sơ tách biệt trong `runtime/chrome_profiles/{profile_name}/`.
- Cung cấp 2 chế độ mở:
  1. `open_for_manual_login(profile_name, target_url)`: mở trình duyệt bình thường để người dùng tự đăng nhập Google và bấm tắt toàn bộ thông báo/chính sách lần đầu.
  2. `run_translation_session(...)`: tái sử dụng cookie đã lưu để gửi từng batch JSON gắn ID (tuân thủ Skill 03).

## 3. Tách DOM Selectors ra file cấu hình rời (`selectors.json`)
Cấm viết cứng CSS/XPath selector trong code Python. Lưu toàn bộ trong `engine/plugins/trans_chrome_web/selectors.json`:
```json
{
  "schema_version": "1.0",
  "targets": {
    "google_ai_studio": {
      "url": "https://aistudio.google.com/prompts/new_chat",
      "login_check_selectors": ["a[href*='accounts.google.com']", "button:has-text('Sign in')"],
      "dismiss_popups": ["button:has-text('Got it')", "button:has-text('Dismiss')", "button[aria-label='Close']"],
      "prompt_input": ["textarea[aria-label*='prompt']", "div[contenteditable='true']"],
      "submit_button": ["button[aria-label='Run']", "button:has-text('Run')"],
      "generating_indicator": ["button:has-text('Stop')"],
      "response_blocks": ["ms-chat-turn[data-turn-role='Model']", ".model-response-text"]
    }
  }
}
```
- Mỗi phần tử là **mảng fallback selector** (thử lần lượt từ đầu đến cuối).
- Hỗ trợ cơ chế cập nhật file `selectors.json` từ URL cấu hình mà không cần cài lại phần mềm.

## 4. Chống treo, Chống kẹt phiên & Phục hồi
1. Trước mỗi batch, chạy vòng lặp tự động bấm `dismiss_popups` (tối đa 3 giây).
2. Kiểm tra `login_check_selectors`: nếu phát hiện bị đăng xuất hoặc gặp Captcha → **tạm dừng job (ném `PauseRequested` với trạng thái `WAITING_USER_ACTION`)**, bật thông báo UI yêu cầu người dùng xử lý thủ công trên cửa sổ Chrome đang mở rồi bấm "Tiếp tục", không lặp vô hạn gây khóa tài khoản.
3. Giãn cách thời gian tự nhiên giữa các batch (`random.uniform(2.5, 5.0)` giây) và giới hạn tối đa 2 tab song song mỗi hồ sơ để tránh kích hoạt giới hạn tốc độ (429 / Too many requests).
4. Áp dụng timeout cứng 90 giây cho mỗi batch; nếu quá hạn, chụp ảnh màn hình lỗi vào `workspaces/{project_id}/logs/chrome_err_{ts}.png` để debug ngay.
