import { execSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const brandDir = path.resolve('assets', 'brand');
const markSvg = path.join(brandDir, 'vvc-emblem.svg');
const png512 = path.join(brandDir, 'mark-512.png');
const icoOut = path.join(brandDir, 'vvc-emblem.ico');
const icnsOut = path.join(brandDir, 'vvc-emblem.icns');
const pngOut = path.join(brandDir, 'vvc-emblem.png');

const svgContent = fs.readFileSync(markSvg, 'utf-8');

// Use Python + Pillow + macOS sips/iconutil or svglib/cairo if available; fallback to Electron offscreen or qlmanage
const tmpDir = path.join(brandDir, '.iconset-tmp');
fs.mkdirSync(tmpDir, { recursive: true });

try {
  execSync(`qlmanage -t -s 512 -o "${tmpDir}" "${markSvg}"`, { stdio: 'ignore' });
  const qlPng = path.join(tmpDir, 'mark.svg.png');
  if (fs.existsSync(qlPng)) {
    fs.copyFileSync(qlPng, png512);
    fs.copyFileSync(qlPng, pngOut);
  }
} catch {
  // Ignore if qlmanage is unavailable
}

if (!fs.existsSync(png512)) {
  console.error('Failed to rasterize mark.svg');
  process.exit(1);
}

// Generate .ico using Python Pillow
const py = path.resolve('..', '.venv', 'bin', 'python');
execSync(
  `"${py}" -c "from PIL import Image; img=Image.open('${png512}').convert('RGBA'); img.save('${icoOut}', format='ICO', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])"`,
  { stdio: 'inherit' },
);

// Generate .icns on macOS using iconutil
if (process.platform === 'darwin') {
  const iconset = path.join(tmpDir, 'vvc.iconset');
  fs.mkdirSync(iconset, { recursive: true });
  const sizes = [16, 32, 128, 256, 512];
  for (const s of sizes) {
    execSync(`sips -z ${s} ${s} "${png512}" --out "${path.join(iconset, `icon_${s}x${s}.png`)}"`, { stdio: 'ignore' });
    if (s <= 256) {
      execSync(`sips -z ${s * 2} ${s * 2} "${png512}" --out "${path.join(iconset, `icon_${s}x${s}@2x.png`)}"`, {
        stdio: 'ignore',
      });
    }
  }
  execSync(`iconutil -c icns "${iconset}" -o "${icnsOut}"`, { stdio: 'inherit' });
}

fs.rmSync(tmpDir, { recursive: true, force: true });
console.log(`Generated ${png512}, ${icoOut}, ${icnsOut} from mark.svg (${svgContent.length} bytes).`);
