# MASTER.md — AutoDub Studio v2 (Project Constitution)

## 1. Mục tiêu & Biên độ hệ thống
Xây dựng **AutoDub Studio**: ứng dụng desktop Windows 10/11 (64-bit) tự động hóa quy trình dịch và lồng tiếng video theo pipeline **9 Stage tuần tự có cache tự động**:
`1. Ingest` → `2. Transcribe (ASR / OCR / SRT)` → `3. Translate (API / Local / Recap / Reaction)` → `4. Review (⏸ Điểm dừng duyệt)` → `5. Separate (Tách nhạc nền)` → `6. Synthesize (Hybrid TTS)` → `7. Align (Khớp thời lượng & lắp track)` → `8. Inpaint (Che/Xoá Hardsub)` → `9. Compose (Trộn âm, đốt .ass & Render)`.

### Nguyên tắc KHÔNG làm (Non-Goals)
- KHÔNG tự huấn luyện model AI hoặc viết lại thuật toán nhận diện/tách giọng/inpainting từ con số 0. Tái sử dụng ý tưởng kiến trúc từ mã nguồn mở (`VideoLingo`, `open-dubbing`, `video-subtitle-extractor`, `video-subtitle-remover`, `HaizFlow`). **Lưu ý pháp lý:** `pyVideoTrans` mang giấy phép `GPL-3.0` — chỉ tham khảo ý tưởng kiến trúc, TUYỆT ĐỐI KHÔNG copy mã nguồn.
- KHÔNG cài chung `PaddlePaddle`, `PyTorch/CUDA` nặng vào môi trường Python lõi của Engine. Lõi Engine phải **Zero-Heavy-Dependency** (lazy import thư viện AI bên trong hàm, kiểm tra bằng `importlib.util.find_spec()`), và mọi extension nặng chạy trong **Isolated Subprocess `.venv`**.
- KHÔNG đóng gói thành phần phi thương mại (`ProPainter`, trọng số `F5-TTS` CC-BY-NC, `VieNeu-TTS 0.3B` CC-BY-NC, endpoint không chính thức như `edge-tts`) hoặc `FFmpeg GPL` (`libx264`/`libx265`) vào bản phân phối `commercial`.

---

## 2. Kiến trúc bất biến (Architectural Invariants)
1. **Tách đôi UI và Engine:**
   - `apps/desktop/`: React + Vite + TypeScript (chạy qua `pywebview`, sẵn sàng bọc Tauri v2 sau). Chỉ xử lý giao diện, Video Player, Timeline cắt đoạn (không render ngay), ROI Canvas và bảng sửa song ngữ.
   - `engine/`: Python 3.11+, FastAPI + WebSockets trên `127.0.0.1`, SQLite Batch Queue (`aiosqlite`), Pydantic v2.
2. **Nguồn sự thật duy nhất (Single Source of Truth):**
   - Mọi trạng thái phân đoạn nằm trong `workspaces/{project_id}/segments.json`; trạng thái cache stage nằm trong `state.json`.
   - Mọi mốc thời gian bắt buộc là **số nguyên mili-giây (`int`, `ms`)**. Tuyệt đối cấm dùng `float` giây làm khóa đồng bộ để tránh sai số tích lũy.
   - Mọi thao tác ghi JSON (`project.json`, `segments.json`, `state.json`, `glossary.json`) phải dùng **Atomic Write** (ghi vào `.tmp` rồi `os.replace()`).
3. **Cache 2 tầng (`Stage.fingerprint` + `Segment Hash`) & Điểm dừng duyệt:**
   - **Tầng Stage:** Mỗi Stage khai báo `version: int` và hàm `fingerprint(ctx)`. Trùng fingerprint với `state.json` và `status == "done"` thì bỏ qua. Luôn tính lại fingerprint **SAU khi `stage.run(ctx)` xong**. Riêng `Translate.fingerprint()` chỉ phụ thuộc `src` và `glossary` (KHÔNG phụ thuộc `tgt`) nên sửa tay bản dịch không bao giờ kích hoạt dịch lại.
   - **Điểm dừng duyệt (`Review` Stage):** Sau `Translate`, nếu `review=True` và `review_approved=False`, Stage ném ngoại lệ `PauseRequested` để pipeline dừng sạch sẽ cho người dùng duyệt/sửa câu trước khi tốn thời gian chạy TTS.
   - **Tầng Segment & ROI:** Mỗi câu TTS lưu tại `cache/04_tts/{input_hash}.wav`; video đã xử lý hardsub lưu tại `cache/05_clean/{roi_hash}.mp4`. Khi bấm **Chỉnh & Xuất lại**, chỉ những câu đổi `input_hash` mới sinh lại TTS.
4. **Hardware Profiles & Override Merging:**
   - Hỗ trợ sẵn 3 cấu hình trong `engine/profiles/{light, balanced, power}.json` được tự động gợi ý theo VRAM GPU (`< 6GB` → `light`, `6–12GB` → `balanced`, `>= 12GB` → `power`), cho phép từng dự án ghi đè chi tiết qua `deep_merge(profile, project.overrides)`.
   - Luôn có sẵn bộ plugin giả không cần model (`translate.echo`, `tts.dummy`) để chạy kiểm thử E2E toàn pipeline trên CI mà không tốn API hay tải model.
5. **Adapter, Lifecycle & Cổng bản quyền 2 khóa:**
   - Mọi plugin kế thừa từ `engine/contracts/plugin_base.py`, bắt buộc có `healthcheck()`, `load(device)`, `unload()` để giải phóng sạch RAM/VRAM (cấm giữ model trong biến tĩnh class mà không giải phóng).
   - Hệ thống chạy theo biến môi trường `AUTODUB_EDITION=personal|commercial`. Ở chế độ `commercial`, `plugin_registry.py` CHỈ cho nạp plugin thỏa mãn đồng thời **`commercial_ok == True` VÀ `license_verified == True`**. Mọi plugin bên thứ ba mặc định khởi tạo `license_verified = False` cho đến khi được xác minh thực tế.

---

## 3. Cấu trúc thư mục chuẩn
```text
autodub-studio/
├── apps/desktop/                       # React + Vite + TypeScript (pywebview / Tauri v2)
├── engine/
│   ├── main.py                         # FastAPI local server + WebSocket
│   ├── cli.py                          # CLI: hardware, plugins, init, run, approve, re-export
│   ├── profiles/                       # light.json, balanced.json, power.json
│   ├── core/                           # config.py (deep_merge), hardware_probe.py, pipeline_runner.py, sync_calculator.py, event_bus.py, model_manager.py
│   ├── contracts/                      # schemas.py, plugin_base.py, plugin_registry.py (2-lock edition gate)
│   ├── stages/                         # base.py (Stage, PauseRequested, digest), ingest.py, transcribe.py, translate.py, review.py, separate.py, synthesize.py, align.py, inpaint.py, compose.py
│   ├── storage/                        # queue_db.py (SQLite + crash recovery), project_store.py (Atomic Write)
│   ├── plugins/                        # mock_testing (echo/dummy), asr_faster_whisper, trans_llm_api, trans_chrome_web, tts_edge, tts_supertonic_onnx, tts_vieneu, vocal_audio_separator, cleaner_ffmpeg, renderer_ffmpeg
│   └── workers/                        # subprocess_bridge.py (NDJSON stdin/stdout)
├── extensions/                         # ocr_paddle/, cleaner_vsr_inpaint/, tts_f5_clone/ (mỗi thư mục 1 .venv riêng)
├── runtime/                            # bin/ (ffmpeg, ffprobe), models/, fonts/, chrome_profiles/
├── compliance/                         # third_party_licenses.json, notices/
├── scripts/                            # check_compliance.py
├── tests/                              # make_fixture_video.py, test_m0_contracts.py, test_align.py, test_pipeline_e2e.py, test_queue.py
└── workspaces/{project_id}/            # project.json, segments.json, state.json, glossary.json, cache/, exports/
```

---

## 4. Luật sắt cho AI Coding Agent (Bắt buộc tuân thủ)
1. **Cấm cắt xén mã:** Không bao giờ viết `// TODO`, `... # rest of code`, hoặc hàm rỗng giả lập. Nếu file quá dài, chia thành module nhỏ rõ ràng và xuất đủ toàn bộ nội dung từng file.
2. **An toàn Windows 100%:**
   - Luôn dùng `pathlib.Path`, mở mọi file text/JSON/SRT/ASS với `encoding="utf-8"`.
   - Mọi lệnh gọi `ffmpeg`/`ffprobe`/worker dùng `subprocess.run(args_list, shell=False)` — cấm nối chuỗi lệnh shell để tránh lỗi dấu cách và ký tự tiếng Việt trong tên file.
   - Thoát ký tự đường dẫn Windows đúng chuẩn khi truyền vào `filter_complex` và dùng bán kính `boxblur` động theo YUV420 (đọc `skills/01_ffmpeg_windows_and_ass.md`).
3. **Khóa phiên bản & API thật:**
   - Pydantic v2 (`model_dump`, `model_validate`, cấm dùng cú pháp v1 như `.dict()`).
   - Google Gemini dùng SDK `google-genai` (cấm dùng `google-generativeai` đã lỗi thời).
   - Tuyệt đối không viết cứng `-c:v libx264` trong plugin lọc/render; luôn lấy encoder đã dò từ `hardware_probe.py` và áp đúng cờ chất lượng cho từng encoder (`h264_nvenc`, `h264_qsv`, `h264_amf`, `libopenh264`).
   - Xử lý bất đồng bộ trong FastAPI: tác vụ nặng (CPU/GPU/FFmpeg) chạy trong worker pool hoặc subprocess, tuyệt đối không chặn event loop.
4. **Cổng tuân thủ giấy phép:** Trước khi đăng ký bất kỳ plugin hoặc model mới nào, phải có mục tương ứng trong `compliance/third_party_licenses.json` với `code_license_spdx`, `weights_license_spdx`, `commercial_ok`, và `license_verified` tách biệt.

---

## 5. Lộ trình triển khai bắt buộc (Vertical Slices — M0 đến M5)
**Quy tắc tiến độ:** Chỉ triển khai ĐÚNG 1 Milestone mỗi phiên. Sau khi xuất code, luôn kèm lệnh kiểm thử tự động (Verification Gate) để người dùng chạy trên Windows. Không chuyển Milestone nếu Gate chưa xanh.

- **M0 — Khung lõi, Profiles, Hợp đồng dữ liệu & Cổng pháp lý:**
  - Tạo cây thư mục, `pyproject.toml`, `requirements-core.txt`, `engine/profiles/{light,balanced,power}.json`, `engine/core/config.py` (`deep_merge`), `engine/contracts/schemas.py`, `engine/contracts/plugin_base.py`, `engine/contracts/plugin_registry.py` (cổng 2 khóa `commercial_ok && license_verified` + lazy discovery), `engine/storage/project_store.py` (Atomic Write), `engine/core/hardware_probe.py`, `compliance/third_party_licenses.json`, `tests/make_fixture_video.py`, và `tests/test_m0_contracts.py`.
  - *Gate M0:* `pytest tests/test_m0_contracts.py` đạt 100%, phát hiện đúng FFmpeg & hardware encoder, test cổng `commercial` chặn thành công plugin `license_verified=False`.
- **M1 — Trục Pipeline 9-Stage & CLI End-to-End (Chưa có UI):**
  - Cài `engine/stages/` đủ 9 stage (`fingerprint` + `Stage.version` + `Review`/`PauseRequested`), bộ mock `translate.echo` & `tts.dummy` cho CI, cùng bộ plugin thật `asr_faster_whisper` (+ Silero VAD), `trans_llm_api` (dịch 2 vòng JSON có ID + Glossary), `tts_edge`, `sync_calculator` (hàm thuần `plan_fit` + `assemble_track` stdlib + trim silence + loudnorm), `cleaner_ffmpeg` (`drawbox`/`boxblur` động YUV420/`delogo`/`pixelate`), `renderer_ffmpeg` (`pysubs2` `.ass` + hardware encode), và `engine/cli.py`.
  - *Gate M1:* Chạy `pytest tests/test_align.py tests/test_pipeline_e2e.py` xanh 100% bằng `echo`/`dummy` (kiểm chứng dừng ở `Review`, sửa 1 câu không dịch lại, TTS chỉ tạo lại đúng 1 đoạn), sau đó chạy thử CLI thật trên video fixture 15 giây.
- **M2 — FastAPI Server, SQLite Batch Queue (Crash Recovery) & WebSocket:**
  - Dựng `engine/main.py`, `engine/storage/queue_db.py` (tự động khôi phục job bị kẹt ở `running` về `queued` khi khởi động lại Engine), API quản lý project/segments/queue/review, WebSocket stream log và tiến độ theo thời gian thực.
  - *Gate M2:* `pytest tests/test_queue.py` xanh + test nạp 3 video vào hàng chờ, `taskkill /F` ở video thứ 2, bật lại engine và xác nhận hệ thống tự khôi phục và chạy tiếp đúng stage dở dang.
- **M3 — Giao diện Desktop UI (React + Vite + pywebview):**
  - Video Player đồng bộ timestamp (ms), Timeline cắt đoạn (`timeline_cuts`), Canvas vẽ khung ROI che/OCR phụ đề và vị trí logo, bảng sửa song ngữ tô màu cảnh báo `needs_rewrite`/`overflow`, nút "Duyệt & Tiếp tục" và "Chỉnh & Xuất lại", màn hình hàng chờ và cài đặt style phụ đề `.ass`.
  - *Gate M3:* Mở app trên Windows, kéo khung ROI trên video thật, sửa 2 câu dịch trên bảng song ngữ và bấm xuất lại ra video khớp đúng tọa độ ROI và font tiếng Việt.
- **M4 — Mở rộng Offline & Chế độ nội dung nâng cao:**
  - Tích hợp `vocal_audio_separator` (ONNX), `tts_supertonic_onnx` (và adapter tùy chọn `tts_vieneu` bị khóa `license_verified=False` cho bản thương mại), `extensions/ocr_paddle` (subprocess `.venv` riêng theo luồng VSE có nhận tọa độ ROI), chế độ `Recap` (`keep_ranges`) và `Reaction`.
  - *Gate M4:* Chạy hoàn toàn offline (ngắt mạng) với ASR/OCR + Supertonic TTS + Vocal Split; kiểm tra `unload()` và tắt subprocess đưa VRAM về mức nền sau mỗi bước.
- **M5 — Plugin tùy chọn & Đóng gói phát hành:**
  - Tích hợp `extensions/cleaner_vsr_inpaint` (STTN/LaMa chạy trong `.venv` riêng + nhận đúng tham số ROI), `trans_chrome_web` (Patchright + `selectors.json` rời, `commercial_ok=False`), trình tải model theo checksum SHA-256, và `scripts/check_compliance.py`.
  - *Gate M5:* Chạy bộ kiểm thử hồi quy toàn phần + kiểm tra compliance chặn thành công các thành phần `commercial_ok=False` hoặc `license_verified=False` hoặc FFmpeg GPL.

---

## 6. Giao thức báo cáo & Sửa lỗi
Khi người dùng gửi stack trace, compiler log hoặc ảnh lỗi:
1. Chẩn đoán chính xác nguyên nhân gốc rễ (tối đa 5 dòng), không đoán mò.
2. Nêu rõ danh sách file cần sửa.
3. Xuất đầy đủ nội dung các hàm/file bị thay đổi kèm 1 lệnh test cụ thể để tái hiện và xác nhận đã hết lỗi.
