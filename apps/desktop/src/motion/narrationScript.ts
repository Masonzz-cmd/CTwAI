import type { Segment } from '../types';

export const MOTION_FPS = 30;
export const MOTION_TOTAL_DURATION_MS = 210_000;
export const MOTION_TOTAL_FRAMES = 6_300;

export type NarrationMood = 'calm' | 'energetic' | 'dramatic';

export interface MotionChapter {
  id: number;
  title: string;
  subtitle: string;
  biome: 'savanna' | 'cheetah' | 'rainforest' | 'ocean' | 'migration';
  start_ms: number;
  end_ms: number;
  metricLabel: string;
  metricValue: string;
}

export interface NarrationCue {
  id: string;
  chapterId: number;
  start_ms: number;
  end_ms: number;
  text: string;
  mood: NarrationMood;
}

export const MOTION_CHAPTERS: MotionChapter[] = [
  {
    id: 1,
    title: 'Bình Minh Thảo Nguyên',
    subtitle: 'Dòng năng lượng mặt trời và nhịp sống liên tục của hệ sinh thái Serengeti',
    biome: 'savanna',
    start_ms: 0,
    end_ms: 40_000,
    metricLabel: 'Bức xạ bình minh',
    metricValue: '680 W/m²',
  },
  {
    id: 2,
    title: 'Cơ Sinh Học Báo Gêpa',
    subtitle: 'Cột sống lò xo và sải chân bứt tốc 112 km/h chỉ trong 3 giây',
    biome: 'cheetah',
    start_ms: 40_000,
    end_ms: 80_000,
    metricLabel: 'Vận tốc đỉnh',
    metricValue: '112 km/h',
  },
  {
    id: 3,
    title: 'Nhịp Cánh Chim Ruồi',
    subtitle: 'Quỹ đạo cánh số 8 và lực nâng khí động học ở tần số 80 nhịp/giây',
    biome: 'rainforest',
    start_ms: 80_000,
    end_ms: 120_000,
    metricLabel: 'Tần số đập cánh',
    metricValue: '80 Hz',
  },
  {
    id: 4,
    title: 'Sóng Âm Đại Dương Sâu',
    subtitle: 'Hệ thống định vị thủy âm phản xạ siêu chính xác của cá heo đại dương',
    biome: 'ocean',
    start_ms: 120_000,
    end_ms: 165_000,
    metricLabel: 'Tốc độ âm trong nước',
    metricValue: '1.500 m/s',
  },
  {
    id: 5,
    title: 'Hành Lang Di Cư Toàn Cầu',
    subtitle: 'Bản đồ từ trường Trái Đất kết nối những cuộc thiên di vĩ đại',
    biome: 'migration',
    start_ms: 165_000,
    end_ms: 210_000,
    metricLabel: 'Hành trình nhạn Bắc Cực',
    metricValue: '70.000 km',
  },
];

/**
 * 28 deterministic Vietnamese scientific narration cues covering 0..210,000 ms (03:30).
 * Every gap between consecutive cues is strictly <= 1,500 ms.
 */
export const NARRATION_CUES: NarrationCue[] = [
  // Chapter 1: 0 .. 40,000 ms (5 cues)
  {
    id: 'cue_01',
    chapterId: 1,
    start_ms: 400,
    end_ms: 7_400,
    text: 'Khi tia nắng đầu tiên chạm xuống thảo nguyên Đông Phi, cả hệ sinh thái bừng tỉnh trong một thế giới chuyển động không ngừng.',
    mood: 'calm',
  },
  {
    id: 'cue_02',
    chapterId: 1,
    start_ms: 8_200,
    end_ms: 15_600,
    text: 'Từ lớp không khí ấm bốc lên mặt đất, từng dòng nhiệt vô hình nâng cánh những đàn chim di cư vượt qua tán keo cổ thụ.',
    mood: 'calm',
  },
  {
    id: 'cue_03',
    chapterId: 1,
    start_ms: 16_400,
    end_ms: 23_800,
    text: 'Bên dưới tầng cỏ vàng, năng lượng mặt trời được chuyển hóa trực tiếp thành sinh khối nuôi dưỡng hàng triệu loài động vật ăn cỏ.',
    mood: 'calm',
  },
  {
    id: 'cue_04',
    chapterId: 1,
    start_ms: 24_600,
    end_ms: 31_800,
    text: 'Mỗi chuyển động trên thảo nguyên đều tuân theo quy luật tiết kiệm năng lượng tối đa, nơi tốc độ và sức bền quyết định sự sinh tồn.',
    mood: 'energetic',
  },
  {
    id: 'cue_05',
    chapterId: 1,
    start_ms: 32_600,
    end_ms: 39_400,
    text: 'Và giữa đồng cỏ rộng lớn ấy, thiên nhiên đã tôi luyện nên một cỗ máy khí động học hoàn hảo bậc nhất trên mặt đất.',
    mood: 'dramatic',
  },

  // Chapter 2: 40,000 .. 80,000 ms (6 cues)
  {
    id: 'cue_06',
    chapterId: 2,
    start_ms: 40_300,
    end_ms: 46_600,
    text: 'Báo gêpa có thể tăng tốc từ trạng thái đứng yên lên gần một trăm kilômét mỗi giờ chỉ trong vòng ba giây ngắn ngủi.',
    mood: 'energetic',
  },
  {
    id: 'cue_07',
    chapterId: 2,
    start_ms: 47_300,
    end_ms: 53_500,
    text: 'Bí quyết nằm ở cấu trúc cột sống siêu linh hoạt, uốn cong và bung giãn liên tục giống như một thanh lò xo khổng lồ.',
    mood: 'energetic',
  },
  {
    id: 'cue_08',
    chapterId: 2,
    start_ms: 54_200,
    end_ms: 60_600,
    text: 'Mỗi bước chạy giúp báo gêpa bay lơ lửng trên không tới bảy mét, đồng thời giảm ma sát cản trở với mặt đất khô cứng.',
    mood: 'energetic',
  },
  {
    id: 'cue_09',
    chapterId: 2,
    start_ms: 61_300,
    end_ms: 67_500,
    text: 'Chiếc đuôi dài và nặng đóng vai trò bánh lái đối trọng, tạo mô-men xoắn giúp cơ thể rẽ gấp mà không bị trượt ngã.',
    mood: 'calm',
  },
  {
    id: 'cue_10',
    chapterId: 2,
    start_ms: 68_200,
    end_ms: 73_900,
    text: 'Ở vận tốc đỉnh một trăm mười hai kilômét mỗi giờ, nhịp tim tăng gấp ba lần để cung cấp đủ oxy cho các bó cơ.',
    mood: 'dramatic',
  },
  {
    id: 'cue_11',
    chapterId: 2,
    start_ms: 74_600,
    end_ms: 79_600,
    text: 'Nhưng nếu rời khỏi thảo nguyên để tiến vào tán rừng mưa ẩm ướt, ta sẽ gặp một kỳ quan cơ học hoàn toàn khác.',
    mood: 'calm',
  },

  // Chapter 3: 80,000 .. 120,000 ms (6 cues)
  {
    id: 'cue_12',
    chapterId: 3,
    start_ms: 80_400,
    end_ms: 86_600,
    text: 'Trong tầng rừng mưa nhiệt đới, chim ruồi giữ thăng bằng giữa không trung với độ chính xác đáng kinh ngạc.',
    mood: 'calm',
  },
  {
    id: 'cue_13',
    chapterId: 3,
    start_ms: 87_300,
    end_ms: 93_700,
    text: 'Thay vì đập cánh lên xuống thông thường, khớp vai xoay vòng giúp đôi cánh vẽ nên quỹ đạo hình số tám nằm ngang.',
    mood: 'energetic',
  },
  {
    id: 'cue_14',
    chapterId: 3,
    start_ms: 94_400,
    end_ms: 100_800,
    text: 'Nhờ góc nghiêng cánh biến thiên liên tục, cả nhịp đẩy về trước lẫn nhịp kéo về sau đều sinh ra dòng xoáy nâng ổn định.',
    mood: 'energetic',
  },
  {
    id: 'cue_15',
    chapterId: 3,
    start_ms: 101_500,
    end_ms: 107_600,
    text: 'Với tần số lên tới tám mươi nhịp mỗi giây, chim ruồi có thể bay lùi, đứng yên hoặc đổi hướng gần như tức thời.',
    mood: 'energetic',
  },
  {
    id: 'cue_16',
    chapterId: 3,
    start_ms: 108_300,
    end_ms: 113_900,
    text: 'Để duy trì công suất ấy, tốc độ trao đổi chất của chúng nằm trong nhóm cao nhất thế giới động vật có xương sống.',
    mood: 'calm',
  },
  {
    id: 'cue_17',
    chapterId: 3,
    start_ms: 114_600,
    end_ms: 119_500,
    text: 'Rời khỏi bầu khí quyển đầy ánh sáng, hãy lặn sâu xuống đại dương nơi âm thanh thay thế hoàn toàn đôi mắt.',
    mood: 'dramatic',
  },

  // Chapter 4: 120,000 .. 165,000 ms (6 cues)
  {
    id: 'cue_18',
    chapterId: 4,
    start_ms: 120_400,
    end_ms: 127_200,
    text: 'Dưới lớp nước biển sâu thẳm, ánh sáng mặt trời tắt dần nhưng sóng âm lại truyền đi nhanh gấp bốn lần trong không khí.',
    mood: 'calm',
  },
  {
    id: 'cue_19',
    chapterId: 4,
    start_ms: 128_000,
    end_ms: 134_800,
    text: 'Cá heo phát ra hàng trăm xung siêu âm mỗi giây thông qua khối mô thấu kính âm học nằm ngay phía trước trán.',
    mood: 'energetic',
  },
  {
    id: 'cue_20',
    chapterId: 4,
    start_ms: 135_600,
    end_ms: 142_600,
    text: 'Khi chùm sóng chạm vào đàn cá cách xa hàng chục mét, tín hiệu phản xạ dội ngược lại phần xương hàm dưới đầy nhạy cảm.',
    mood: 'energetic',
  },
  {
    id: 'cue_21',
    chapterId: 4,
    start_ms: 143_400,
    end_ms: 150_200,
    text: 'Bằng cách đo độ trễ chỉ vài mili-giây, não bộ cá heo dựng nên hình ảnh không gian ba chiều chi tiết từng vật thể.',
    mood: 'calm',
  },
  {
    id: 'cue_22',
    chapterId: 4,
    start_ms: 151_000,
    end_ms: 157_800,
    text: 'Thậm chí chúng còn phân biệt được độ đặc của mục tiêu và phối hợp bao vây đàn cá mà không cần nhìn thấy rõ.',
    mood: 'dramatic',
  },
  {
    id: 'cue_23',
    chapterId: 4,
    start_ms: 158_600,
    end_ms: 164_500,
    text: 'Từ những xung âm dưới đáy biển, quy mô của tự nhiên tiếp tục mở rộng ra toàn bộ bề mặt hành tinh xanh.',
    mood: 'calm',
  },

  // Chapter 5: 165,000 .. 210,000 ms (5 cues)
  {
    id: 'cue_24',
    chapterId: 5,
    start_ms: 165_400,
    end_ms: 173_400,
    text: 'Mỗi năm, hàng tỷ cá thể cá voi, rùa biển và chim nhạn thực hiện những cuộc di cư xuyên đại dương theo chu kỳ mùa.',
    mood: 'calm',
  },
  {
    id: 'cue_25',
    chapterId: 5,
    start_ms: 174_300,
    end_ms: 182_400,
    text: 'Nhạn Bắc Cực bay từ cực Bắc tới tận Nam Cực rồi quay trở lại, hoàn thành hành trình bảy mươi nghìn kilômét mỗi năm.',
    mood: 'energetic',
  },
  {
    id: 'cue_26',
    chapterId: 5,
    start_ms: 183_300,
    end_ms: 191_600,
    text: 'Trong cơ thể chúng tồn tại các thụ thể sinh học tinh vi giúp cảm nhận góc nghiêng và cường độ đường sức từ trường Trái Đất.',
    mood: 'calm',
  },
  {
    id: 'cue_27',
    chapterId: 5,
    start_ms: 192_500,
    end_ms: 200_800,
    text: 'Nhờ tấm bản đồ từ trường vô hình ấy, những đàn sinh vật trở về đúng vùng biển sinh sản sau hàng nghìn hải lý xa cách.',
    mood: 'dramatic',
  },
  {
    id: 'cue_28',
    chapterId: 5,
    start_ms: 201_700,
    end_ms: 209_200,
    text: 'Từ thảo nguyên, rừng mưa đến đại dương sâu, mọi chuyển động đều hòa chung một bản giao hưởng bền bỉ của sự sống.',
    mood: 'calm',
  },
];

export function clamp(val: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, val));
}

export function msToFrame(ms: number): number {
  const safeMs = clamp(Math.round(ms), 0, MOTION_TOTAL_DURATION_MS);
  return clamp(Math.round((safeMs / 1000) * MOTION_FPS), 0, MOTION_TOTAL_FRAMES);
}

export function frameToMs(frame: number): number {
  const safeFrame = clamp(Math.round(frame), 0, MOTION_TOTAL_FRAMES);
  return clamp(Math.round((safeFrame / MOTION_FPS) * 1000), 0, MOTION_TOTAL_DURATION_MS);
}

export function formatTimecode(ms: number): string {
  const clamped = clamp(Math.round(ms), 0, MOTION_TOTAL_DURATION_MS);
  const totalSec = Math.floor(clamped / 1000);
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

export function getChapterForMs(ms: number): MotionChapter {
  const clamped = clamp(Math.round(ms), 0, MOTION_TOTAL_DURATION_MS);
  for (const ch of MOTION_CHAPTERS) {
    if (clamped >= ch.start_ms && clamped < ch.end_ms) {
      return ch;
    }
  }
  return MOTION_CHAPTERS[MOTION_CHAPTERS.length - 1];
}

export function getActiveNarrationCue(ms: number): NarrationCue | null {
  const clamped = clamp(Math.round(ms), 0, MOTION_TOTAL_DURATION_MS);
  for (const cue of NARRATION_CUES) {
    if (clamped >= cue.start_ms && clamped <= cue.end_ms) {
      return cue;
    }
  }
  return null;
}

export function getNearestNarrationCue(ms: number): NarrationCue {
  const active = getActiveNarrationCue(ms);
  if (active) return active;
  const clamped = clamp(Math.round(ms), 0, MOTION_TOTAL_DURATION_MS);
  let best = NARRATION_CUES[0];
  let bestDist = Infinity;
  for (const cue of NARRATION_CUES) {
    const mid = Math.round((cue.start_ms + cue.end_ms) / 2);
    const dist = Math.abs(clamped - mid);
    if (dist < bestDist) {
      bestDist = dist;
      best = cue;
    }
  }
  return best;
}

export function getCuesForChapter(chapterId: number): NarrationCue[] {
  return NARRATION_CUES.filter((cue) => cue.chapterId === chapterId);
}

export function interpolate(
  value: number,
  inStart: number,
  inEnd: number,
  outStart: number,
  outEnd: number,
  extrapolateClamp = true,
): number {
  if (inEnd === inStart) return outEnd;
  let t = (value - inStart) / (inEnd - inStart);
  if (extrapolateClamp) {
    t = clamp(t, 0, 1);
  }
  return outStart + t * (outEnd - outStart);
}

export function easeOutCubic(t: number): number {
  const x = clamp(t, 0, 1);
  return 1 - Math.pow(1 - x, 3);
}

export function easeInOutCubic(t: number): number {
  const x = clamp(t, 0, 1);
  return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
}

/**
 * Deterministic critically/lightly damped spring response from localFrame >= 0.
 */
export function springProgress(
  localFrame: number,
  fps = MOTION_FPS,
  stiffness = 140,
  damping = 18,
): number {
  if (localFrame <= 0) return 0;
  const t = localFrame / fps;
  const omega = Math.sqrt(stiffness);
  const zeta = damping / (2 * omega);
  if (zeta >= 1) {
    const val = 1 - Math.exp(-omega * t) * (1 + omega * t);
    return clamp(val, 0, 1);
  }
  const omegaD = omega * Math.sqrt(1 - zeta * zeta);
  const val =
    1 -
    Math.exp(-zeta * omega * t) *
      (Math.cos(omegaD * t) + (zeta / Math.sqrt(1 - zeta * zeta)) * Math.sin(omegaD * t));
  return clamp(val, 0, 1.08);
}

/**
 * Convert Motion Demo narration script into standard AutoDub Segment[] records
 * so the user can review, adjust timing, and check duration overflow in BilingualEditor.
 */
export function narrationToSegments(cues: NarrationCue[] = NARRATION_CUES): Segment[] {
  return cues.map((cue, index) => {
    const slotMs = Math.max(1, cue.end_ms - cue.start_ms);
    // Estimate natural Vietnamese spoken duration (~15 chars/sec -> ~67ms/char)
    const estimatedAudioMs = Math.round(cue.text.length * 64);
    const overflowMs = Math.max(0, estimatedAudioMs - slotMs);
    const speedRatio = Number((estimatedAudioMs / slotMs).toFixed(2));
    const chapter = MOTION_CHAPTERS.find((c) => c.id === cue.chapterId);

    return {
      id: index + 1,
      start_ms: Math.round(cue.start_ms),
      end_ms: Math.round(cue.end_ms),
      src: `[Chương ${cue.chapterId} · ${chapter?.title ?? 'Motion Demo'}] ${cue.text}`,
      tgt: cue.text,
      speaker: 'Thuyết minh chính',
      voice_id: 'Kore',
      pitch: '+0Hz',
      input_hash: cue.id,
      audio_path: null,
      actual_audio_ms: estimatedAudioMs,
      aligned_audio_path: null,
      aligned_duration_ms: Math.min(slotMs, estimatedAudioMs),
      overflow_ms: overflowMs,
      speed_ratio: speedRatio,
      applied_atempo: overflowMs > 0 ? Math.min(1.25, speedRatio) : 1.0,
      applied_video_pts: 1.0,
      sync_mode: overflowMs > 450 ? 'speed' : 'pad',
      warning:
        overflowMs > 700
          ? 'Câu thuyết minh hơi dài so với khung thời gian, có thể rút gọn nhẹ.'
          : null,
      flags: overflowMs > 700 ? ['overflow'] : ['ok'],
      locked: false,
    };
  });
}
