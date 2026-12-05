import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import process from 'node:process';
import test from 'node:test';
import esbuild from 'esbuild';

const require = createRequire(import.meta.url);
const Module = require('node:module');

function loadBridgeProcessWithMockElectron({ isPackaged, resourcesPath, logsDir, userDataDir }) {
  const tmpOut = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc-bp-test-'));
  const outfile = path.join(tmpOut, 'bridgeProcess.cjs');
  esbuild.buildSync({
    entryPoints: [path.resolve('src/main/bridgeProcess.ts')],
    outfile,
    bundle: true,
    platform: 'node',
    format: 'cjs',
    external: ['electron'],
  });

  const mockElectron = {
    app: {
      isPackaged,
      getVersion: () => '1.3.1',
      getPath: (name) => {
        if (name === 'logs') return logsDir;
        if (name === 'userData') return userDataDir;
        return tmpOut;
      },
    },
  };

  const origLoad = Module._load;
  const origResPath = process.resourcesPath;
  Object.defineProperty(process, 'resourcesPath', { value: resourcesPath, configurable: true });
  Module._load = function patchedLoad(request, parent, isMain) {
    if (request === 'electron') return mockElectron;
    return origLoad.call(this, request, parent, isMain);
  };

  try {
    delete require.cache[require.resolve(outfile)];
    const mod = require(outfile);
    return {
      BridgeProcess: mod.BridgeProcess,
      cleanup: () => {
        Module._load = origLoad;
        Object.defineProperty(process, 'resourcesPath', { value: origResPath, configurable: true });
        fs.rmSync(tmpOut, { recursive: true, force: true });
      },
    };
  } catch (err) {
    Module._load = origLoad;
    Object.defineProperty(process, 'resourcesPath', { value: origResPath, configurable: true });
    fs.rmSync(tmpOut, { recursive: true, force: true });
    throw err;
  }
}

test('packaged mode ignores VVC_BRIDGE_CMD and VVC_PYTHON unless E2E override is set', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc-pkg-'));
  const resourcesPath = path.join(root, 'resources');
  const logsDir = path.join(root, 'logs');
  const userDataDir = path.join(root, 'userData');
  fs.mkdirSync(resourcesPath, { recursive: true });
  fs.mkdirSync(logsDir, { recursive: true });
  fs.mkdirSync(userDataDir, { recursive: true });

  const prevBridgeCmd = process.env.VVC_BRIDGE_CMD;
  const prevVvcPy = process.env.VVC_PYTHON;
  const prevE2e = process.env.VVC_E2E_ALLOW_BRIDGE_OVERRIDE;
  process.env.VVC_BRIDGE_CMD = '/usr/bin/true';
  process.env.VVC_PYTHON = '/usr/bin/python3';
  delete process.env.VVC_E2E_ALLOW_BRIDGE_OVERRIDE;

  const { BridgeProcess, cleanup } = loadBridgeProcessWithMockElectron({
    isPackaged: true,
    resourcesPath,
    logsDir,
    userDataDir,
  });

  try {
    const statuses = [];
    const bp = new BridgeProcess({
      onStatus: (s) => statuses.push(s),
      onNotification: () => {},
      onReady: () => {},
    });
    bp.start();
    const last = statuses.at(-1);
    assert.equal(last?.state, 'failed');
    assert.match(last?.error ?? '', /Bundled backend executable not found/);
    assert.match(last?.hint ?? '', /Reinstall Viral Video Clipper/);
    assert.match(last?.hint ?? '', /bridge-sidecar\.log/);

    const pyTest = bp.testPython('/usr/bin/python3');
    assert.equal(pyTest.ok, false);
    assert.match(pyTest.pythonPath, /vvc-bridge/);
    assert.match(pyTest.hint ?? '', /Reinstall Viral Video Clipper/);
    await bp.shutdown();
  } finally {
    cleanup();
    if (prevBridgeCmd === undefined) delete process.env.VVC_BRIDGE_CMD;
    else process.env.VVC_BRIDGE_CMD = prevBridgeCmd;
    if (prevVvcPy === undefined) delete process.env.VVC_PYTHON;
    else process.env.VVC_PYTHON = prevVvcPy;
    if (prevE2e === undefined) delete process.env.VVC_E2E_ALLOW_BRIDGE_OVERRIDE;
    else process.env.VVC_E2E_ALLOW_BRIDGE_OVERRIDE = prevE2e;
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('packaged mode testPython runs bundled vvc-bridge --self-test', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc-pkg-ok-'));
  const resourcesPath = path.join(root, 'resources');
  const bridgeDir = path.join(resourcesPath, 'vvc-bridge');
  const logsDir = path.join(root, 'logs');
  const userDataDir = path.join(root, 'userData');
  fs.mkdirSync(bridgeDir, { recursive: true });
  fs.mkdirSync(logsDir, { recursive: true });
  fs.mkdirSync(userDataDir, { recursive: true });

  const exeName = process.platform === 'win32' ? 'vvc-bridge.exe' : 'vvc-bridge';
  const exePath = path.join(bridgeDir, exeName);
  if (process.platform !== 'win32') {
    fs.writeFileSync(exePath, '#!/bin/sh\necho "Python >= 3.10 : 3.12.16"\nexit 0\n', { mode: 0o755 });
  }

  const { BridgeProcess, cleanup } = loadBridgeProcessWithMockElectron({
    isPackaged: true,
    resourcesPath,
    logsDir,
    userDataDir,
  });

  try {
    if (process.platform !== 'win32') {
      const bp = new BridgeProcess({
        onStatus: () => {},
        onNotification: () => {},
        onReady: () => {},
      });
      const res = bp.testPython('/nonexistent/python3');
      assert.equal(res.ok, true);
      assert.equal(res.pythonPath, exePath);
      assert.equal(res.pythonVersion, '3.12.16');
      assert.equal(res.vvcVersion, '1.3.1');
    }
  } finally {
    cleanup();
    fs.rmSync(root, { recursive: true, force: true });
  }
});

function withFakePackagedBridge(scriptBody, fn) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'vvc-cold-'));
  const resourcesPath = path.join(root, 'resources');
  const bridgeDir = path.join(resourcesPath, 'vvc-bridge');
  const logsDir = path.join(root, 'logs');
  const userDataDir = path.join(root, 'userData');
  fs.mkdirSync(bridgeDir, { recursive: true });
  fs.mkdirSync(logsDir, { recursive: true });
  fs.mkdirSync(userDataDir, { recursive: true });

  const exePath = path.join(bridgeDir, 'vvc-bridge');
  fs.writeFileSync(exePath, `#!${process.execPath}\n${scriptBody}\n`, { mode: 0o755 });

  const { BridgeProcess, cleanup } = loadBridgeProcessWithMockElectron({
    isPackaged: true,
    resourcesPath,
    logsDir,
    userDataDir,
  });

  return Promise.resolve()
    .then(() => fn(BridgeProcess))
    .finally(() => {
      cleanup();
      fs.rmSync(root, { recursive: true, force: true });
    });
}

test('packaged cold start: slow bridge shows verification notice and succeeds without respawn', async () => {
  if (process.platform === 'win32') return;
  const prevInit = process.env.VVC_BRIDGE_INIT_TIMEOUT_MS;
  const prevNotice = process.env.VVC_BRIDGE_COLD_START_NOTICE_MS;
  process.env.VVC_BRIDGE_INIT_TIMEOUT_MS = '2000';
  process.env.VVC_BRIDGE_COLD_START_NOTICE_MS = '50';

  const script = `
    process.stdin.setEncoding('utf8');
    let buf = '';
    process.stdin.on('data', (chunk) => {
      buf += chunk;
      const idx = buf.indexOf('\\n');
      if (idx !== -1) {
        const req = JSON.parse(buf.slice(0, idx));
        setTimeout(() => {
          process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id: req.id, result: { vvc_version: '1.3.1' } }) + '\\n');
        }, 250);
      }
    });
  `;

  try {
    await withFakePackagedBridge(script, async (BridgeProcess) => {
      const statuses = [];
      let readyGen = 0;
      const bp = new BridgeProcess({
        onStatus: (s) => statuses.push(s),
        onNotification: () => {},
        onReady: (g) => { readyGen = g; },
      });
      bp.start();
      assert.equal(readyGen, 1);
      const res = await bp.callInit(1, '1.3.1');
      bp.markReady(1);
      assert.equal(res.vvc_version, '1.3.1');
      assert.equal(bp.getGeneration(), 1);
      assert.equal(bp.getStatus().state, 'running');
      assert.ok(
        statuses.some((s) => s.state === 'handshaking' && (s.hint ?? '').includes('First launch: your system is verifying the app')),
        'Expected cold-start verification notice',
      );
      await bp.shutdown();
    });
  } finally {
    if (prevInit === undefined) delete process.env.VVC_BRIDGE_INIT_TIMEOUT_MS;
    else process.env.VVC_BRIDGE_INIT_TIMEOUT_MS = prevInit;
    if (prevNotice === undefined) delete process.env.VVC_BRIDGE_COLD_START_NOTICE_MS;
    else process.env.VVC_BRIDGE_COLD_START_NOTICE_MS = prevNotice;
  }
});

test('packaged cold start: early exit fails fast instead of waiting for long timeout', async () => {
  if (process.platform === 'win32') return;
  const prevInit = process.env.VVC_BRIDGE_INIT_TIMEOUT_MS;
  process.env.VVC_BRIDGE_INIT_TIMEOUT_MS = '10000';

  const script = `
    process.stderr.write('ImportError: simulated crash\\n');
    process.exit(1);
  `;

  try {
    await withFakePackagedBridge(script, async (BridgeProcess) => {
      const bp = new BridgeProcess({
        onStatus: () => {},
        onNotification: () => {},
        onReady: () => {},
      });
      const t0 = Date.now();
      bp.start();
      await assert.rejects(() => bp.callInit(1, '1.3.1'));
      assert.ok(Date.now() - t0 < 2000, 'Early exit should fail fast (< 2s)');
      await bp.shutdown();
    });
  } finally {
    if (prevInit === undefined) delete process.env.VVC_BRIDGE_INIT_TIMEOUT_MS;
    else process.env.VVC_BRIDGE_INIT_TIMEOUT_MS = prevInit;
  }
});

test('packaged cold start: hung bridge fails after timeout with reinstall + log path hint', async () => {
  if (process.platform === 'win32') return;
  const prevInit = process.env.VVC_BRIDGE_INIT_TIMEOUT_MS;
  const prevNotice = process.env.VVC_BRIDGE_COLD_START_NOTICE_MS;
  process.env.VVC_BRIDGE_INIT_TIMEOUT_MS = '250';
  process.env.VVC_BRIDGE_COLD_START_NOTICE_MS = '50';

  const script = `
    setInterval(() => {}, 1000);
  `;

  try {
    await withFakePackagedBridge(script, async (BridgeProcess) => {
      const bp = new BridgeProcess({
        onStatus: () => {},
        onNotification: () => {},
        onReady: () => {},
      });
      bp.start();
      await assert.rejects(() => bp.callInit(1, '1.3.1'), /RPC timeout calling app\.init/);
      const st = bp.getStatus();
      assert.equal(st.state, 'failed');
      assert.match(st.hint ?? '', /Reinstall Viral Video Clipper/);
      assert.match(st.hint ?? '', /bridge-sidecar\.log/);
      await bp.shutdown();
    });
  } finally {
    if (prevInit === undefined) delete process.env.VVC_BRIDGE_INIT_TIMEOUT_MS;
    else process.env.VVC_BRIDGE_INIT_TIMEOUT_MS = prevInit;
    if (prevNotice === undefined) delete process.env.VVC_BRIDGE_COLD_START_NOTICE_MS;
    else process.env.VVC_BRIDGE_COLD_START_NOTICE_MS = prevNotice;
  }
});
