# Skill 04 — Subprocess Worker Protocol, OCR (VSE) & Cô lập VRAM

## 1. Giao thức JSON-RPC qua stdin/stdout (`engine/workers/subprocess_bridge.py`)
Mọi plugin trong `extensions/` chạy trong **`.venv` riêng** — TUYỆT ĐỐI KHÔNG gọi bằng `sys.executable` của môi trường lõi (sẽ gây xung đột thư viện Paddle/PyTorch/CUDA). Phải đọc đường dẫn thực thi từ `plugin.json` (`venv_python`, VD: `.venv/Scripts/python.exe`).

Giao tiếp qua từng dòng JSON kết thúc bằng `\n` (NDJSON):
- **Engine gửi vào `stdin`:**
  `{"cmd": "run", "task_id": "t1", "payload": {"video_path": "...", "rois": [...], "options": {...}}}`
- **Worker ghi ra `stdout` (CHỈ JSON, mọi log rác của thư viện chuyển hướng về `stderr`):**
  - Cập nhật tiến độ: `{"type": "progress", "percent": 45.0, "message": "Đang OCR khung hình 450/1000"}`
  - Trả kết quả: `{"type": "result", "ok": true, "data": [...]}`
  - Báo lỗi: `{"type": "error", "code": "OOM_VRAM", "message": "...", "traceback": "..."}`
- **Bắt buộc ở đầu mọi `worker.py`:** Chuyển hướng `sys.stdout` của thư viện bên thứ ba (Paddle, Torch, ONNX) sang `sys.stderr`, chỉ dùng một handle riêng `protocol_out = os.fdopen(dup_fd, "w")` để ghi NDJSON sạch, tránh vỡ parser do log `INFO:` của PaddleOCR.

## 2. Quản lý VRAM nghiêm ngặt (Chống OOM khi chạy nối tiếp)
- Cấm lưu giữ model nặng vô thời hạn trong biến tĩnh cấp class mà không có cơ chế giải phóng.
- Không bao giờ giữ đồng thời 2 model nặng trong VRAM.
- Với plugin chạy `IN_PROCESS` (`faster-whisper`, `audio-separator`, `tts_supertonic_onnx`): sau khi Stage kết thúc, Pipeline bắt buộc gọi `plugin.unload()` → xóa reference (`self._model = None`), gọi `gc.collect()` và (nếu có PyTorch) `torch.cuda.empty_cache()`.
- Với plugin chạy `SUBPROCESS_VENV` (`ocr_paddle`, `cleaner_vsr_inpaint`, `tts_f5_clone`): sau khi nhận gói `result`, gửi `{"cmd": "shutdown"}` và chờ tiến trình thoát hẳn (tối đa 5 giây trước khi `terminate()`) để Windows thu hồi 100% VRAM.

## 3. Luồng OCR phụ đề cứng tốc độ cao có ROI (Kế thừa `video-subtitle-extractor`)
Trong `extensions/ocr_paddle/worker.py`:
1. Bắt buộc nhận danh sách `rois` từ payload (chỉ khi `rois` rỗng mới fallback về 25% đáy khung hình kèm cảnh báo). Không bao giờ chạy OCR toàn màn hình mặc định.
2. Đọc video bằng `cv2.VideoCapture`, chỉ trích xuất tại tần suất mẫu `fps_sample = 3` (bỏ qua 90% khung hình dư thừa trên video 30fps).
3. **Lọc khung hình trùng lặp (Frame Diff):** Chuyển vùng ROI sang ảnh xám, thu nhỏ còn chiều rộng 200px, tính sai khác tuyệt đối trung bình (MAD) với khung hình trước đó. Nếu `MAD < 4.5` → bỏ qua, gán cùng kết quả chữ với khung trước.
4. Đưa các khung hình thay đổi qua `PaddleOCR(use_angle_cls=False, lang=source_lang)`.
5. **Gom đoạn timestamp (`int ms`):** Dùng `rapidfuzz.fuzz.ratio` so sánh 2 khung hình liên tiếp; nếu độ tương đồng lớn hơn `85%`, gộp chung thành một `RawUtterance(start_ms, end_ms, text)` và chọn phiên bản chữ có độ tin cậy (`confidence`) cao nhất làm đại diện. Loại bỏ đoạn nhiễu có thời lượng dưới `250ms`.

## 4. Tách nhạc nền, ASR, Inpainting & TTS Local
- **Tách nhạc nền (`vocal_audio_separator`):** Dùng `audio-separator` với `UVR-MDX-NET-Inst_HQ_3.onnx`, chọn provider theo thứ tự `CUDAExecutionProvider` → `DmlExecutionProvider` (DirectML cho AMD/Intel) → `CPUExecutionProvider`. Nhận diện stem linh hoạt theo thẻ `(vocals)` / `(instrumental)` (không phân biệt hoa thường) và báo lỗi rõ danh sách file sinh ra nếu không khớp.
- **ASR (`asr_faster_whisper`):** Bắt buộc bật `vad_filter=True` (Silero VAD) và `condition_on_previous_text=False`; quy đổi toàn bộ `s.start`, `s.end` sang `int(round(t * 1000))` ngay tại tầng Extractor.
- **Inpainting AI (`extensions/cleaner_vsr_inpaint`):** Worker nhận rõ tọa độ `rois = [(x, y, w, h)]` và truyền mặt nạ mask tương ứng vào `STTN` (phim người thật) hoặc `LaMa` (hoạt hình). Chặn `ProPainter` ở chế độ `commercial`.
- **TTS Local (`Supertonic` ONNX / `VieNeu-TTS` tùy chọn):** Kiểm tra `supported_languages` trước khi chạy. Với `VieNeu-TTS`, bắt buộc giữ `license_verified=False` cho đến khi xác minh giấy phép đúng phiên bản model (bản `0.3B` là `CC BY-NC 4.0`).
