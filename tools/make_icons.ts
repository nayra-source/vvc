import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '..');

// Resolve devDependencies from app/node_modules so tools/ stays clean
const appRequire = createRequire(path.join(ROOT, 'app', 'package.json'));
const { Resvg } = appRequire('@resvg/resvg-js') as {
  Resvg: new (svg: string | Buffer, opts?: Record<string, unknown>) => {
    render(): { asPng(): Buffer; width: number; height: number };
  };
};
interface SharpInstance {
  metadata(): Promise<{ width?: number; height?: number }>;
  resize(w: number, h: number, opts?: Record<string, unknown>): SharpInstance;
  composite(overlays: Array<{ input: Buffer; left: number; top: number }>): SharpInstance;
  ensureAlpha(alpha?: number): SharpInstance;
  png(): SharpInstance;
  toBuffer(): Promise<Buffer>;
  toFile(fileOut: string): Promise<unknown>;
}

type SharpFn = ((input: Buffer) => SharpInstance) & {
  kernel: { lanczos3: unknown };
};

const sharp = appRequire('sharp') as SharpFn;
const png2icons = appRequire('png2icons') as {
  createICNS(input: Buffer, scalingAlgorithm: number, compression: number): Buffer | null;
  BICUBIC2: number;
};

const LOGO_SVG = path.join(ROOT, 'packaging', 'brand', 'logo.svg');
const ICONS_DIR = path.join(ROOT, 'packaging', 'icons');

function makeTileSvg(size: number): string {
  // Apple macOS icon grid: 824/1024 rounded tile (~100px margin on 1024 canvas)
  const pad = Math.round(size * (100 / 1024));
  const tile = size - 2 * pad;
  const rx = Math.round(tile * (185 / 824));
  const strokeW = Math.max(1, Math.round(size * (3 / 1024)));
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">
  <defs>
    <linearGradient id="tileGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#1A1533"/>
      <stop offset="55%" stop-color="#11182C"/>
      <stop offset="100%" stop-color="#090D1A"/>
    </linearGradient>
    <linearGradient id="rimGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#F39074" stop-opacity="0.38"/>
      <stop offset="100%" stop-color="#E5614A" stop-opacity="0.18"/>
    </linearGradient>
  </defs>
  <rect x="${pad}" y="${pad}" width="${tile}" height="${tile}" rx="${rx}" ry="${rx}" fill="url(#tileGrad)"/>
  <rect x="${pad + strokeW / 2}" y="${pad + strokeW / 2}" width="${tile - strokeW}" height="${tile - strokeW}" rx="${rx}" ry="${rx}" fill="none" stroke="url(#rimGrad)" stroke-width="${strokeW}"/>
</svg>`;
}

async function generateMasterIcon(): Promise<Buffer> {
  const svgText = fs.readFileSync(LOGO_SVG, 'utf-8');
  const size = 1024;
  // Render mark at 620px so it sits comfortably inside the 824px squircle tile
  const markRender = new Resvg(svgText, {
    fitTo: { mode: 'width', value: 620 },
  }).render();
  const markPng = markRender.asPng();

  const tilePng = new Resvg(makeTileSvg(size), {
    fitTo: { mode: 'width', value: size },
  })
    .render()
    .asPng();

  const markMeta = await sharp(markPng).metadata();
  const mw = markMeta.width ?? 620;
  const mh = markMeta.height ?? 620;
  const left = Math.round((size - mw) / 2);
  const top = Math.round((size - mh) / 2) + 12;

  return sharp(tilePng)
    .composite([{ input: markPng, left, top }])
    .png()
    .toBuffer();
}

async function generateDmgBackground(svgText: string): Promise<void> {
  const w = 660;
  const h = 420;
  const bgSvg = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">
  <defs>
    <linearGradient id="dmgBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0F172A"/>
      <stop offset="55%" stop-color="#131B33"/>
      <stop offset="100%" stop-color="#1A1330"/>
    </linearGradient>
  </defs>
  <rect width="${w}" height="${h}" fill="url(#dmgBg)"/>
  <!-- Subtle arrow from app (185, 195) to Applications (475, 195) -->
  <line x1="265" y1="195" x2="388" y2="195" stroke="#EC6F4D" stroke-opacity="0.55" stroke-width="3" stroke-linecap="round" stroke-dasharray="6 6"/>
  <polyline points="376,184 391,195 376,206" fill="none" stroke="#F39074" stroke-opacity="0.85" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
  <text x="${w / 2}" y="355" text-anchor="middle" font-family="-apple-system, BlinkMacSystemFont, Helvetica Neue, sans-serif" font-size="14" font-weight="500" fill="#CBD5E1">Drag Viral Video Clipper to Applications</text>
</svg>`;

  const bgPng = new Resvg(bgSvg, { fitTo: { mode: 'width', value: w } }).render().asPng();
  const watermarkPng = await sharp(
    new Resvg(svgText, { fitTo: { mode: 'width', value: 180 } }).render().asPng(),
  )
    .ensureAlpha(0.12)
    .png()
    .toBuffer();

  const wmMeta = await sharp(watermarkPng).metadata();
  const wmLeft = Math.round((w - (wmMeta.width ?? 180)) / 2);
  const wmTop = Math.round((h - (wmMeta.height ?? 180)) / 2) - 25;

  const out1x = path.join(ICONS_DIR, 'dmg-background.png');
  await sharp(bgPng)
    .composite([{ input: watermarkPng, left: wmLeft, top: wmTop }])
    .png()
    .toFile(out1x);

  // @2x retina variant
  const bgPng2x = new Resvg(bgSvg, { fitTo: { mode: 'width', value: w * 2 } }).render().asPng();
  const watermarkPng2x = await sharp(
    new Resvg(svgText, { fitTo: { mode: 'width', value: 360 } }).render().asPng(),
  )
    .ensureAlpha(0.12)
    .png()
    .toBuffer();
  const wm2Meta = await sharp(watermarkPng2x).metadata();
  const out2x = path.join(ICONS_DIR, 'dmg-background@2x.png');
  await sharp(bgPng2x)
    .composite([
      {
        input: watermarkPng2x,
        left: Math.round((w * 2 - (wm2Meta.width ?? 360)) / 2),
        top: Math.round((h * 2 - (wm2Meta.height ?? 360)) / 2) - 50,
      },
    ])
    .png()
    .toFile(out2x);
}

async function generateContactSheet(sizedBuffers: Map<number, Buffer>): Promise<void> {
  const sizes = [16, 32, 64, 128, 512];
  const pad = 24;
  const width = sizes.reduce((acc, s) => acc + s + pad, pad);
  const rowH = 512 + pad * 2;
  const height = rowH * 2;

  const bgSvg = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">
  <rect x="0" y="0" width="${width}" height="${rowH}" fill="#F5F7FA"/>
  <rect x="0" y="${rowH}" width="${width}" height="${rowH}" fill="#0F172A"/>
</svg>`;
  const basePng = new Resvg(bgSvg).render().asPng();

  const composites: Array<{ input: Buffer; left: number; top: number }> = [];
  for (const [rowIdx] of [0, 1].entries()) {
    let x = pad;
    const rowTop = rowIdx * rowH;
    for (const s of sizes) {
      const buf = sizedBuffers.get(s)!;
      const y = rowTop + Math.round((rowH - s) / 2);
      composites.push({ input: buf, left: x, top: y });
      x += s + pad;
    }
  }

  await sharp(basePng)
    .composite(composites)
    .png()
    .toFile(path.join(ICONS_DIR, 'contact-sheet.png'));
}

async function main(): Promise<void> {
  if (!fs.existsSync(LOGO_SVG)) {
    throw new Error(`Missing logo SVG at ${LOGO_SVG}`);
  }
  fs.mkdirSync(ICONS_DIR, { recursive: true });

  const master1024 = await generateMasterIcon();
  const sizes = [16, 32, 64, 128, 256, 512, 1024];
  const sizedBuffers = new Map<number, Buffer>();

  for (const s of sizes) {
    const buf =
      s === 1024
        ? master1024
        : await sharp(master1024).resize(s, s, { kernel: sharp.kernel.lanczos3 }).png().toBuffer();
    sizedBuffers.set(s, buf);
    fs.writeFileSync(path.join(ICONS_DIR, `icon-${s}.png`), buf);
  }

  // Build Apple .icns via png2icons (all 16..1024 @1x/@2x slots)
  const icnsBuf = png2icons.createICNS(master1024, png2icons.BICUBIC2, 0);
  if (!icnsBuf) {
    throw new Error('png2icons.createICNS failed to produce icon.icns');
  }
  const icnsPath = path.join(ICONS_DIR, 'icon.icns');
  fs.writeFileSync(icnsPath, icnsBuf);

  const svgText = fs.readFileSync(LOGO_SVG, 'utf-8');
  await generateDmgBackground(svgText);
  await generateContactSheet(sizedBuffers);

  console.log(`[make_icons] Generated icons + icns + DMG background + contact-sheet in ${ICONS_DIR}`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
