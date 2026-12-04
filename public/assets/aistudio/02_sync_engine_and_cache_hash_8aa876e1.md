# Skill 02 — Cache 2 tầng (Stage Fingerprint + Segment Hash), Sync Engine & Crash Recovery

## 1. Kiến trúc Cache 2 tầng (Kết hợp `Stage.fingerprint` và Hash từng đoạn)
### Tầng 1 — Stage Fingerprint (`engine/stages/base.py` & `state.json`)
- Mỗi Stage kế thừa `Stage` khai báo `name: str`, `version: int = 1` và cài đặt `fingerprint(ctx) -> str` dùng hàm `digest(*parts)` (SHA-256 rút gọn). Tăng `version` sẽ tự động vô hiệu cache cũ của riêng Stage đó.
- Trước khi chạy Stage, kiểm tra `state["stages"][stage.name]`: nếu `not forcing and prev["status"] == "done" and prev["fp"] == fp` → bỏ qua (`skipped`).
- **Quy tắc bắt buộc:** Sau khi `stage.run(ctx)` hoàn tất, phải tính lại `st.fingerprint(ctx)` rồi mới lưu vào `state.json` (vì chính Stage có thể thay đổi dữ liệu ảnh hưởng tới fingerprint, VD `Translate` reset `review_approved = False`).
- **Tách phụ thuộc để không dịch lại:** `Translate.fingerprint()` CHỈ băm `src_lang`, `tgt_lang`, `profile["translate"]`, `glossary.json` và trường `source.text` của các segment — tuyệt đối KHÔNG băm `translation.text`. Do đó, khi người dùng sửa bản dịch bằng tay, `Translate` được bỏ qua và chỉ `Synthesize → Align → Compose` chạy lại.
- **Điểm dừng duyệt (`Review` Stage):** Nằm ngay sau `Translate`. Nếu `settings.review == True` và `state.review_approved == False`, Stage ném `PauseRequested("Chờ duyệt bản dịch")`. Pipeline ghi `status="paused"` và dừng sạch sẽ mà không báo lỗi.

### Tầng 2 — Cache từng câu TTS & từng ROI Hardsub
- **TTS Segment Hash (`input_hash`):**
  `sha256(json.dumps({"text": seg.translation.text.strip(), "plugin": seg.tts.plugin_id, "voice": seg.tts.voice_id, "speed": round(seg.tts.base_speed, 3), "pitch": seg.tts.pitch}, sort_keys=True, ensure_ascii=False))[:16]`
  → Nếu `cache/04_tts/{input_hash}.wav` đã tồn tại và lớn hơn 44 bytes (header WAV hợp lệ), BỎ QUA gọi TTS và chỉ đọc `actual_duration_ms`.
- **Hardsub Clean Hash (`roi_hash`):**
  `sha256(json.dumps({"media_sha": source.sha256, "cuts": timeline_cuts, "plugin": hardsub.plugin_id, "method": hardsub.method, "rois": hardsub.rois}, sort_keys=True))[:16]`
  → Nếu `cache/05_clean/{roi_hash}.mp4` đã tồn tại, BỎ QUA lọc/inpainting.

## 2. Chuẩn hóa audio TTS trước khi đo thời lượng
Audio sinh từ Edge-TTS, Supertonic hoặc VieNeu thường có khoảng lặng thừa 150–400ms ở hai đầu (gây tăng tốc oan nếu đo nguyên file).
1. Cắt khoảng lặng đầu/cuối bằng bộ lọc FFmpeg `silenceremove` (ngưỡng `-42dB`, giữ lại đệm `30ms` hai đầu) trước khi đo `actual_duration_ms`.
2. Chuẩn hóa mọi đầu ra TTS ngay sau khi tạo về cùng định dạng **`WAV mono PCM16 24000 Hz`** (hoặc `48000 Hz` thống nhất toàn dự án qua hằng số `AUDIO_SR`) kèm chuẩn hóa âm lượng về `-16 LUFS` để tránh câu to câu nhỏ.

## 3. Thuật toán Đồng bộ thuần `plan_fit()` (4 chế độ, đơn vị `int ms`)
Tách toàn bộ logic lập kế hoạch thành **hàm thuần** trong `engine/core/sync_calculator.py` (không đụng file hệ thống, dễ viết unit test chạy tức thì).
Với phân đoạn `i` có `slot_ms = end_ms - start_ms` và `tts_ms = actual_duration_ms`:

1. **`pad` (Vừa khít — `tts_ms <= slot_ms`):**
   `applied_atempo = 1.0`, `applied_video_pts = 1.0`, `warning = None`.
2. **`speed` (Vượt nhẹ — `1.0 < tts_ms / slot_ms <= max_atempo`):**
   Đặt `applied_atempo = round(tts_ms / slot_ms, 4)` (tối đa `1.25`), `applied_video_pts = 1.0`.
3. **`borrow` (Mượn khoảng lặng kế tiếp):**
   Tính khoảng trống tới câu kế tiếp: `gap_ms = max(0, next_start_ms - end_ms - min_gap_ms)` (mặc định `min_gap_ms = 80`, `max_borrow_ms = 600`).
   Đặt `avail_ms = slot_ms + min(max_borrow_ms, gap_ms)`. Nếu `tts_ms / avail_ms <= max_atempo` → dùng chế độ `borrow` với `applied_atempo = max(1.0, round(tts_ms / avail_ms, 4))`.
4. **`needs_rewrite` / `video_slowed` (Vẫn tràn thoại):**
   - Nếu `llm_shorten_on_overflow == True` và `shorten_attempts < 1`: gọi LLM rút gọn câu dịch xuống khoảng `int(len(text) * (avail_ms * max_atempo / tts_ms) * 0.92)` ký tự, sinh lại TTS và chạy lại `plan_fit`.
   - Nếu vẫn tràn và `allow_video_slowdown == True`: giữ `applied_atempo = max_atempo`, đặt `applied_video_pts = min(required_pts, max_video_slowdown)` (tối đa `1.35`) và gắn `warning = "video_slowed_to_fit_tts"`.
   - Nếu không bật làm chậm video hoặc vẫn vượt trần: gắn `mode = "needs_rewrite"`, ghi `overflow_ms`, áp fade-out 40ms tại mốc `limit_ms` (tránh cắt cụt đột ngột gây tiếng tách) và tô vàng trên UI để người dùng tự rút gọn câu.

## 4. Lắp ráp Track giọng đọc không cần `numpy` (`assemble_track`)
Khi không có phân đoạn nào dùng `applied_video_pts > 1.0`:
- Sau khi áp `atempo` cho từng câu cần tăng tốc, ghép toàn bộ track giọng lồng tiếng (`dub_track.wav`) trực tiếp bằng thư viện chuẩn Python **`array.array("h")` + `wave`** (không phụ thuộc `numpy`/`soundfile` ở lõi và nhanh hơn `amix` của FFmpeg gấp 10 lần, không vỡ khi video có trên 500 câu thoại).
- Cộng tín hiệu tại đúng offset `int(start_ms * AUDIO_SR // 1000)` có chống vỡ tiếng (clipping trong `[-32768, 32767]`).
- Ở bước `Compose`, chỉ cần 1 lệnh FFmpeg trộn `dub_track.wav` + `bgm.wav` (có bù hệ số `volume=N` khi dùng `amix` hoặc cân bằng mức dB) + `clean_video` + `subtitles.ass`.

## 5. Phục hồi sau sự cố cho SQLite Batch Queue (`engine/storage/queue_db.py`)
- Luôn chạy tối đa `parallel_jobs = 1` cho cấu hình mặc định để tránh tranh chấp VRAM.
- **Bắt buộc khi khởi động Engine (`recover_interrupted_jobs()`):** Thực thi ngay câu lệnh SQL:
  `UPDATE jobs SET status = 'queued', detail = 'recovered_after_crash' WHERE status = 'running'`
  Nhờ kết hợp với `Stage.fingerprint` + `Atomic Write`, job bị tắt ngang sẽ lập tức chạy lại từ đúng Stage bị ngắt mà không mất các Stage đã hoàn tất trước đó.
