# MOTION PLAYBOOK — Chuẩn Dựng Video Chuyển Động Bằng Code (AutoDub Studio)

Tài liệu kỹ thuật chuẩn hóa triết lý dựng video đồ họa chuyển động (Motion Graphics / Explainer / Scientific Animation) rút ra từ 6 dự án mã nguồn mở tiêu biểu trên GitHub và cơ chế điều phối LLM miễn phí từ `freellmapi`. Đây là bộ quy tắc bắt buộc cho mọi pipeline dựng cảnh bằng code (Prompt 3 trở đi).

---

## 1. Bản đồ triết lý 6 kho mã nguồn Motion + 1 kho LLM Router

| Nguồn | Vai trò trong kiến trúc | Nguyên tắc cốt lõi rút ra |
|---|---|---|
| [`bangtutorial/bang-motion`](https://github.com/bangtutorial/bang-motion) | Đạo diễn không gian & nhịp điệu (Director) | **Một thế giới liên tục (One Continuous World)** — camera pan/zoom/parallax thật qua cùng một không gian, chủ thể xuyên suốt (persisting subject), chữ sống hòa vào hình học cảnh. Cấm tuyệt đối chuỗi slide nối nhau bằng `fade`. |
| [`alchaincyf/huashu-art-motion`](https://github.com/alchaincyf/huashu-art-motion) | Mỹ thuật chuyển động & ngữ pháp kể chuyện | Chất liệu bề mặt hữu cơ (màu nước, thủy mặc, vân giấy mỹ thuật, hạt bụi sáng, vệt mực loang) kết hợp **Explainer Grammar 5 nhịp**: Mở vấn đề → Bối cảnh → Cơ chế → Bằng chứng → Đúc kết. |
| [`alchaincyf/huashu-design`](https://github.com/alchaincyf/huashu-design) | Thiết kế đồ họa biên tập (Editorial Infographic) | Phân cấp tiêu đề mạnh (Display → Lead → Caption), biểu đồ xếp chồng trực quan, mũi tên chú thích vẽ tay (hand-drawn callout), bảng màu tương phản sạch không cần Figma/AE. |
| [`remotion-dev/remotion`](https://github.com/remotion-dev/remotion) | Động cơ thời gian xác định theo khung hình | Toàn bộ hình ảnh là hàm thuần túy của `frame` tại `fps = 30`: `f(frame) -> DOM/SVG/Canvas`. Dùng `interpolate()` và `spring()` để khóa chặt chuyển động chữ & số liệu theo từng mili-giây (`ms`). |
| [`ManimCommunity/manim`](https://github.com/ManimCommunity/manim) | Hoạt hình khoa học kiểu 3Blue1Brown | Dựng hình học vector chính xác, trường vector có mũi tên hướng lực, biến hình sơ đồ mạng lưới (`morphing` từ trạng thái A → B), làm nổi bật từng cụm cấu trúc bằng cách giảm độ sáng nền xung quanh. |
| [`cloveric/claude-drawing-skill`](https://github.com/cloveric/claude-drawing-skill) | Kỹ thuật vẽ tăng dần từng nét (Progressive Draw-On) | Trình diễn bản vẽ theo trình tự họa sĩ: **Phác thảo nét chì → Phủ mảng màu/wash → Điểm nhấn & chú thích**. Chuyển dịch sang trình duyệt bằng SVG `stroke-dasharray`/`stroke-dashoffset` và Canvas đa lớp để đạt 30fps ổn định. |
| [`tashfeenahmed/freellmapi`](https://github.com/tashfeenahmed/freellmapi) | Tầng định tuyến & dự phòng LLM miễn phí | Gom nhiều điểm cuối OpenAI-compatible free tier thành một chuỗi fallback thống nhất, tự động chuyển nhà cung cấp khi gặp `HTTP 429`, `5xx` hoặc timeout để pipeline dịch/viết kịch bản không gián đoạn. |

---

## 2. Quy tắc Camera Liên Tục & Thế Giới Thống Nhất (`bang-motion`)

### 2.1. Một không gian duy nhất (Single World Coordinate Space)
- Mọi phân cảnh nằm trên **một sân khấu tọa độ lớn thống nhất** (ví dụ: World Canvas `4800 × 2700` với Viewport `1920 × 1080`).
- Thay vì unmount cảnh A rồi `opacity: 0 → 1` hiện cảnh B, hãy đặt một `CameraRig` điều khiển biến đổi ma trận:
  ```ts
  // Camera biến đổi sân khấu ngược chiều di chuyển máy quay
  const transform = `translate3d(${-camX}px, ${-camY}px, 0) scale(${camZoom}) rotate(${camTiltDeg}deg)`;
  ```
- **Depth Parallax 3 lớp bắt buộc:**
  1. **Background layer (`parallax = 0.25`)**: giấy mỹ thuật, lưới tọa độ mờ, ánh sáng nền, đám mây mực.
  2. **Midground / Subject layer (`parallax = 1.00`)**: chủ thể chính, sơ đồ, biểu đồ, nhân vật/biểu tượng vector.
  3. **Foreground / Callout layer (`parallax = 1.18`)**: hạt sáng tiền cảnh, mũi tên chú thích, tiêu điểm cận cảnh.

### 2.2. Chủ thể xuyên suốt (Persisting Subject)
- Giữa hai beat liên tiếp, **ít nhất 1 yếu tố hình học hoặc biểu tượng chủ chốt phải tiếp tục tồn tại** và biến hóa vị trí/kích thước (ví dụ: khối dữ liệu ở Beat 1 phóng to thành khung kiến trúc của Beat 2, hoặc đường nối của biểu đồ kéo dài sang trái để trở thành trục thời gian của Beat 3).
- Chữ tiêu đề & chú thích **gắn trực tiếp vào hệ tọa độ thế giới** (đặt cạnh đối tượng, di chuyển cùng camera), không dán cố định kiểu phụ đề PowerPoint ở giữa màn hình.

---

## 3. Mỹ Thuật Chuyển Động & Đồ Họa Biên Tập (`huashu-art-motion` + `huashu-design`)

### 3.1. Bộ chất liệu hữu cơ trên trình duyệt (Organic Surface Stack)
- **Vân giấy mỹ thuật (Cotton Paper Grain):** dùng bộ lọc SVG `<feTurbulence type="fractalNoise" baseFrequency="0.85" numOctaves="3"/>` kết hợp `mix-blend-mode: multiply` ở opacity `0.04–0.07` phủ nhẹ toàn khung hình để xóa cảm giác "vector nhựa".
- **Màu nước / Thủy mặc (Watercolor & Ink Wash):** kết hợp các mảng radial-gradient nhiều lớp với `<feDisplacementMap>` nhẹ và hạt trôi chậm theo hàm sin xác định theo `frame` (tuyệt đối KHÔNG dùng `Math.random()` trong render loop!).
- **Ngữ pháp kể chuyện 5 nhịp (Explainer Grammar):**
  1. **Hook (0–15%)**: Câu hỏi/nghịch lý trực diện + 1 vật thể trung tâm xuất hiện bằng nét vẽ tay.
  2. **Context (15–35%)**: Camera lùi rộng (zoom out `1.25 → 0.90`) lộ toàn cảnh hệ thống.
  3. **Mechanism (35–70%)**: Camera đẩy sát (pan + zoom in `1.35`) vào từng mắt xích, dùng Manim-style morph & spotlight.
  4. **Proof / Data (70–88%)**: Biểu đồ biên tập xếp chồng + số liệu chạy khớp giọng đọc theo `ms`.
  5. **Synthesis (88–100%)**: Camera thu về toàn cảnh, gom toàn bộ mảnh ghép vào sơ đồ tổng kết.

### 3.2. Thiết kế biên tập không cần Figma/AE (`huashu-design`)
- **Phân cấp 3 tầng chữ rõ rệt:** Display Title (`56–72px`, bold, tracking `-0.03em`) → Insight Callout (`24–30px`, semibold) → Annotation/Metric (`16–18px`, mono `tabular-nums`).
- **Tỷ lệ khoảng thở (Whitespace):** giữ tối thiểu 30% diện tích sân khấu sạch sẽ để mũi tên chú thích và đường dẫn mắt có chỗ thở.
- **Mũi tên chú thích viết tay (Hand-drawn Callouts):** đường cong Quadratic Bezier (`M x0 y0 Q cx cy x1 y1`) với đầu mũi tên vẽ rời, luôn xuất hiện theo cơ chế rút nét (`stroke-dashoffset`) ngay sau khi đối tượng đích ổn định.

---

## 4. Động Cơ Khung Hình Xác Định (`remotion`)

Mọi hiệu ứng PHẢI tính toán hoàn toàn xác định từ chỉ số khung hình `frame` (không phụ thuộc `Date.now()`, `setTimeout`, hay CSS `transition` không kiểm soát được khi render từng khung hình):

### 4.1. Quy đổi mili-giây (`ms`) ↔ khung hình (`frame`)
```ts
export const FPS = 30;
export const msToFrame = (ms: number, fps = FPS): number => Math.round((ms / 1000) * fps);
export const frameToMs = (frame: number, fps = FPS): number => Math.round((frame / fps) * 1000);
```

### 4.2. Công thức `interpolate()` chuẩn
```ts
export type ExtrapolateMode = 'extend' | 'clamp';

export function interpolate(
  input: number,
  inputRange: readonly number[],
  outputRange: readonly number[],
  options?: {
    extrapolateLeft?: ExtrapolateMode;
    extrapolateRight?: ExtrapolateMode;
    easing?: (t: number) => number;
  },
): number {
  const n = inputRange.length;
  if (n < 2 || n !== outputRange.length) {
    throw new Error('inputRange and outputRange must have equal length >= 2');
  }

  let seg = 0;
  for (let i = 0; i < n - 1; i += 1) {
    if (input >= inputRange[i]) seg = i;
  }

  const inMin = inputRange[seg];
  const inMax = inputRange[seg + 1];
  const outMin = outputRange[seg];
  const outMax = outputRange[seg + 1];

  let t = inMax === inMin ? 0 : (input - inMin) / (inMax - inMin);
  if (t < 0 && (options?.extrapolateLeft ?? 'clamp') === 'clamp') t = 0;
  if (t > 1 && (options?.extrapolateRight ?? 'clamp') === 'clamp') t = 1;

  const eased = options?.easing ? options.easing(Math.max(0, Math.min(1, t))) : t;
  return outMin + eased * (outMax - outMin);
}
```

### 4.3. Công thức `spring()` vật lý xác định (Damped Harmonic Oscillator)
```ts
export interface SpringConfig {
  damping?: number;   // mặc định 14 (càng thấp càng nảy)
  stiffness?: number; // mặc định 120 (càng cao càng nhanh)
  mass?: number;      // mặc định 1
}

export function spring(params: {
  frame: number;
  fps?: number;
  from?: number;
  to?: number;
  config?: SpringConfig;
}): number {
  const { frame, fps = FPS, from = 0, to = 1, config = {} } = params;
  if (frame <= 0) return from;
  const damping = config.damping ?? 14;
  const stiffness = config.stiffness ?? 120;
  const mass = config.mass ?? 1;

  // Tích phân bán ẩn (semi-implicit Euler) theo bước cố định 1/240s cho tính xác định 100%
  const tTarget = frame / fps;
  const subStep = 1 / 240;
  const steps = Math.ceil(tTarget / subStep);
  let x = 0;
  let v = 0;
  for (let i = 0; i < steps; i += 1) {
    const dt = i === steps - 1 ? tTarget - i * subStep : subStep;
    const force = -stiffness * (x - 1) - damping * v;
    v += (force / mass) * dt;
    x += v * dt;
  }
  return from + x * (to - from);
}
```

### 4.4. Kinetic Typography & Counter đồng bộ `ms`
- Với mỗi segment `[start_ms, end_ms]` trong `segments.json`:
  - Chia câu thành cụm từ khóa (1–3 từ nhấn) gắn mốc `wordStartFrame = msToFrame(word_ms)`.
  - Từ khóa xuất hiện bằng `spring({ frame: frame - wordStartFrame, config: { damping: 16, stiffness: 180 } })` dịch `translateY(14px -> 0)` và `scale(0.94 -> 1.0)`.
  - Số liệu đếm tăng dùng `Math.round(interpolate(frame, [f0, f1], [0, targetVal], { easing: easeOutCubic }))` hiển thị bằng font mono `tabular-nums`.

---

## 5. Hoạt Hình Khoa Học & Biến Hình Vector (`manim`)

- **Dựng hình học tham số (Parametric Construction):** trục tọa độ, lưới, vòng tròn đơn vị và vector biểu diễn bằng hàm toán học trực tiếp trên SVG `<path>` / `<line>` thay vì ảnh bitmap tĩnh.
- **Trường vector (Vector Fields):** sinh lưới mũi tên `(x, y) -> (dx, dy)` có độ dài & màu sắc mã hóa theo cường độ chuẩn hóa, cập nhật mượt theo `frame`.
- **Biến hình sơ đồ (Topology Morphing):** khi chuyển từ cấu trúc A sang cấu trúc B (VD: danh sách sang đồ thị mạng), nội suy trực tiếp tọa độ `(x_i(t), y_i(t))` của từng nút và đường cong nối thay vì ẩn sơ đồ A rồi hiện sơ đồ B.
- **Kỹ thuật Spotlight & Dimming:** khi giải thích thành phần `k`, hạ `opacity` các thành phần không liên quan xuống `0.18–0.25` và kéo camera nhẹ về phía thành phần `k` (`zoom +8%`).

---

## 6. Hiển Thị Từng Nét Vẽ Trên Trình Duyệt (`claude-drawing-skill`)

Chuyển dịch quy trình minh họa từng bước của `claude-drawing-skill` (Phác thảo → Mảng màu → Chi tiết điểm nhấn) sang Web SVG & Canvas chạy mượt 30fps:

### 6.1. Thứ tự 3 pha bắt buộc cho mọi minh họa
1. **Pha 1 — Sketch / Linework (0% → 45% thời lượng cảnh):** nét viền chính vẽ dần theo chiều dài cung bằng `stroke-dasharray` và `stroke-dashoffset`:
   ```ts
   const progress = interpolate(frame, [startF, startF + drawFrames], [0, 1], {
     easing: easeInOutCubic,
   });
   const dashOffset = pathLength * (1 - progress);
   ```
2. **Pha 2 — Color Wash / Fill (40% → 75%):** mảng màu nền mở dần bằng SVG `<clipPath>` hoặc `opacity` + `scale` nhẹ (`0.96 → 1.0`), chồng gối 5% lên cuối Pha 1 để tránh cảm giác khựng.
3. **Pha 3 — Highlights & Annotations (70% → 100%):** điểm sáng nhấn, vạch gạch chân vẽ tay, mũi tên chú thích và số liệu nổi lên bằng `spring()`.

### 6.2. Chiến lược hiệu năng 30fps ổn định
- **SVG Layer** dành cho nét vẽ sắc nét, sơ đồ Manim, mũi tên chú thích và chữ động (`stroke-dashoffset`, `transform: translate3d/scale`).
- **2D Canvas Layer** đặt bên dưới/trên SVG dành cho hiệu ứng dày đặc (hạt mực loang, bụi sáng hữu cơ, vết cọ màu nước > 50 phần tử) với bộ sinh số giả ngẫu nhiên có seed cố định (`mulberry32(seed)`) để tua đi tua lại vẫn ra đúng 100% từng pixel.

---

## 7. Checklist Chống Lỗi "Video Dạng Slide" (Bắt Buộc Đạt 10/10 Trước Khi Xuất)

Trước khi phê duyệt bất kỳ cảnh dựng bằng code nào (Prompt 3), kiểm tra đủ 10 điều kiện sau — vi phạm bất kỳ mục nào là **FAIL**:

1. **[ ] Không có chuyển cảnh mờ dần kiểu PowerPoint:** Cấm tuyệt đối chuỗi `Scene A (opacity 1→0)` rồi `Scene B (opacity 0→1)` tách rời nhau.
2. **[ ] Có Camera Rig di chuyển thực sự:** Mỗi nhịp lớn đều có dịch chuyển `pan`, `zoom`, hoặc `tilt` mượt dựa trên `interpolate`/`spring` trong cùng một hệ tọa độ thế giới.
3. **[ ] Có ít nhất 2 lớp chiều sâu Parallax:** Nền, chủ thể và tiền cảnh di chuyển với hệ số tốc độ khác nhau (`0.25x / 1.0x / 1.18x`).
4. **[ ] Chủ thể xuyên suốt không biến mất đột ngột:** Vật thể/sơ đồ cốt lõi biến hình (morph) hoặc dịch vị trí sang nhịp tiếp theo thay vì biến mất hoàn toàn.
5. **[ ] Chữ hòa vào không gian cảnh:** Tiêu đề và chú thích gắn cạnh đối tượng trong không gian thế giới, không đóng khung căn giữa kiểu slide thuyết trình.
6. **[ ] Minh họa vẽ tăng dần 3 pha:** Đường nét SVG dùng `stroke-dashoffset`, sau đó mới phủ mảng màu và hiện điểm nhấn.
7. **[ ] Không dùng thời gian thực hay ngẫu nhiên không seed:** 100% tính theo `frame` và `fps = 30`, hạt/nhiễu dùng PRNG có `seed` cố định để xuất MP4 khung hình nào cũng nhất quán.
8. **[ ] Khớp chính xác mốc `ms` lời thoại:** Mọi từ khóa kinetic và con số đếm nhảy khóa chặt theo `start_ms` / `end_ms` trong `segments.json`.
9. **[ ] Áp dụng Spotlight khi giải thích chi tiết:** Các nút không được nhắc tới giảm độ nổi (`opacity <= 0.25`) để mắt người xem tập trung tức thì.
10. **[ ] Bề mặt có chất liệu biên tập sạch:** Có độ tương phản rõ, khoảng thở tối thiểu 30%, vân giấy/hạt sáng tinh tế không che chữ.
