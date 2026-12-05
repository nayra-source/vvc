/* global process */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import esbuild from '../../node_modules/esbuild/lib/main.js';

const require = createRequire(import.meta.url);

function loadErrorsModule() {
  const entry = path.resolve(process.cwd(), 'src/renderer/utils/errors.ts');
  const out = esbuild.buildSync({
    entryPoints: [entry],
    bundle: true,
    write: false,
    platform: 'node',
    format: 'cjs',
  });
  const mod = { exports: {} };
  const fn = new Function('exports', 'require', 'module', out.outputFiles[0].text);
  fn(mod.exports, require, mod);
  return mod.exports;
}

const { formatError, buildCopyDetailsText, copyForCode } = loadErrorsModule();

const ALL_CODES = [
  'NETWORK_OFFLINE',
  'DISK_FULL',
  'FILE_NOT_FOUND',
  'FILE_UNREADABLE',
  'UNSUPPORTED_FORMAT',
  'PERMISSION_DENIED',
  'DOWNLOAD_FAILED',
  'DOWNLOAD_UNAVAILABLE',
  'ASSET_DOWNLOAD_FAILED',
  'OUT_OF_MEMORY',
  'FFMPEG_FAILED',
  'EXPORT_FAILED',
  'OLLAMA_UNAVAILABLE',
  'TRANSLATION_FAILED',
  'CANCELLED',
  'BACKEND_UNAVAILABLE',
  'INVALID_INPUT',
  'UNKNOWN',
];

test('formatError covers all error codes and strips raw IPC/Python strings', () => {
  for (const code of ALL_CODES) {
    const res = formatError({ code, technical_detail: 'SomeClass: raw detail' });
    assert.equal(res.code, code);
    const c = copyForCode(code);
    assert.equal(res.userMessage, c.userMessage);
    assert.equal(res.userHint, c.userHint);
    assert.ok(!res.userMessage.includes('SomeClass'));
  }

  const ipcWrapped = formatError(
    new Error("Error invoking remote method 'vvc:bridge-call': Error: VVC_ERR:{\"code\":\"DISK_FULL\",\"technical_detail\":\"OSError: ENOSPC\"}"),
  );
  assert.equal(ipcWrapped.code, 'DISK_FULL');
  assert.ok(!ipcWrapped.userMessage.includes('invoking remote method'));
  assert.ok(!ipcWrapped.userMessage.includes('OSError'));

  const timeoutErr = formatError(new Error('RPC timeout calling analysis.start'));
  assert.equal(timeoutErr.code, 'BACKEND_UNAVAILABLE');
  assert.ok(!timeoutErr.userMessage.includes('RPC timeout'));

  const rawPython = formatError(new Error('TypeError: Emitter.item() takes 3 positional arguments but 4 were given'));
  assert.equal(rawPython.code, 'UNKNOWN');
  assert.ok(!rawPython.userMessage.includes('TypeError'));
  assert.ok(!rawPython.userMessage.includes('positional argument'));
  assert.ok(rawPython.technicalDetail.includes('Emitter.item'));
});

test('buildCopyDetailsText includes code, message, version, OS, and technical detail', () => {
  const formatted = formatError(new Error('RPC timeout calling video.probe'));
  const txt = buildCopyDetailsText(formatted, { version: '1.3.1', platform: 'darwin', arch: 'arm64' });
  assert.match(txt, /Code: BACKEND_UNAVAILABLE/);
  assert.match(txt, /App version: 1\.3\.1/);
  assert.match(txt, /OS: darwin \(arm64\)/);
  assert.match(txt, /Technical details: RPC timeout calling video\.probe/);
});

test('guard: renderer files do not format raw err.message / String(err) outside utils/errors.ts', () => {
  const rendererDir = path.resolve(process.cwd(), 'src/renderer');
  const violations = [];
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        walk(full);
      } else if (entry.name.endsWith('.ts')) {
        if (full.endsWith(path.join('utils', 'errors.ts'))) continue;
        const content = fs.readFileSync(full, 'utf-8');
        if (/err\s+instanceof\s+Error\s*\?\s*err\.message|String\(err\)/.test(content)) {
          violations.push(path.relative(rendererDir, full));
        }
      }
    }
  };
  walk(rendererDir);
  assert.deepEqual(violations, [], `Raw error formatting found in: ${violations.join(', ')}`);
});
