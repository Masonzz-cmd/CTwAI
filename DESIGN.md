---
schema: design.md/v1-alpha
name: AutoDub Studio Light Design System
version: "1.0.0"
updated: "2026-12-01"
colors:
  canvas: "#F6F7FB"
  surface: "#FFFFFF"
  surface_subtle: "#F8FAFC"
  surface_stage: "#EEF2F7"
  border: "#E2E8F0"
  border_strong: "#CBD5E1"
  text_primary: "#0F172A"
  text_secondary: "#64748B"
  text_muted: "#475569"
  text_on_accent: "#FFFFFF"
  accent: "#2563EB"
  accent_hover: "#1D4ED8"
  accent_soft: "#EFF6FF"
  accent_border: "#BFDBFE"
  success: "#047857"
  success_soft: "#ECFDF5"
  success_border: "#A7F3D0"
  warning: "#B45309"
  warning_soft: "#FFFBEB"
  warning_border: "#FDE68A"
  danger: "#BE123C"
  danger_soft: "#FFF1F2"
  danger_border: "#FECDD3"
  video_caption_bg: "rgba(15, 23, 42, 0.84)"
  video_caption_border: "rgba(255, 255, 255, 0.16)"
  video_caption_text: "#F8FAFC"
  video_caption_accent: "#93C5FD"
  video_vector_gold: "#F59E0B"
  video_vector_cyan: "#38BDF8"
  video_vector_emerald: "#34D399"
  video_vector_rose: "#FB7185"
typography:
  font_sans: '"Be Vietnam Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif'
  font_mono: '"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
  scale:
    xs: { size: "11px", line_height: "1.45", weight: 500, letter_spacing: "0.01em" }
    sm: { size: "12px", line_height: "1.5", weight: 500, letter_spacing: "0em" }
    base: { size: "13.5px", line_height: "1.55", weight: 400, letter_spacing: "-0.005em" }
    md: { size: "14px", line_height: "1.5", weight: 600, letter_spacing: "-0.01em" }
    lg: { size: "16px", line_height: "1.4", weight: 600, letter_spacing: "-0.015em" }
    xl: { size: "20px", line_height: "1.3", weight: 700, letter_spacing: "-0.02em" }
    video_kicker: { size: "14px", line_height: "1.2", weight: 700, letter_spacing: "0.06em" }
    video_title: { size: "34px", line_height: "1.15", weight: 700, letter_spacing: "-0.02em" }
    video_caption: { size: "24px", line_height: "1.38", weight: 600, letter_spacing: "-0.005em" }
    video_metric: { size: "15px", line_height: "1.2", weight: 600, letter_spacing: "0.01em" }
spacing:
  unit: "4px"
  scale:
    1: "4px"
    2: "8px"
    3: "12px"
    4: "16px"
    5: "20px"
    6: "24px"
    8: "32px"
    10: "40px"
radius:
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "20px"
  pill: "9999px"
elevation:
  none: "none"
  xs: "0 1px 2px rgba(15, 23, 42, 0.04)"
  card: "0 2px 12px rgba(15, 23, 42, 0.04)"
  raised: "0 6px 20px rgba(15, 23, 42, 0.08)"
  accent: "0 4px 12px rgba(37, 99, 235, 0.24)"
motion:
  durations:
    instant: "0ms"
    fast: "140ms"
    normal: "220ms"
    slow: "360ms"
  easings:
    standard: "cubic-bezier(0.2, 0, 0, 1)"
    out_expo: "cubic-bezier(0.16, 1, 0.3, 1)"
    spring_soft: "cubic-bezier(0.22, 1, 0.36, 1)"
  fps: 30
  total_frames: 6300
  total_duration_ms: 210000
---

# AutoDub Studio — Design System (`DESIGN.md`)

Tài liệu thiết kế chuẩn hóa cho cả **giao diện Desktop Windows (Modern Light Studio)** và **các khung hình video hoạt họa lập trình (`16:9`, `1280×720`, `30 fps`)**, được biên soạn theo cấu trúc `skills/open-stack-master/references/design-system.md`.

## 1. Tổng quan & Phân cấp bề mặt (Modern Light Studio)

- **Nền tổng thể (`colors.canvas`: `#F6F7FB`)**: Màu nền trung tính hơi mát, dịu mắt cho phiên biên tập video kéo dài, đi kèm ánh sáng nền cực nhẹ ở cạnh trên.
- **Thẻ bề mặt (`colors.surface`: `#FFFFFF`)**: Các panel nổi dùng nền trắng tinh, viền mảnh `1px solid var(--color-border)`, bo góc theo phân cấp (`radius.lg` cho thẻ chính, `radius.md` cho nút/input, `radius.sm` cho nhãn phụ).
- **Khu vực sân khấu video**: Lấp đầy `16:9` (`aspect-video w-full`) với đồ họa biên-tới-biên (full-bleed), không để khoảng trắng thừa hai bên khung chiếu.

## 2. Màu sắc & Tương phản WCAG AA (`>= 4.5:1`)

| Vai trò | Giá trị | Tỷ lệ tương phản trên `#FFFFFF` | Mục đích sử dụng |
|---|---|---|---|
| `text_primary` | `#0F172A` | `17.8:1` (AAA) | Tiêu đề, nội dung kịch bản, chỉ số chính |
| `text_secondary` | `#64748B` | `4.76:1` (AA) | Mô tả phụ, nhãn trường dữ liệu |
| `accent` | `#2563EB` | `5.17:1` (AA) | Nút hành động chính, trạng thái đang phát |
| `success` | `#047857` | `5.48:1` (AA) | Trạng thái hoàn tất, đã tạo giọng AI |
| `warning` | `#B45309` | `5.02:1` (AA) | Cảnh báo độ dài câu thoại, lưu ý giấy phép |
| `danger` | `#BE123C` | `6.14:1` (AA) | Lỗi nghiêm trọng, plugin bị khóa bản thương mại |

> Quy tắc: Mọi component mới hoặc nâng cấp **phải đọc token qua CSS variables** (`var(--color-*)`, `var(--radius-*)`, `var(--shadow-*)`) định nghĩa trong `apps/desktop/src/index.css` và `src/index.css`, không viết mã màu rời rạc trong scene hoặc JSX.

## 3. Kiểu chữ & Nhịp khoảng cách

- **Chữ giao diện (`typography.font_sans`)**: `Be Vietnam Pro` — tối ưu dấu tiếng Việt, độ rộng dòng tối đa ~72–80 ký tự.
- **Số liệu & Thời gian (`typography.font_mono`)**: `JetBrains Mono` kết hợp `font-variant-numeric: tabular-nums` bắt buộc cho mọi mốc `mm:ss`, mili-giây (`ms`) và chỉ số `frame`.
- **Thang khoảng cách (`spacing.unit = 4px`)**: Dùng bội số của `4px` (`8px`, `12px`, `16px`, `20px`, `24px`), giữ một hành động chính nổi bật trên mỗi màn hình.

## 4. Quy chuẩn áp dụng cho Video Hoạt Họa (`16:9` Motion Demo 03:30)

1. **Lấp đầy khung hình `16:9` (`1280×720`)**:
   - Mọi cảnh nền tự nhiên (thảo nguyên, rừng mưa, đại dương, hành lang di cư) vẽ tràn mép (`0..1280`, `0..720`), không tạo viền trắng hay khoảng đệm trống hai bên khung chiếu.
2. **Vùng an toàn (Safe Margins)**:
   - Lề dưới bắt buộc **`bottom >= 8%`** (`>= 58px` trên khung `720px`) dành cho dải phụ đề thuyết minh động.
   - Lề trái/phải tối thiểu **`5%`** (`>= 64px` trên khung `1280px`) cho tiêu đề chương và chú thích vector khoa học.
3. **Cỡ chữ tối thiểu trên khung hình `1280×720`**:
   - Phụ đề tiếng Việt: tối thiểu **`22px–24px`** (`weight 600`), tối đa 2 dòng ngắn rõ nghĩa.
   - Chú thích khoa học / số đo vector: tối thiểu **`14px–15px`**.
   - Tiêu đề chương: **`30px–34px`**, chỉ hiển thị có chọn lọc ở đầu chương để không che chủ thể.
4. **Tương phản phụ đề trên nền chuyển động**:
   - Bắt buộc đặt thanh nền bán trong suốt tối màu `var(--color-video-caption-bg)` (`rgba(15, 23, 42, 0.84)`) kèm viền mảnh `var(--color-video-caption-border)` phía sau chữ `#F8FAFC` (đạt tương phản `> 12:1` bất kể nền sáng hay tối).
5. **Tôn trọng `prefers-reduced-motion`**:
   - Khi trình duyệt bật `prefers-reduced-motion: reduce`, chuyển động camera parallax, hạt khí quyển và độ rung phụ giảm biên độ tối đa (`<= 15%`), giữ nguyên đồng bộ phụ đề, mốc thời gian và giọng thuyết minh.
6. **Đồng bộ xác định theo khung hình**:
   - Mọi hoạt họa và câu thuyết minh neo theo số nguyên mili-giây (`start_ms`, `end_ms`) trong `[0, 210000]`, ánh xạ xác định sang `frame = Math.round((ms / 1000) * 30)` trong `[0, 6300]`.
