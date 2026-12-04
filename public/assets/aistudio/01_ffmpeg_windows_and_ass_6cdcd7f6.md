# Skill 01 — FFmpeg trên Windows, Phụ đề ASS & Hardware Acceleration

## 1. Quy tắc thoát đường dẫn Windows trong FFmpeg `filter_complex`
Trên Windows, đường dẫn dạng `D:\Videos\sub.ass` sẽ gây lỗi cú pháp bộ lọc `ass=` hoặc `subtitles=` vì ký tự `:` và `\`.
Bắt buộc dùng hàm chuẩn hóa sau trước khi đưa vào `filter_complex`:
```python
from pathlib import Path

def escape_ffmpeg_filter_path(path: Path) -> str:
    # Chuyển về POSIX slash, sau đó thoát dấu ':' ổ đĩa và dấu nháy đơn
    posix = path.resolve().as_posix()
    return posix.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
```
Ví dụ kết quả hợp lệ: `ass='D\:/Workspaces/proj_01/exports/sub.ass'`.

## 2. Dò Hardware Encoder & Cờ chất lượng chuẩn LGPL (Không viết cứng `libx264`)
Chạy `ffmpeg -hide_banner -encoders` và kiểm thử mã hóa 1 khung hình giả (`nullsrc=s=160x120:d=0.1`, 1 frame) theo thứ tự ưu tiên và **áp đúng bộ cờ chất lượng cho từng encoder** (tránh lỗi chỉ truyền `-crf` cho `libx264` mà bỏ rơi `h264_nvenc`):

| Ưu tiên | Encoder | Loại phần cứng | Cờ chất lượng chuẩn | Bản quyền |
|---|---|---|---|---|
| 1 | `h264_nvenc` | NVIDIA GPU | `-c:v h264_nvenc -preset p4 -rc vbr -cq 23 -b:v 0` | LGPL-compatible |
| 2 | `h264_qsv` | Intel QuickSync | `-c:v h264_qsv -preset medium -global_quality 23` | LGPL-compatible |
| 3 | `h264_amf` | AMD GPU | `-c:v h264_amf -quality balanced -rc cqp -qp_i 23 -qp_p 23` | LGPL-compatible |
| 4 | `libopenh264` | CPU Fallback | `-c:v libopenh264 -b:v 4M` | BSD (không dính GPL) |

- Lưu kết quả dò vào `hardware_probe.py` để dùng chung cho cả bước `inpaint` (`cleaner_ffmpeg`) lẫn bước `compose` (`renderer_ffmpeg`).
- Khi không cần đốt phụ đề, không đổi tốc độ/lật gương và không chèn logo, dùng `-c:v copy` để xuất tức thì.

## 3. Bộ lọc xử lý phụ đề cứng nhanh (`cleaner_ffmpeg`) — Đã vá lỗi YUV420
Cho danh sách vùng chọn `rois = [(x, y, w, h, start_ms, end_ms)]`:
- **`boxblur` (làm mờ — QUAN TRỌNG):** Trong hệ màu `yuv420p`, mặt phẳng màu (chroma U/V) chỉ có kích thước bằng **một nửa** khung gốc, và `boxblur` bắt buộc bán kính `r <= min(chroma_w, chroma_h) / 2`. Nếu viết cứng `boxblur=10:2` sẽ văng lỗi ngay khi hộp phụ đề mỏng (VD cao 40px). Bắt buộc tính bán kính động:
  ```python
  radius = max(1, min(20, min(w, h) // 4 - 1))
  eff = f"crop={w}:{h}:{x}:{y},boxblur={radius}:2"
  ```
- **`delogo` (đắp nền kề):** `delogo=x={x}:y={y}:w={w}:h={h}:show=0`. Bắt buộc kẹp tọa độ biên (`x = max(1, x)`, `y = max(1, y)`, `w = min(w, width - x - 1)`, `h = min(h, height - y - 1)`) để FFmpeg không báo lỗi tràn khung.
- **`drawbox` (trám màu nền):** Trích màu trung vị (median RGB) từ viền 4px xung quanh ROI bằng OpenCV/NumPy (hoặc màu đen `0x000000` nếu chế độ hộp đen), áp `drawbox=x={x}:y={y}:w={w}:h={h}:color=0x{RRGGBB}@1.0:t=fill`.
- **`pixelate` (khảm pixel):** Đảm bảo kích thước thu nhỏ ít nhất 2px: `pw = max(2, w // 16)`, `ph = max(2, h // 16)` → `crop={w}:{h}:{x}:{y},scale={pw}:{ph}:flags=area,scale={w}:{h}:flags=neighbor`.
- Nếu `start_ms` và `end_ms` khác `None`, gắn thêm `:enable='between(t,{start_ms/1000:.3f},{end_ms/1000:.3f})'`.

## 4. Quy tắc `atempo` & `setpts` không lỗi biên
- Bộ lọc `atempo` chấp nhận dải `[0.5, 2.0]`. Luôn viết hàm `build_atempo_chain(speed: float) -> str` nối chuỗi nhiều bộ lọc khi `speed > 2.0` hoặc `speed < 0.5` (VD: `2.4` → `atempo=2.0,atempo=1.2`).
- Để giữ độ tự nhiên cho tiếng Việt, luôn giới hạn `max_atempo = 1.25` theo cấu hình `sync_policy`.
- Khi làm chậm đoạn video cục bộ cho khớp thoại: `setpts={factor:.4f}*PTS`. Luôn chuẩn hóa khung hình đầu ra bằng `-fps_mode cfr -r {source_fps}` khi nối các đoạn có `setpts` khác nhau.

## 5. Sinh phụ đề `.ass` tiếng Việt với `pysubs2`
- Luôn khai báo `PlayResX = video_width` và `PlayResY = video_height` để kích thước chữ và `margin_v` khớp tuyệt đối 1:1 với preview trên Canvas UI.
- Màu trong `.ass` dùng thứ tự **`&HAABBGGRR`** (Alpha-Blue-Green-Red, NGƯỢC với RGB). Luôn viết hàm chuyển đổi `hex_rgb_to_ass(hex_rgb, alpha_float)`.
- Hiệu ứng Neon: đặt `BorderStyle = 1`, `Outline = 3`, `Shadow = 0`, kèm thẻ ghi đè `{\blur6\3c&H...&}` trên lớp viền phát sáng.
- Đảm bảo font hỗ trợ đầy đủ dấu tiếng Việt (`Montserrat`, `Be Vietnam Pro`, `Roboto`) được đặt trong `runtime/fonts/` và truyền tham số `fontsdir='...'` (đã qua `escape_ffmpeg_filter_path`) vào bộ lọc `ass=`.
