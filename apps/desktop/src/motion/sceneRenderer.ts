import {
  MOTION_CHAPTERS,
  MOTION_FPS,
  MOTION_TOTAL_DURATION_MS,
  clamp,
  easeInOutCubic,
  easeOutCubic,
  formatTimecode,
  frameToMs,
  getChapterForMs,
  interpolate,
  springProgress,
  type NarrationCue,
} from './narrationScript';

export interface ScenePaletteTokens {
  accent: string;
  captionBg: string;
  captionBorder: string;
  captionText: string;
  captionAccent: string;
  vectorGold: string;
  vectorCyan: string;
  vectorEmerald: string;
  vectorRose: string;
  fontSans: string;
  fontMono: string;
}

export function readDesignPaletteFromCss(): ScenePaletteTokens {
  const fallback: ScenePaletteTokens = {
    accent: '#2563EB',
    captionBg: 'rgba(15, 23, 42, 0.84)',
    captionBorder: 'rgba(255, 255, 255, 0.16)',
    captionText: '#F8FAFC',
    captionAccent: '#93C5FD',
    vectorGold: '#F59E0B',
    vectorCyan: '#38BDF8',
    vectorEmerald: '#34D399',
    vectorRose: '#FB7185',
    fontSans: '"Be Vietnam Pro", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif',
    fontMono: '"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
  };

  if (typeof window === 'undefined' || !document?.documentElement) {
    return fallback;
  }
  const styles = getComputedStyle(document.documentElement);
  const readVar = (name: string, fb: string) => {
    const v = styles.getPropertyValue(name).trim();
    return v || fb;
  };

  return {
    accent: readVar('--color-accent', fallback.accent),
    captionBg: readVar('--color-video-caption-bg', fallback.captionBg),
    captionBorder: readVar('--color-video-caption-border', fallback.captionBorder),
    captionText: readVar('--color-video-caption-text', fallback.captionText),
    captionAccent: readVar('--color-video-caption-accent', fallback.captionAccent),
    vectorGold: readVar('--color-video-vector-gold', fallback.vectorGold),
    vectorCyan: readVar('--color-video-vector-cyan', fallback.vectorCyan),
    vectorEmerald: readVar('--color-video-vector-emerald', fallback.vectorEmerald),
    vectorRose: readVar('--color-video-vector-rose', fallback.vectorRose),
    fontSans: readVar('--font-sans', fallback.fontSans),
    fontMono: readVar('--font-mono', fallback.fontMono),
  };
}

export interface RenderFrameOptions {
  frame: number;
  width: number;
  height: number;
  activeCue: NarrationCue | null;
  palette: ScenePaletteTokens;
  reducedMotion: boolean;
  speakingLevel: number;
}

function drawRoundedRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number,
) {
  const radius = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.lineTo(x + w - radius, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
  ctx.lineTo(x + w, y + h - radius);
  ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
  ctx.lineTo(x + radius, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
  ctx.lineTo(x, y + radius);
  ctx.quadraticCurveTo(x, y, x + radius, y);
  ctx.closePath();
}

function drawVectorArrow(
  ctx: CanvasRenderingContext2D,
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  color: string,
  progress = 1,
  lineWidth = 2.6,
) {
  const p = clamp(progress, 0, 1);
  if (p <= 0.01) return;
  const cx = x1 + (x2 - x1) * p;
  const cy = y1 + (y2 - y1) * p;
  const angle = Math.atan2(y2 - y1, x2 - x1);

  ctx.save();
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  ctx.lineWidth = lineWidth;
  ctx.lineCap = 'round';
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(cx, cy);
  ctx.stroke();

  if (p > 0.25) {
    const headLen = 11;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(cx - headLen * Math.cos(angle - 0.42), cy - headLen * Math.sin(angle - 0.42));
    ctx.lineTo(cx - headLen * Math.cos(angle + 0.42), cy - headLen * Math.sin(angle + 0.42));
    ctx.closePath();
    ctx.fill();
  }
  ctx.restore();
}

function drawCalloutBadge(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  label: string,
  value: string,
  accentColor: string,
  palette: ScenePaletteTokens,
  alpha = 1,
) {
  if (alpha <= 0.02) return;
  ctx.save();
  ctx.globalAlpha = clamp(alpha, 0, 1);
  ctx.font = `600 13px ${palette.fontSans}`;
  const labelW = ctx.measureText(label).width;
  ctx.font = `700 15px ${palette.fontMono}`;
  const valueW = ctx.measureText(value).width;
  const boxW = Math.max(labelW, valueW) + 28;
  const boxH = 48;

  drawRoundedRect(ctx, x, y, boxW, boxH, 12);
  ctx.fillStyle = 'rgba(15, 23, 42, 0.72)';
  ctx.fill();
  ctx.strokeStyle = accentColor;
  ctx.lineWidth = 1.4;
  ctx.stroke();

  ctx.fillStyle = accentColor;
  ctx.fillRect(x + 10, y + 10, 3.5, boxH - 20);

  ctx.font = `500 11.5px ${palette.fontSans}`;
  ctx.fillStyle = 'rgba(226, 232, 240, 0.85)';
  ctx.fillText(label, x + 20, y + 21);

  ctx.font = `700 15px ${palette.fontMono}`;
  ctx.fillStyle = '#F8FAFC';
  ctx.fillText(value, x + 20, y + 39);
  ctx.restore();
}

function drawAcaciaTree(
  ctx: CanvasRenderingContext2D,
  x: number,
  groundY: number,
  scale: number,
  color: string,
) {
  ctx.save();
  ctx.translate(x, groundY);
  ctx.scale(scale, scale);
  ctx.fillStyle = color;
  ctx.strokeStyle = color;
  ctx.lineCap = 'round';

  // Trunk & angled branches
  ctx.lineWidth = 7;
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.quadraticCurveTo(-4, -46, -12, -88);
  ctx.stroke();

  ctx.lineWidth = 4.5;
  ctx.beginPath();
  ctx.moveTo(-7, -56);
  ctx.quadraticCurveTo(18, -74, 38, -86);
  ctx.moveTo(-9, -68);
  ctx.quadraticCurveTo(-36, -80, -56, -88);
  ctx.stroke();

  // Wide umbrella savanna canopy
  ctx.beginPath();
  ctx.ellipse(-8, -94, 78, 17, 0, 0, Math.PI * 2);
  ctx.ellipse(-42, -89, 34, 11, -0.05, 0, Math.PI * 2);
  ctx.ellipse(34, -89, 38, 12, 0.05, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

function drawSavannaScene(
  ctx: CanvasRenderingContext2D,
  w: number,
  h: number,
  localMs: number,
  motionFactor: number,
  palette: ScenePaletteTokens,
) {
  const t = localMs / 1000;
  const pan = t * 18 * motionFactor;

  // Layer 1: Full-bleed golden dawn savanna sky
  const sky = ctx.createLinearGradient(0, 0, 0, h);
  sky.addColorStop(0, '#1E3A5F');
  sky.addColorStop(0.32, '#B45309');
  sky.addColorStop(0.62, '#F59E0B');
  sky.addColorStop(0.84, '#FDE68A');
  sky.addColorStop(1, '#78350F');
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, w, h);

  // Rising sun with atmospheric halo
  const sunX = w * 0.72 - pan * 0.14;
  const sunY = h * (0.48 - interpolate(localMs, 0, 40_000, 0, 0.12) * motionFactor);
  const halo = ctx.createRadialGradient(sunX, sunY, 18, sunX, sunY, 270);
  halo.addColorStop(0, 'rgba(255, 251, 235, 0.96)');
  halo.addColorStop(0.28, 'rgba(253, 224, 71, 0.55)');
  halo.addColorStop(0.65, 'rgba(245, 158, 11, 0.16)');
  halo.addColorStop(1, 'rgba(245, 158, 11, 0)');
  ctx.fillStyle = halo;
  ctx.fillRect(0, 0, w, h);

  ctx.beginPath();
  ctx.arc(sunX, sunY, 58, 0, Math.PI * 2);
  ctx.fillStyle = '#FFFBEB';
  ctx.fill();

  // Layer 2: Multi-depth parallax mountain ridges & savanna hills
  ctx.fillStyle = 'rgba(120, 53, 15, 0.42)';
  ctx.beginPath();
  ctx.moveTo(0, h);
  for (let x = 0; x <= w + 40; x += 40) {
    const ridgeY =
      h * 0.62 +
      Math.sin((x + pan * 0.4) * 0.0045) * 26 +
      Math.cos((x + pan * 0.25) * 0.011) * 12;
    ctx.lineTo(x, ridgeY);
  }
  ctx.lineTo(w, h);
  ctx.closePath();
  ctx.fill();

  // Midground warm savanna horizon
  ctx.fillStyle = '#5C2D0C';
  ctx.beginPath();
  ctx.moveTo(0, h);
  for (let x = 0; x <= w + 32; x += 32) {
    const hillY = h * 0.71 + Math.sin((x + pan * 0.9) * 0.006) * 14;
    ctx.lineTo(x, hillY);
  }
  ctx.lineTo(w, h);
  ctx.closePath();
  ctx.fill();

  // Parallax acacia trees across full width
  const trees = [
    { baseX: 180, scale: 0.92 },
    { baseX: 540, scale: 0.68 },
    { baseX: 980, scale: 1.08 },
    { baseX: 1340, scale: 0.85 },
  ];
  for (const tree of trees) {
    const tx = ((tree.baseX - pan * 1.15) % (w + 300) + (w + 300)) % (w + 300) - 140;
    drawAcaciaTree(ctx, tx, h * 0.73, tree.scale, '#3B1D08');
  }

  // Foreground grass slope
  ctx.fillStyle = '#29150A';
  ctx.beginPath();
  ctx.moveTo(0, h);
  for (let x = 0; x <= w + 24; x += 24) {
    const y = h * 0.78 + Math.sin((x + pan * 1.8) * 0.012) * 8;
    ctx.lineTo(x, y);
  }
  ctx.lineTo(w, h);
  ctx.closePath();
  ctx.fill();

  // Layer 3: Gliding migrating bird flock + striding gazelles
  for (let i = 0; i < 9; i += 1) {
    const bx = ((i * 86 + t * 52 * motionFactor + 140) % (w + 160)) - 80;
    const by = h * 0.25 + Math.sin(t * 2.1 + i * 0.9) * 18 + (i % 3) * 16;
    const flap = Math.sin(t * 9.5 + i * 1.4) * 7 * motionFactor;
    ctx.save();
    ctx.strokeStyle = 'rgba(255, 251, 235, 0.85)';
    ctx.lineWidth = 2.2;
    ctx.beginPath();
    ctx.moveTo(bx - 13, by - flap);
    ctx.quadraticCurveTo(bx - 5, by - 5, bx, by);
    ctx.quadraticCurveTo(bx + 5, by - 5, bx + 13, by - flap);
    ctx.stroke();
    ctx.restore();
  }

  // Thermal updraft progressive stroke curves (Manim/claude-drawing style)
  const drawProg = easeOutCubic(interpolate(localMs, 2_000, 14_000, 0, 1));
  for (let k = 0; k < 3; k += 1) {
    const baseX = w * (0.22 + k * 0.14);
    ctx.save();
    ctx.strokeStyle = 'rgba(254, 243, 199, 0.55)';
    ctx.lineWidth = 2;
    ctx.setLineDash([220 * drawProg, 400]);
    ctx.beginPath();
    ctx.moveTo(baseX, h * 0.7);
    ctx.bezierCurveTo(
      baseX - 30,
      h * 0.54,
      baseX + 36,
      h * 0.42,
      baseX + 8,
      h * 0.24,
    );
    ctx.stroke();
    ctx.restore();
  }

  // Scientific energy flow vector & callout
  const arrowProg = easeOutCubic(interpolate(localMs, 0, 4_500, 0.45, 1));
  drawVectorArrow(ctx, sunX - 54, sunY + 42, w * 0.38, h * 0.68, palette.vectorGold, arrowProg, 2.6);
  drawCalloutBadge(
    ctx,
    w * 0.05,
    h * 0.25,
    'Dòng năng lượng nhiệt đối lưu',
    '680 W/m² · +4.2 m/s',
    palette.vectorGold,
    palette,
    arrowProg,
  );
}

function drawArticulatedCheetah(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  cycle: number,
  scale: number,
  palette: ScenePaletteTokens,
) {
  const flex = Math.sin(cycle); // -1 (bunched) to +1 (extended)
  const stride = Math.cos(cycle);

  ctx.save();
  ctx.translate(cx, cy - Math.abs(flex) * 14);
  ctx.scale(scale, scale);

  // Spine flexion curve (gold highlight for biomechanics)
  const hipX = -68 - flex * 12;
  const hipY = -8 + flex * 6;
  const shoulderX = 56 + flex * 14;
  const shoulderY = -12 - flex * 6;
  const midX = (hipX + shoulderX) / 2;
  const midY = -28 - flex * 16;

  // Tail counterbalance
  ctx.strokeStyle = '#F59E0B';
  ctx.lineWidth = 8;
  ctx.lineCap = 'round';
  ctx.beginPath();
  ctx.moveTo(hipX - 4, hipY);
  ctx.quadraticCurveTo(hipX - 56, hipY - 14 + stride * 12, hipX - 104, hipY + 4 - stride * 10);
  ctx.stroke();

  // Hind legs
  const drawLeg = (ox: number, oy: number, kneeX: number, kneeY: number, pawX: number, pawY: number, alpha: number) => {
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.strokeStyle = '#FDE68A';
    ctx.lineWidth = 9;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.beginPath();
    ctx.moveTo(ox, oy);
    ctx.lineTo(kneeX, kneeY);
    ctx.lineTo(pawX, pawY);
    ctx.stroke();
    ctx.restore();
  };

  drawLeg(hipX, hipY + 6, hipX - 18 - stride * 24, hipY + 38, hipX - 46 - stride * 44, hipY + 72 - Math.max(0, flex) * 14, 0.55);
  drawLeg(hipX + 4, hipY + 6, hipX + 10 - flex * 28, hipY + 42, hipX - 16 - flex * 52, hipY + 74, 1);

  // Front legs
  drawLeg(shoulderX - 6, shoulderY + 6, shoulderX + 16 + stride * 26, shoulderY + 38, shoulderX + 42 + stride * 48, shoulderY + 70, 0.55);
  drawLeg(shoulderX, shoulderY + 6, shoulderX + 24 + flex * 28, shoulderY + 40, shoulderX + 54 + flex * 54, shoulderY + 72 - Math.max(0, -flex) * 12, 1);

  // Muscular streamlined torso
  ctx.fillStyle = '#F59E0B';
  ctx.beginPath();
  ctx.moveTo(hipX - 8, hipY + 4);
  ctx.quadraticCurveTo(midX, midY - 12, shoulderX + 14, shoulderY - 4);
  ctx.quadraticCurveTo(shoulderX + 26, shoulderY + 14, shoulderX - 4, shoulderY + 20);
  ctx.quadraticCurveTo(midX, midY + 26, hipX - 12, hipY + 18);
  ctx.closePath();
  ctx.fill();

  // Head & neck
  ctx.beginPath();
  ctx.ellipse(shoulderX + 34, shoulderY - 10, 22, 13, -0.14, 0, Math.PI * 2);
  ctx.fill();
  ctx.beginPath();
  ctx.arc(shoulderX + 24, shoulderY - 22, 5, 0, Math.PI * 2);
  ctx.fill();

  // Iconic dark spots along flank
  ctx.fillStyle = '#451A03';
  const spots = [
    [-40, -6], [-20, -10], [0, -11], [22, -8], [40, -5],
    [-28, 3], [-6, 2], [16, 4], [34, 4],
  ];
  for (const [sx, sy] of spots) {
    ctx.beginPath();
    ctx.arc(sx, sy + (midY + 24) * 0.25, 3.2, 0, Math.PI * 2);
    ctx.fill();
  }

  // Manim-style elastic spine curve overlay
  ctx.strokeStyle = palette.vectorCyan;
  ctx.lineWidth = 3;
  ctx.setLineDash([8, 6]);
  ctx.beginPath();
  ctx.moveTo(hipX, hipY - 12);
  ctx.quadraticCurveTo(midX, midY - 18, shoulderX, shoulderY - 14);
  ctx.stroke();
  ctx.setLineDash([]);

  ctx.restore();
}

function drawCheetahScene(
  ctx: CanvasRenderingContext2D,
  w: number,
  h: number,
  localMs: number,
  motionFactor: number,
  palette: ScenePaletteTokens,
) {
  const t = localMs / 1000;
  const speedNorm = easeOutCubic(interpolate(localMs, 0, 12_000, 0.25, 1));
  const currentKmh = Math.round(interpolate(speedNorm, 0.25, 1, 34, 112));
  const parallax = t * 240 * speedNorm * motionFactor;

  // Layer 1: Warm amber dusk savanna gradient (full-bleed)
  const bg = ctx.createLinearGradient(0, 0, 0, h);
  bg.addColorStop(0, '#1E293B');
  bg.addColorStop(0.38, '#7C2D12');
  bg.addColorStop(0.7, '#D97706');
  bg.addColorStop(1, '#1C1917');
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, w, h);

  // Motion-streak atmosphere lines
  ctx.save();
  ctx.strokeStyle = 'rgba(254, 243, 199, 0.16)';
  ctx.lineWidth = 1.6;
  for (let i = 0; i < 16; i += 1) {
    const sx = w - (((parallax * (1.2 + (i % 4) * 0.35) + i * 190) % (w + 260)) - 60);
    const sy = h * (0.14 + (i % 8) * 0.085);
    ctx.beginPath();
    ctx.moveTo(sx, sy);
    ctx.lineTo(sx + 65 + (i % 3) * 35, sy);
    ctx.stroke();
  }
  ctx.restore();

  // Layer 2: Fast parallax horizon + dust ground
  ctx.fillStyle = '#431407';
  ctx.beginPath();
  ctx.moveTo(0, h);
  for (let x = 0; x <= w + 40; x += 40) {
    ctx.lineTo(x, h * 0.66 + Math.sin((x + parallax * 0.22) * 0.006) * 14);
  }
  ctx.lineTo(w, h);
  ctx.closePath();
  ctx.fill();

  ctx.fillStyle = '#271208';
  ctx.fillRect(0, h * 0.72, w, h * 0.28);

  // Ground metric ruler ticks (Manim biomechanics track)
  ctx.save();
  ctx.strokeStyle = 'rgba(251, 191, 36, 0.4)';
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(0, h * 0.735);
  ctx.lineTo(w, h * 0.735);
  ctx.stroke();
  const tickSpacing = 96;
  const tickOffset = parallax % tickSpacing;
  for (let x = -tickOffset; x < w + tickSpacing; x += tickSpacing) {
    ctx.beginPath();
    ctx.moveTo(x, h * 0.725);
    ctx.lineTo(x, h * 0.748);
    ctx.stroke();
  }
  ctx.restore();

  // Layer 3: Articulated Cheetah Hero
  const cheetahX = w * 0.48 + Math.sin(t * 1.2) * 16 * motionFactor;
  const cheetahY = h * 0.6;
  const cycle = t * 11.5 * motionFactor;
  drawArticulatedCheetah(ctx, cheetahX, cheetahY, cycle, 1.45, palette);

  // Stride length bracket Δx = 7.0 m
  const bracketProg = easeOutCubic(interpolate(localMs, 5_000, 10_000, 0, 1));
  if (bracketProg > 0.05) {
    const bx1 = cheetahX - 160;
    const bx2 = bx1 + 320 * bracketProg;
    const by = h * 0.78;
    ctx.save();
    ctx.strokeStyle = palette.vectorGold;
    ctx.lineWidth = 2.2;
    ctx.beginPath();
    ctx.moveTo(bx1, by - 8);
    ctx.lineTo(bx1, by);
    ctx.lineTo(bx2, by);
    ctx.lineTo(bx2, by - 8);
    ctx.stroke();
    ctx.font = `700 14px ${palette.fontMono}`;
    ctx.fillStyle = '#FEF3C7';
    ctx.fillText('Sải bước Δx = 7.0 m', bx1 + 88, by + 18);
    ctx.restore();
  }

  // Velocity vector + HUD telemetry
  drawVectorArrow(
    ctx,
    cheetahX + 125,
    cheetahY - 38,
    cheetahX + 275,
    cheetahY - 38,
    palette.vectorCyan,
    easeOutCubic(interpolate(localMs, 1_500, 5_000, 0, 1)),
    3,
  );

  drawCalloutBadge(
    ctx,
    w * 0.05,
    h * 0.25,
    'Vận tốc tức thời · Cơ sinh học',
    `${currentKmh} km/h · 3.0s`,
    palette.vectorCyan,
    palette,
    1,
  );
  drawCalloutBadge(
    ctx,
    w * 0.72,
    h * 0.25,
    'Độ uốn cột sống đàn hồi',
    'Δθ = 42° · Lò xo cơ học',
    palette.vectorGold,
    palette,
    easeOutCubic(interpolate(localMs, 0, 4_000, 0.5, 1)),
  );
}

function drawRainforestScene(
  ctx: CanvasRenderingContext2D,
  w: number,
  h: number,
  localMs: number,
  motionFactor: number,
  palette: ScenePaletteTokens,
) {
  const t = localMs / 1000;
  const drift = t * 24 * motionFactor;

  // Layer 1: Lush misty emerald rainforest gradient
  const bg = ctx.createLinearGradient(0, 0, w, h);
  bg.addColorStop(0, '#052E16');
  bg.addColorStop(0.45, '#065F46');
  bg.addColorStop(0.85, '#0F766E');
  bg.addColorStop(1, '#022C22');
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, w, h);

  // Diagonal volumetric sunbeams filtering through canopy
  ctx.save();
  for (let i = 0; i < 4; i += 1) {
    const rx = w * (0.14 + i * 0.24) + Math.sin(t * 0.4 + i) * 24 * motionFactor;
    const beam = ctx.createLinearGradient(rx, 0, rx + 140, h);
    beam.addColorStop(0, 'rgba(167, 243, 208, 0.16)');
    beam.addColorStop(1, 'rgba(167, 243, 208, 0)');
    ctx.fillStyle = beam;
    ctx.beginPath();
    ctx.moveTo(rx, 0);
    ctx.lineTo(rx + 95, 0);
    ctx.lineTo(rx + 250, h);
    ctx.lineTo(rx + 120, h);
    ctx.closePath();
    ctx.fill();
  }
  ctx.restore();

  // Layer 2: Layered rainforest leaves & glowing botanical pollen
  for (let i = 0; i < 8; i += 1) {
    const lx = ((i * 210 - drift * 0.6) % (w + 260) + (w + 260)) % (w + 260) - 100;
    const ly = i % 2 === 0 ? h * 0.08 : h * 0.86;
    ctx.save();
    ctx.translate(lx, ly);
    ctx.rotate(Math.sin(t + i) * 0.08 * motionFactor + (i % 2 === 0 ? 0.35 : -0.3));
    ctx.fillStyle = i % 2 === 0 ? 'rgba(6, 78, 59, 0.72)' : 'rgba(4, 47, 46, 0.8)';
    ctx.beginPath();
    ctx.ellipse(0, 0, 120, 32, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  // Hibiscus nectar flower on the right
  const flowerX = w * 0.72;
  const flowerY = h * 0.54 + Math.sin(t * 1.4) * 5 * motionFactor;
  ctx.save();
  ctx.strokeStyle = '#10B981';
  ctx.lineWidth = 6;
  ctx.beginPath();
  ctx.moveTo(w * 0.88, h * 0.88);
  ctx.quadraticCurveTo(w * 0.81, h * 0.66, flowerX + 28, flowerY + 8);
  ctx.stroke();

  const petals = [
    [-20, -28, -0.5],
    [12, -32, 0.2],
    [32, -6, 0.8],
    [10, 26, 1.2],
    [-22, 22, -1.1],
  ];
  for (const [px, py, rot] of petals) {
    ctx.save();
    ctx.translate(flowerX + px, flowerY + py);
    ctx.rotate(rot);
    ctx.fillStyle = '#FB7185';
    ctx.beginPath();
    ctx.ellipse(0, 0, 34, 18, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }
  ctx.fillStyle = '#FDE047';
  ctx.beginPath();
  ctx.arc(flowerX, flowerY, 12, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();

  // Layer 3: Hovering Hummingbird + Progressive Figure-8 Aerodynamic Lemniscate
  const birdX = w * 0.47 + Math.sin(t * 2.2) * 8 * motionFactor;
  const birdY = h * 0.49 + Math.cos(t * 3.1) * 7 * motionFactor;

  // Figure-8 wingbeat trajectory (∞) drawn progressively
  const fig8Prog = easeOutCubic(interpolate(localMs, 0, 6_000, 0.58, 1));
  ctx.save();
  ctx.translate(birdX - 12, birdY - 34);
  ctx.strokeStyle = palette.vectorCyan;
  ctx.lineWidth = 3;
  ctx.beginPath();
  const maxSteps = Math.floor(120 * fig8Prog);
  for (let s = 0; s <= maxSteps; s += 1) {
    const theta = (s / 120) * Math.PI * 2;
    const denom = 1 + Math.sin(theta) * Math.sin(theta);
    const x = (128 * Math.cos(theta)) / denom;
    const y = (68 * Math.sin(theta) * Math.cos(theta)) / denom;
    if (s === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.stroke();

  // Orbiting vortex bead along figure-8
  if (fig8Prog > 0.2) {
    const activeTheta = (t * 6.5 * motionFactor) % (Math.PI * 2);
    const denom = 1 + Math.sin(activeTheta) * Math.sin(activeTheta);
    const vx = (128 * Math.cos(activeTheta)) / denom;
    const vy = (68 * Math.sin(activeTheta) * Math.cos(activeTheta)) / denom;
    ctx.fillStyle = '#E0F2FE';
    ctx.beginPath();
    ctx.arc(vx, vy, 6, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();

  // Hummingbird body & rapid iridescent wings
  ctx.save();
  ctx.translate(birdX, birdY);

  // Translucent motion-blur wing fan (80 Hz effect)
  const wingPhase = Math.sin(t * 38 * motionFactor);
  ctx.fillStyle = 'rgba(56, 189, 248, 0.24)';
  ctx.beginPath();
  ctx.ellipse(-28, -32, 68, 22, -0.45 + wingPhase * 0.25, 0, Math.PI * 2);
  ctx.ellipse(24, -26, 56, 18, 0.4 - wingPhase * 0.25, 0, Math.PI * 2);
  ctx.fill();

  // Tail feathers
  ctx.fillStyle = '#0D9488';
  ctx.beginPath();
  ctx.moveTo(-26, 18);
  ctx.lineTo(-82, 56);
  ctx.lineTo(-64, 68);
  ctx.lineTo(-14, 28);
  ctx.closePath();
  ctx.fill();

  // Emerald iridescent torso
  const bodyGrad = ctx.createLinearGradient(-30, -20, 40, 30);
  bodyGrad.addColorStop(0, '#34D399');
  bodyGrad.addColorStop(0.6, '#10B981');
  bodyGrad.addColorStop(1, '#047857');
  ctx.fillStyle = bodyGrad;
  ctx.beginPath();
  ctx.ellipse(0, 6, 42, 22, -0.32, 0, Math.PI * 2);
  ctx.fill();

  // Head + ruby throat + slender beak reaching nectar
  ctx.beginPath();
  ctx.arc(38, -12, 16, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = '#F43F5E';
  ctx.beginPath();
  ctx.ellipse(42, -3, 10, 7, 0.2, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = '#0F172A';
  ctx.beginPath();
  ctx.arc(44, -15, 3, 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = '#E2E8F0';
  ctx.lineWidth = 3.2;
  ctx.beginPath();
  ctx.moveTo(52, -12);
  ctx.lineTo(132, 8);
  ctx.stroke();
  ctx.restore();

  // Lift vector F_lift pointing straight up
  const liftProg = easeOutCubic(interpolate(localMs, 0, 5_000, 0.55, 1));
  drawVectorArrow(ctx, birdX, birdY - 72, birdX, birdY - 178, palette.vectorEmerald, liftProg, 3.2);

  drawCalloutBadge(
    ctx,
    w * 0.05,
    h * 0.25,
    'Quỹ đạo cánh số 8 (∞)',
    '80 nhịp/giây · Lực nâng kép',
    palette.vectorEmerald,
    palette,
    1,
  );
  drawCalloutBadge(
    ctx,
    w * 0.05,
    h * 0.36,
    'Xoáy nâng khí động học',
    '75% đẩy xuống · 25% kéo lên',
    palette.vectorCyan,
    palette,
    liftProg,
  );
}

function drawOceanScene(
  ctx: CanvasRenderingContext2D,
  w: number,
  h: number,
  localMs: number,
  motionFactor: number,
  palette: ScenePaletteTokens,
) {
  const t = localMs / 1000;

  // Layer 1: Deep ocean thermocline gradient (full-bleed)
  const bg = ctx.createLinearGradient(0, 0, 0, h);
  bg.addColorStop(0, '#0C4A6E');
  bg.addColorStop(0.35, '#075985');
  bg.addColorStop(0.75, '#082F49');
  bg.addColorStop(1, '#020617');
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, w, h);

  // Underwater caustic surface shimmer
  ctx.save();
  for (let i = 0; i < 6; i += 1) {
    const cx = w * (0.1 + i * 0.17) + Math.sin(t * 0.8 + i) * 30 * motionFactor;
    const g = ctx.createLinearGradient(cx, 0, cx + 60, h * 0.55);
    g.addColorStop(0, 'rgba(125, 211, 252, 0.18)');
    g.addColorStop(1, 'rgba(125, 211, 252, 0)');
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.moveTo(cx, 0);
    ctx.lineTo(cx + 55, 0);
    ctx.lineTo(cx + 125, h * 0.55);
    ctx.lineTo(cx + 35, h * 0.55);
    ctx.closePath();
    ctx.fill();
  }
  ctx.restore();

  // Layer 2: Deep reef silhouette & rising oxygen bubbles
  ctx.fillStyle = '#02182B';
  ctx.beginPath();
  ctx.moveTo(0, h);
  for (let x = 0; x <= w + 32; x += 32) {
    ctx.lineTo(x, h * 0.82 + Math.sin((x + t * 28 * motionFactor) * 0.009) * 18);
  }
  ctx.lineTo(w, h);
  ctx.closePath();
  ctx.fill();

  for (let b = 0; b < 18; b += 1) {
    const bx = ((b * 91 + Math.sin(t + b) * 18) % w + w) % w;
    const by = h - (((t * (32 + (b % 4) * 12) * motionFactor + b * 67) % h + h) % h);
    ctx.beginPath();
    ctx.arc(bx, by, 2 + (b % 3) * 1.4, 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(186, 230, 253, 0.28)';
    ctx.fill();
  }

  // Layer 3: Articulated Swimming Dolphin (left) + Sonar Waves + Fish School (right)
  const dolX = w * 0.28;
  const dolY = h * 0.49 + Math.sin(t * 1.8) * 12 * motionFactor;
  const tailSwing = Math.sin(t * 5.2 * motionFactor) * 16;

  ctx.save();
  ctx.translate(dolX, dolY);
  const bodyGrad = ctx.createLinearGradient(-120, -40, 120, 40);
  bodyGrad.addColorStop(0, '#38BDF8');
  bodyGrad.addColorStop(0.55, '#0284C7');
  bodyGrad.addColorStop(1, '#BAE6FD');
  ctx.fillStyle = bodyGrad;

  // Streamlined dolphin body
  ctx.beginPath();
  ctx.moveTo(118, 4); // rostrum tip
  ctx.quadraticCurveTo(96, -24, 54, -26); // melon
  ctx.quadraticCurveTo(-18, -36, -98, -6 + tailSwing * 0.5);
  ctx.lineTo(-144, -20 + tailSwing); // upper fluke
  ctx.quadraticCurveTo(-124, tailSwing, -142, 22 + tailSwing); // lower fluke
  ctx.lineTo(-94, 12 + tailSwing * 0.5);
  ctx.quadraticCurveTo(-12, 34, 64, 18);
  ctx.quadraticCurveTo(98, 16, 118, 4);
  ctx.closePath();
  ctx.fill();

  // Dorsal & pectoral fins
  ctx.fillStyle = '#0369A1';
  ctx.beginPath();
  ctx.moveTo(-18, -28);
  ctx.quadraticCurveTo(-40, -64, -56, -20);
  ctx.closePath();
  ctx.fill();
  ctx.beginPath();
  ctx.moveTo(22, 16);
  ctx.quadraticCurveTo(0, 56, -20, 22);
  ctx.closePath();
  ctx.fill();

  // Acoustic melon glow
  const melonGlow = ctx.createRadialGradient(78, -10, 4, 78, -10, 26);
  melonGlow.addColorStop(0, 'rgba(125, 211, 252, 0.95)');
  melonGlow.addColorStop(1, 'rgba(125, 211, 252, 0)');
  ctx.fillStyle = melonGlow;
  ctx.beginPath();
  ctx.arc(78, -10, 26, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();

  // Expanding outgoing echolocation sonar arcs (cyan) + returning echo arcs (gold)
  const emitterX = dolX + 120;
  const emitterY = dolY - 2;
  const targetX = w * 0.79;
  const targetY = h * 0.48;

  for (let p = 0; p < 5; p += 1) {
    const phase = ((t * 0.95 * motionFactor + p * 0.2) % 1);
    const radius = 32 + phase * 480;
    ctx.save();
    ctx.strokeStyle = palette.vectorCyan;
    ctx.globalAlpha = (1 - phase) * 0.72;
    ctx.lineWidth = 2.6;
    ctx.beginPath();
    ctx.arc(emitterX, emitterY, radius, -0.44, 0.44);
    ctx.stroke();
    ctx.restore();
  }

  // Echo reflection arcs from target fish school back to dolphin jaw
  if (localMs > 6_000) {
    for (let e = 0; e < 3; e += 1) {
      const phase = ((t * 0.85 * motionFactor + e * 0.33) % 1);
      const radius = 26 + phase * 410;
      ctx.save();
      ctx.strokeStyle = palette.vectorGold;
      ctx.globalAlpha = (1 - phase) * 0.6;
      ctx.lineWidth = 2;
      ctx.setLineDash([7, 7]);
      ctx.beginPath();
      ctx.arc(targetX, targetY, radius, Math.PI - 0.36, Math.PI + 0.36);
      ctx.stroke();
      ctx.restore();
    }
  }

  // Shimmering school of fish
  for (let f = 0; f < 11; f += 1) {
    const fx = targetX + Math.cos(f * 1.3 + t) * 44;
    const fy = targetY + Math.sin(f * 1.7 + t * 1.4) * 52;
    ctx.save();
    ctx.translate(fx, fy);
    ctx.fillStyle = '#E0F2FE';
    ctx.beginPath();
    ctx.ellipse(0, 0, 12, 5, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(10, 0);
    ctx.lineTo(18, -5);
    ctx.lineTo(18, 5);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }

  // Distance / echo timing annotation
  drawCalloutBadge(
    ctx,
    w * 0.06,
    h * 0.22,
    'Thủy âm định vị (Echolocation)',
    'v = 1.500 m/s · Δt = 13.4 ms',
    palette.vectorCyan,
    palette,
    1,
  );
  drawCalloutBadge(
    ctx,
    w * 0.67,
    h * 0.22,
    'Sóng phản xạ mục tiêu',
    'Độ phân giải 3D < 2 cm',
    palette.vectorGold,
    palette,
    easeOutCubic(interpolate(localMs, 7_000, 12_000, 0, 1)),
  );
}

function drawMigrationScene(
  ctx: CanvasRenderingContext2D,
  w: number,
  h: number,
  localMs: number,
  motionFactor: number,
  palette: ScenePaletteTokens,
) {
  const t = localMs / 1000;

  // Layer 1: Twilight polar-to-equator orbital sky gradient (full-bleed)
  const bg = ctx.createLinearGradient(0, 0, 0, h);
  bg.addColorStop(0, '#020617');
  bg.addColorStop(0.42, '#0F172A');
  bg.addColorStop(0.75, '#1E3A8A');
  bg.addColorStop(1, '#0C4A6E');
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, w, h);

  // Subtle starfield
  for (let i = 0; i < 48; i += 1) {
    const sx = ((i * 173) % w);
    const sy = ((i * 89) % Math.round(h * 0.56));
    const twinkle = 0.35 + 0.55 * Math.abs(Math.sin(t * 1.4 + i));
    ctx.fillStyle = `rgba(226, 232, 240, ${twinkle.toFixed(2)})`;
    ctx.beginPath();
    ctx.arc(sx, sy, (i % 3 === 0 ? 2 : 1.2), 0, Math.PI * 2);
    ctx.fill();
  }

  // Layer 2: Curved Earth horizon & latitude wireframe
  const globeCx = w * 0.5;
  const globeCy = h * 1.42;
  const globeR = w * 0.68;

  const atmoGlow = ctx.createRadialGradient(globeCx, globeCy, globeR - 30, globeCx, globeCy, globeR + 130);
  atmoGlow.addColorStop(0, 'rgba(56, 189, 248, 0.35)');
  atmoGlow.addColorStop(0.5, 'rgba(37, 99, 235, 0.14)');
  atmoGlow.addColorStop(1, 'rgba(37, 99, 235, 0)');
  ctx.fillStyle = atmoGlow;
  ctx.fillRect(0, 0, w, h);

  ctx.save();
  ctx.beginPath();
  ctx.arc(globeCx, globeCy, globeR, Math.PI * 1.15, Math.PI * 1.85);
  ctx.fillStyle = '#0B3B66';
  ctx.fill();
  ctx.strokeStyle = 'rgba(147, 197, 253, 0.65)';
  ctx.lineWidth = 2.5;
  ctx.stroke();

  // Geomagnetic dipole field arcs drawn progressively
  const fieldProg = easeInOutCubic(interpolate(localMs, 1_500, 14_000, 0, 1));
  const fieldColors = [palette.vectorCyan, palette.vectorEmerald, palette.vectorGold];
  for (let f = 0; f < 3; f += 1) {
    ctx.save();
    ctx.strokeStyle = fieldColors[f];
    ctx.globalAlpha = 0.72 - f * 0.14;
    ctx.lineWidth = 2.2;
    ctx.setLineDash([760 * fieldProg, 900]);
    ctx.beginPath();
    ctx.moveTo(w * (0.12 + f * 0.05), h * 0.64);
    ctx.bezierCurveTo(
      w * 0.32,
      h * (0.14 + f * 0.09),
      w * 0.68,
      h * (0.14 + f * 0.09),
      w * (0.88 - f * 0.05),
      h * 0.64,
    );
    ctx.stroke();
    ctx.restore();
  }
  ctx.restore();

  // Layer 3: Migrating Arctic Tern following geomagnetic arc + Whale below horizon
  const flightT = easeInOutCubic(interpolate(localMs, 2_000, 42_000, 0.08, 0.92));
  const p0x = w * 0.12;
  const p0y = h * 0.64;
  const c1x = w * 0.32;
  const c1y = h * 0.14;
  const c2x = w * 0.68;
  const c2y = h * 0.14;
  const p3x = w * 0.88;
  const p3y = h * 0.64;

  const inv = 1 - flightT;
  const ternX =
    inv * inv * inv * p0x +
    3 * inv * inv * flightT * c1x +
    3 * inv * flightT * flightT * c2x +
    flightT * flightT * flightT * p3x;
  const ternY =
    inv * inv * inv * p0y +
    3 * inv * inv * flightT * c1y +
    3 * inv * flightT * flightT * c2y +
    flightT * flightT * flightT * p3y;

  // Glowing navigation beacon around Arctic tern
  const beacon = ctx.createRadialGradient(ternX, ternY, 2, ternX, ternY, 34);
  beacon.addColorStop(0, 'rgba(254, 243, 199, 0.9)');
  beacon.addColorStop(1, 'rgba(254, 243, 199, 0)');
  ctx.fillStyle = beacon;
  ctx.beginPath();
  ctx.arc(ternX, ternY, 34, 0, Math.PI * 2);
  ctx.fill();

  const wingFlap = Math.sin(t * 9 * motionFactor) * 11;
  ctx.save();
  ctx.translate(ternX, ternY);
  ctx.strokeStyle = '#FFFFFF';
  ctx.lineWidth = 3.2;
  ctx.lineCap = 'round';
  ctx.beginPath();
  ctx.moveTo(-22, -wingFlap);
  ctx.quadraticCurveTo(-8, -8, 0, 0);
  ctx.quadraticCurveTo(8, -8, 22, -wingFlap);
  ctx.stroke();
  ctx.restore();

  // Migrating whale silhouette gliding across ocean curve
  const whaleX = w * interpolate(localMs, 0, 45_000, 0.24, 0.74);
  const whaleY = h * 0.72 + Math.sin(t * 1.2) * 5 * motionFactor;
  ctx.save();
  ctx.translate(whaleX, whaleY);
  ctx.fillStyle = 'rgba(147, 197, 253, 0.42)';
  ctx.beginPath();
  ctx.moveTo(74, 0);
  ctx.quadraticCurveTo(34, -22, -32, -12);
  ctx.lineTo(-76, -20);
  ctx.lineTo(-64, 0);
  ctx.lineTo(-76, 18);
  ctx.lineTo(-28, 12);
  ctx.quadraticCurveTo(36, 22, 74, 0);
  ctx.closePath();
  ctx.fill();
  ctx.restore();

  drawCalloutBadge(
    ctx,
    w * 0.06,
    h * 0.22,
    'Từ trường sinh học toàn cầu',
    'B ≈ 25–65 µT · Định hướng 2 cực',
    palette.vectorCyan,
    palette,
    1,
  );
  drawCalloutBadge(
    ctx,
    w * 0.68,
    h * 0.22,
    'Hành trình Nhạn Bắc Cực',
    '70.000 km / năm',
    palette.vectorGold,
    palette,
    easeOutCubic(interpolate(localMs, 4_000, 10_000, 0, 1)),
  );
}

function wrapVietnameseText(
  ctx: CanvasRenderingContext2D,
  text: string,
  maxWidth: number,
): string[] {
  const words = text.trim().split(/\s+/);
  const lines: string[] = [];
  let current = '';

  for (const word of words) {
    const candidate = current ? `${current} ${word}` : word;
    if (ctx.measureText(candidate).width <= maxWidth) {
      current = candidate;
    } else {
      if (current) lines.push(current);
      current = word;
    }
  }
  if (current) lines.push(current);
  return lines.slice(0, 2);
}

export function renderMotionFrame(
  ctx: CanvasRenderingContext2D,
  options: RenderFrameOptions,
): void {
  const { frame, width: w, height: h, activeCue, palette, reducedMotion, speakingLevel } = options;
  const timeMs = frameToMs(frame);
  const chapter = getChapterForMs(timeMs);
  const localMs = Math.max(0, timeMs - chapter.start_ms);
  const localFrame = Math.round((localMs / 1000) * MOTION_FPS);
  const motionFactor = reducedMotion ? 0.14 : 1;

  ctx.save();
  ctx.clearRect(0, 0, w, h);

  // Subtle continuous camera breathing scale (never static slide!)
  const camZoom = 1 + (reducedMotion ? 0 : 0.014 * Math.sin((timeMs / 1000) * 0.35));
  ctx.translate(w / 2, h / 2);
  ctx.scale(camZoom, camZoom);
  ctx.translate(-w / 2, -h / 2);

  // Render active biome full-bleed across entire 16:9 canvas
  switch (chapter.biome) {
    case 'savanna':
      drawSavannaScene(ctx, w, h, localMs, motionFactor, palette);
      break;
    case 'cheetah':
      drawCheetahScene(ctx, w, h, localMs, motionFactor, palette);
      break;
    case 'rainforest':
      drawRainforestScene(ctx, w, h, localMs, motionFactor, palette);
      break;
    case 'ocean':
      drawOceanScene(ctx, w, h, localMs, motionFactor, palette);
      break;
    case 'migration':
      drawMigrationScene(ctx, w, h, localMs, motionFactor, palette);
      break;
  }

  ctx.restore();

  // Gentle cross-chapter atmospheric continuity wash (only 450ms at chapter seam, never fade-to-black)
  const chapterDur = chapter.end_ms - chapter.start_ms;
  if (localMs < 450 && chapter.id > 1) {
    const washAlpha = (1 - localMs / 450) * 0.22;
    ctx.fillStyle = `rgba(15, 23, 42, ${washAlpha.toFixed(3)})`;
    ctx.fillRect(0, 0, w, h);
  } else if (chapterDur - localMs < 350 && chapter.id < MOTION_CHAPTERS.length) {
    const washAlpha = (1 - (chapterDur - localMs) / 350) * 0.16;
    ctx.fillStyle = `rgba(15, 23, 42, ${washAlpha.toFixed(3)})`;
    ctx.fillRect(0, 0, w, h);
  }

  // Layer 4A: Top Safe-Area Editorial Chapter HUD (left >= 5%, top >= 4.5%)
  const safeLeft = Math.round(w * 0.05);
  const safeTop = Math.round(h * 0.048);
  const introSpring = springProgress(localFrame, MOTION_FPS, 140, 20);
  const titleOffsetY = reducedMotion ? 0 : (1 - Math.min(1, introSpring)) * 14;

  ctx.save();
  ctx.translate(0, titleOffsetY);
  const chapterBadgeText = `CHƯƠNG 0${chapter.id} / 05 · ${chapter.title.toUpperCase()}`;
  ctx.font = `700 13px ${palette.fontSans}`;
  const badgeW = ctx.measureText(chapterBadgeText).width + 36;
  drawRoundedRect(ctx, safeLeft, safeTop, badgeW, 32, 999);
  ctx.fillStyle = 'rgba(15, 23, 42, 0.72)';
  ctx.fill();
  ctx.strokeStyle = 'rgba(255, 255, 255, 0.2)';
  ctx.lineWidth = 1;
  ctx.stroke();

  // Active pulse dot
  ctx.fillStyle = palette.captionAccent;
  ctx.beginPath();
  ctx.arc(safeLeft + 16, safeTop + 16, 4.5, 0, Math.PI * 2);
  ctx.fill();

  ctx.fillStyle = '#F8FAFC';
  ctx.fillText(chapterBadgeText, safeLeft + 28, safeTop + 20.5);

  // Opening chapter display title (fades cleanly after first 6.5s of chapter to keep stage uncluttered)
  const heroTitleAlpha =
    localMs < 5_800
      ? clamp(introSpring, 0, 1)
      : interpolate(localMs, 5_800, 6_800, 1, 0);
  if (heroTitleAlpha > 0.02) {
    ctx.globalAlpha = heroTitleAlpha;
    ctx.font = `700 32px ${palette.fontSans}`;
    ctx.fillStyle = '#FFFFFF';
    ctx.shadowColor = 'rgba(15, 23, 42, 0.55)';
    ctx.shadowBlur = 12;
    ctx.fillText(chapter.title, safeLeft, safeTop + 74);

    ctx.shadowBlur = 0;
    ctx.font = `500 15.5px ${palette.fontSans}`;
    ctx.fillStyle = 'rgba(241, 245, 249, 0.92)';
    ctx.fillText(chapter.subtitle, safeLeft, safeTop + 100);
  }
  ctx.restore();

  // Top-right deterministic timecode pill
  const timeLabel = `${formatTimecode(timeMs)} / ${formatTimecode(MOTION_TOTAL_DURATION_MS)} · F${String(frame).padStart(4, '0')}`;
  ctx.save();
  ctx.font = `600 13px ${palette.fontMono}`;
  const tcW = ctx.measureText(timeLabel).width + 26;
  const tcX = w - safeLeft - tcW;
  drawRoundedRect(ctx, tcX, safeTop, tcW, 32, 999);
  ctx.fillStyle = 'rgba(15, 23, 42, 0.72)';
  ctx.fill();
  ctx.strokeStyle = 'rgba(255, 255, 255, 0.16)';
  ctx.lineWidth = 1;
  ctx.stroke();
  ctx.fillStyle = '#E2E8F0';
  ctx.fillText(timeLabel, tcX + 13, safeTop + 20.5);
  ctx.restore();

  // Layer 4B: High-Contrast Kinetic Vietnamese Subtitle anchored strictly at bottom >= 8%
  if (activeCue) {
    const cueElapsed = Math.max(0, timeMs - activeCue.start_ms);
    const cueDuration = Math.max(1, activeCue.end_ms - activeCue.start_ms);
    const cueProgress = clamp(cueElapsed / cueDuration, 0, 1);
    const fadeIn = interpolate(cueElapsed, 0, 160, 0.9, 1);
    const fadeOut = interpolate(activeCue.end_ms - timeMs, 0, 160, 0.9, 1);
    const alpha = clamp(Math.min(fadeIn, fadeOut), 0, 1);

    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.font = `600 24px ${palette.fontSans}`;
    const maxTextWidth = w * 0.78;
    const lines = wrapVietnameseText(ctx, activeCue.text, maxTextWidth);
    const lineHeight = 34;
    const padX = 28;
    const padY = 16;

    const widestLine = Math.max(...lines.map((ln) => ctx.measureText(ln).width), 280);
    const boxW = Math.min(w * 0.88, widestLine + padX * 2);
    const boxH = lines.length * lineHeight + padY * 2 + 6;
    const boxX = (w - boxW) / 2;
    // Enforce DESIGN.md bottom safe margin >= 8% (y + boxH <= h * 0.92)
    const safeBottomY = Math.floor(h * 0.92);
    const boxY = safeBottomY - boxH;

    drawRoundedRect(ctx, boxX, boxY, boxW, boxH, 16);
    ctx.fillStyle = palette.captionBg;
    ctx.fill();
    ctx.strokeStyle = palette.captionBorder;
    ctx.lineWidth = 1.25;
    ctx.stroke();

    // Subtle real-time voice-synced progress line along bottom edge of subtitle box
    const barW = (boxW - 36) * cueProgress;
    ctx.fillStyle = 'rgba(255, 255, 255, 0.14)';
    ctx.fillRect(boxX + 18, boxY + boxH - 6, boxW - 36, 3);
    ctx.fillStyle = palette.captionAccent;
    ctx.fillRect(boxX + 18, boxY + boxH - 6, barW, 3);

    // Live audio indicator dot on top-left inside caption pill when voice active
    if (speakingLevel > 0.12) {
      ctx.fillStyle = palette.vectorEmerald;
      ctx.beginPath();
      ctx.arc(boxX + 16, boxY + 18, 3.5 + speakingLevel * 2, 0, Math.PI * 2);
      ctx.fill();
    }

    ctx.fillStyle = palette.captionText;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    lines.forEach((line, idx) => {
      const ly = boxY + padY + idx * lineHeight + lineHeight * 0.48;
      ctx.fillText(line, w / 2, ly);
    });
    ctx.restore();
  }
}
