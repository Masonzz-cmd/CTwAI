# AutoDub Studio v2 — Windows 10/11 64-bit Runbook

Hướng dẫn chạy kiểm chứng và khởi động ứng dụng ngay sau khi tải tệp ZIP từ Google AI Studio về máy Windows 10/11 64-bit.

## Yêu cầu trước khi chạy

- **Windows 10/11 64-bit** (có Microsoft Edge WebView2 Runtime — mặc định có sẵn trên Windows 10/11).
- **Python 3.11+ (64-bit)** trong `PATH` hoặc có `py -3.11`.
- **Node.js 20+ (LTS)** và **npm** trong `PATH`.
- **FFmpeg & FFprobe** trong `runtime\bin\` hoặc `PATH`.
  - Lưu ý bản quyền: dùng FFmpeg **LGPL** (không có `--enable-gpl`, `--enable-libx264`, `--enable-libx265`) khi chạy chế độ `AUTODUB_EDITION=commercial`.

---

## Đúng 3 lệnh PowerShell sau khi giải nén ZIP

Mở **PowerShell** tại thư mục gốc dự án (nơi chứa `pyproject.toml`) và chạy lần lượt:

```powershell
# 1. Kiểm tra Python/Node/FFmpeg, tạo .venv, cài lõi + pytest + pywebview, và build apps/desktop
.\scripts\windows_bootstrap.ps1

# 2. Chạy toàn bộ bộ kiểm chứng từ nhẹ đến nặng và ghi báo cáo vào logs\windows_gate_report.txt
.\scripts\run_all_gates.ps1

# 3. Khởi chạy ứng dụng Desktop (pywebview + FastAPI tự tìm cổng trống trên 127.0.0.1)
.\scripts\run_desktop.ps1
```

> Nếu Windows PowerShell chặn chạy script cục bộ do chính sách ExecutionPolicy, chạy 1 lần cho phiên hiện tại trước lệnh số 1:
> `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`

---

## Kiểm thử rời từng Plugin AI thật (sau khi bộ Gate lõi đã PASS)

Cài nhóm optional dependencies tương ứng (ví dụ `pip install -e ".[asr]"`, `pip install -e ".[tts-edge]"`, hoặc chạy `.\scripts\setup_ocr_paddle_venv.ps1` cho PaddleOCR), sau đó chạy smoke test có kiểm soát:

```powershell
# Chọn 1 trong 6 plugin: faster_whisper | gemini | edge_tts | audio_separator | ocr_paddle | chrome_web
.\scripts\smoke_test_real_plugins.ps1 -Plugin edge_tts
.\scripts\smoke_test_real_plugins.ps1 -Plugin faster_whisper
.\scripts\smoke_test_real_plugins.ps1 -Plugin gemini
.\scripts\smoke_test_real_plugins.ps1 -Plugin audio_separator
.\scripts\smoke_test_real_plugins.ps1 -Plugin ocr_paddle

# Với Chrome Web (chỉ bản personal): mở trình duyệt đăng nhập thủ công lần đầu
.\scripts\smoke_test_real_plugins.ps1 -Plugin chrome_web -ManualLogin
```

---

## Ghi chú kiểm tra báo cáo & tuân thủ thương mại

- Toàn bộ kết quả chi tiết của `run_all_gates.ps1` được lưu ở `logs\windows_gate_report.txt`.
- Ở trạng thái mặc định ngay sau khi tải về, `check_compliance.py --edition personal` sẽ **PASS** (`exit 0`), còn `check_compliance.py --edition commercial` sẽ chủ động **CHẶN** (`exit 1`) cho tới khi bạn:
  1. Thay 8 bản tóm tắt mẫu trong `compliance\notices\*.txt` bằng nguyên văn `LICENSE` / `NOTICE` từ kho nguồn chính thức.
  2. Điền đúng mã băm thực tế (`Get-FileHash -Algorithm SHA256`) và đặt `"verified": true` trong `runtime\model_catalog.json`.
  3. Đặt bản FFmpeg **LGPL** vào `runtime\bin\ffmpeg.exe` và chạy kiểm tra cuối với `.\scripts\run_all_gates.ps1 -StrictCommercial`.
