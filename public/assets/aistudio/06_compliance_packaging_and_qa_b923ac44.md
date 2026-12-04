# Skill 06 — Kiểm thử Tự động (QA Harness), Quản lý Model & Cổng Pháp lý 2 khóa

## 1. Hệ thống Kiểm soát Bản quyền 2 Edition & 2 Khóa
Áp dụng mô hình phòng thủ pháp lý nghiêm ngặt trong `engine/contracts/plugin_registry.py` và `compliance/third_party_licenses.json`:
- Biến môi trường `AUTODUB_EDITION`:
  - `personal` (mặc định khi phát triển/dùng cá nhân): cho phép nạp mọi plugin đã cài đặt.
  - `commercial` (bắt buộc khi đóng gói thương mại): CHỈ cho phép nạp plugin có **`commercial_ok == True` VÀ `license_verified == True`**. Vi phạm sẽ ném `LicenseError`.
- **Nguyên tắc mặc định an toàn:** Mọi plugin bên thứ ba (kể cả `faster-whisper`, `google-genai`, `audio-separator`, `inpaint.ffmpeg`, `tts_vieneu`) khi mới viết đều đặt `license_verified = False`. Chỉ các plugin tự viết (`transcribe.srt`, `translate.echo`, `tts.dummy`) mới mặc định `license_verified = True`. Chủ dự án phải tự đọc đúng file LICENSE của phiên bản code + trọng số model trước khi bật `license_verified = True`.
- **Danh sách cảnh báo pháp lý bắt buộc ghi trong `compliance/third_party_licenses.json`:**
  - `pyVideoTrans`: `GPL-3.0` (`commercial_ok=False`, chỉ tham khảo ý tưởng, tuyệt đối không copy mã nguồn).
  - `VieNeu-TTS`: bản `0.3B` là `CC-BY-NC-4.0` (`commercial_ok=False`); bản `v2 Turbo`/`v3` phải kiểm tra trực tiếp repo gốc trước khi đổi `license_verified`.
  - `F5-TTS`: code `MIT` nhưng trọng số huấn luyện từ Emilia mang `CC-BY-NC-4.0` (`commercial_ok=False`).
  - `ProPainter`: `NTU-S-Lab-1.0-NC` (`commercial_ok=False`).
  - `edge-tts` & `trans_chrome_web`: dùng endpoint/web không chính thức (`commercial_ok=False`, chỉ dùng bản `personal`).
  - `FFmpeg`: chỉ phân phối bản build `LGPL` gọi qua subprocess; cấm đóng gói bản build `--enable-gpl` (`libx264`/`libx265`) trong chế độ `commercial`.

## 2. Script tạo Video Test Giả lập (`tests/make_fixture_video.py`) & Mock E2E
Để kiểm thử toàn bộ pipeline trên bất kỳ máy Windows/CI nào mà không cần mạng, API key hay model AI nặng:
- Dùng FFmpeg tạo video test dài 15 giây: `testsrc2=size=720x1280:rate=30:duration=15` + 3 dòng phụ đề cứng in ở đáy (`drawtext`) đổi mỗi 5 giây + track âm thanh `sine=frequency=220`.
- Chạy `pytest tests/test_pipeline_e2e.py` dùng `overrides={"translate": {"engine": "translate.echo"}, "tts": {"engine": "tts.dummy"}}` để xác minh 5 kịch bản trong dưới 10 giây:
  1. Pipeline dừng đúng tại `Review` (`status == "paused"`).
  2. Sửa tay 1 câu dịch rồi `approve_review()` → `Translate` được bỏ qua (`skipped`), xuất ra `final.mp4` và `final.ass`.
  3. Đoạn thoại quá dài bị gắn đúng cờ `needs_rewrite` kèm `overflow_ms > 0`.
  4. Chạy lại lần nữa khi không đổi gì → toàn bộ 9 stage `skipped` (`ran == []`).
  5. Sửa đúng 1 câu → chỉ `Synthesize`, `Align`, `Compose` chạy lại và TTS chỉ tạo lại đúng 1 file `.wav` (`tạo 1, dùng lại N-1`).

## 3. Trình quản lý tải Model theo nhu cầu (`engine/core/model_manager.py`)
- Không đóng gói model nặng vào bộ cài. Lưu danh mục model trong `runtime/model_catalog.json` gồm: `model_id`, `url`, `size_bytes`, `sha256`, `target_dir`, `license_id`.
- Tải bằng `httpx` streaming hỗ trợ **Resume (`Range` header)** khi rớt mạng, ghi ra file `.part`, đối chiếu `sha256` khớp 100% mới đổi tên sang file chính thức.
- Phát sự kiện tiến độ tải qua WebSocket (`model_download_progress`) về UI.

## 4. Cổng kiểm duyệt bản quyền CI (`scripts/check_compliance.py`)
Chạy tự động trước mỗi lần build thương mại (`--edition commercial`):
1. Quét toàn bộ plugin trong `engine/plugins/`, `extensions/` và `runtime/model_catalog.json`.
2. Xác nhận mọi `license_id` đều tồn tại trong `compliance/third_party_licenses.json` và có file `notice_file` tương ứng trong `compliance/notices/`.
3. Trả về **exit code 1 (chặn build)** nếu phát hiện bất kỳ thành phần đóng gói sẵn nào có `commercial_ok == False` hoặc `license_verified == False`, hoặc binary FFmpeg trong `runtime/bin/` có cờ `--enable-gpl`.

## 5. Bộ 4 bài Acceptance Test bắt buộc trước khi bàn giao
1. **Test đường dẫn tiếng Việt có dấu cách:** Video nguồn đặt tại `C:\Users\Test\Thư mục (mới) #1\Phim Tập 1.mp4` — toàn bộ pipeline (gồm cả `boxblur` vùng mỏng 40px và đốt `.ass`) chạy không lỗi.
2. **Test Cache Reuse:** Sửa đúng 1 câu trong `segments.json` rồi bấm Xuất lại — log xác nhận `Translate` bị skip, `tts_generated = 1`, `hardsub_cache_hit = True`.
3. **Test Crash Recovery:** Dùng `taskkill /F` tắt ngang tiến trình Engine giữa chừng khi đang chạy hàng chờ 3 video — bật lại Engine phải tự chuyển job `running → queued` và tiếp tục từ đúng stage dở dang mà không hỏng `segments.json`.
4. **Test Giải phóng VRAM:** Sau khi chạy xong chuỗi ASR → OCR → Vocal Split → Render, mức VRAM tiến trình Python quay về mức nền (dưới 200 MB).
