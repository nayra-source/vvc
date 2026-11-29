interface Rgb {
  r: number;
  g: number;
  b: number;
}

const TOKENS = {
  canvas: '#E9F1FA',
  accent: '#00ABE4',
  surface: '#FFFFFF',
  ink: '#0F2237',
  ink2: '#4A5D73',
  ink3: '#7A8BA0',
  accentInk: '#00729A',
  ok: '#1E9E6A',
  warn: '#C98A0B',
  danger: '#D64550',
} as const;

function hexToRgb(hex: string): Rgb {
  const clean = hex.replace('#', '');
  return {
    r: Number.parseInt(clean.slice(0, 2), 16),
    g: Number.parseInt(clean.slice(2, 4), 16),
    b: Number.parseInt(clean.slice(4, 6), 16),
  };
}

function blendRgbaOver(fg: Rgb, alpha: number, bg: Rgb): Rgb {
  return {
    r: Math.round(fg.r * alpha + bg.r * (1 - alpha)),
    g: Math.round(fg.g * alpha + bg.g * (1 - alpha)),
    b: Math.round(fg.b * alpha + bg.b * (1 - alpha)),
  };
}

function relativeLuminance(rgb: Rgb): number {
  const toLinear = (v: number): number => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  };
  return 0.2126 * toLinear(rgb.r) + 0.7152 * toLinear(rgb.g) + 0.0722 * toLinear(rgb.b);
}

function contrastRatio(fg: Rgb, bg: Rgb): number {
  const l1 = relativeLuminance(fg);
  const l2 = relativeLuminance(bg);
  const lighter = Math.max(l1, l2);
  const darker = Math.min(l1, l2);
  return (lighter + 0.05) / (darker + 0.05);
}

interface PairCheck {
  name: string;
  fg: Rgb;
  bg: Rgb;
  minRatio: number;
}

const checks: PairCheck[] = [
  { name: 'Body ink on surface (#0F2237 on #FFFFFF)', fg: hexToRgb(TOKENS.ink), bg: hexToRgb(TOKENS.surface), minRatio: 4.5 },
  { name: 'Body ink on canvas (#0F2237 on #E9F1FA)', fg: hexToRgb(TOKENS.ink), bg: hexToRgb(TOKENS.canvas), minRatio: 4.5 },
  { name: 'Secondary ink on surface (#4A5D73 on #FFFFFF)', fg: hexToRgb(TOKENS.ink2), bg: hexToRgb(TOKENS.surface), minRatio: 4.5 },
  { name: 'Secondary ink on canvas (#4A5D73 on #E9F1FA)', fg: hexToRgb(TOKENS.ink2), bg: hexToRgb(TOKENS.canvas), minRatio: 4.5 },
  { name: 'Primary button ink on accent (#0F2237 on #00ABE4)', fg: hexToRgb(TOKENS.ink), bg: hexToRgb(TOKENS.accent), minRatio: 4.5 },
  { name: 'Accent ink link on surface (#00729A on #FFFFFF)', fg: hexToRgb(TOKENS.accentInk), bg: hexToRgb(TOKENS.surface), minRatio: 4.5 },
  { name: 'Accent ink on accent-soft/surface', fg: hexToRgb(TOKENS.accentInk), bg: blendRgbaOver(hexToRgb(TOKENS.accent), 0.12, hexToRgb(TOKENS.surface)), minRatio: 4.5 },
  { name: 'Ink on ok-soft/canvas', fg: hexToRgb(TOKENS.ink), bg: blendRgbaOver(hexToRgb(TOKENS.ok), 0.12, hexToRgb(TOKENS.canvas)), minRatio: 4.5 },
  { name: 'Ink on warn-soft/canvas', fg: hexToRgb(TOKENS.ink), bg: blendRgbaOver(hexToRgb(TOKENS.warn), 0.12, hexToRgb(TOKENS.canvas)), minRatio: 4.5 },
  { name: 'Ink on danger-soft/canvas', fg: hexToRgb(TOKENS.ink), bg: blendRgbaOver(hexToRgb(TOKENS.danger), 0.12, hexToRgb(TOKENS.canvas)), minRatio: 4.5 },
  { name: 'Non-essential ink-3 on surface (#7A8BA0 on #FFFFFF)', fg: hexToRgb(TOKENS.ink3), bg: hexToRgb(TOKENS.surface), minRatio: 3.0 },
];

let failed = false;
for (const c of checks) {
  const ratio = contrastRatio(c.fg, c.bg);
  const ok = ratio >= c.minRatio;
  console.log(`${ok ? 'PASS' : 'FAIL'} [${ratio.toFixed(2)}:1 >= ${c.minRatio}:1] ${c.name}`);
  if (!ok) {
    failed = true;
  }
}

if (failed) {
  process.exit(1);
}
