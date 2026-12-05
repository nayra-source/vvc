import esbuild from 'esbuild';
import fs from 'node:fs';
import path from 'node:path';

const isWatch = process.argv.includes('--watch');
const isDev = isWatch || process.env.NODE_ENV === 'development';

const distDir = path.resolve('dist');
if (!isWatch) {
  fs.rmSync(distDir, { recursive: true, force: true });
}
fs.mkdirSync(path.join(distDir, 'main'), { recursive: true });
fs.mkdirSync(path.join(distDir, 'preload'), { recursive: true });
fs.mkdirSync(path.join(distDir, 'renderer'), { recursive: true });
fs.mkdirSync(path.join(distDir, 'tools'), { recursive: true });

function copyStatic() {
  fs.cpSync('src/renderer/index.html', 'dist/renderer/index.html');
  fs.cpSync('src/renderer/styles', 'dist/renderer/styles', { recursive: true });
  fs.cpSync('assets', 'dist/renderer/assets', { recursive: true });
  const rootFontsDir = path.resolve('..', 'assets', 'fonts');
  const distFontsDir = path.join('dist', 'renderer', 'assets', 'fonts');
  if (fs.existsSync(rootFontsDir)) {
    fs.mkdirSync(distFontsDir, { recursive: true });
    for (const entry of fs.readdirSync(rootFontsDir)) {
      if (entry.endsWith('.ttf') || entry.endsWith('.otf')) {
        fs.copyFileSync(path.join(rootFontsDir, entry), path.join(distFontsDir, entry));
      }
    }
  }
  const generatedIcon = path.resolve('..', 'packaging', 'icons', 'icon-512.png');
  const destIcon = path.join('dist', 'renderer', 'assets', 'brand', 'app-icon.png');
  if (fs.existsSync(generatedIcon)) {
    fs.copyFileSync(generatedIcon, destIcon);
  } else {
    fs.copyFileSync(path.join('assets', 'brand', 'vvc-emblem.png'), destIcon);
  }
}

copyStatic();

const sharedOpts = {
  bundle: true,
  minify: !isDev,
  sourcemap: isDev,
  logLevel: 'info',
};

const configs = [
  {
    ...sharedOpts,
    entryPoints: ['src/main/main.ts'],
    outfile: 'dist/main/main.js',
    platform: 'node',
    format: 'cjs',
    external: ['electron'],
  },
  {
    ...sharedOpts,
    entryPoints: ['src/preload/preload.ts'],
    outfile: 'dist/preload/preload.js',
    platform: 'node',
    format: 'cjs',
    external: ['electron'],
  },
  {
    ...sharedOpts,
    entryPoints: ['src/renderer/main.ts'],
    outfile: 'dist/renderer/main.js',
    platform: 'browser',
    format: 'esm',
  },
  {
    ...sharedOpts,
    entryPoints: ['tools/contrast.ts', 'tools/palette-audit.ts'],
    outdir: 'dist/tools',
    platform: 'node',
    format: 'cjs',
  },
];

if (isWatch) {
  const contexts = await Promise.all(configs.map((cfg) => esbuild.context(cfg)));
  await Promise.all(contexts.map((ctx) => ctx.watch()));
  console.log('Watching for changes...');
} else {
  await Promise.all(configs.map((cfg) => esbuild.build(cfg)));
}
