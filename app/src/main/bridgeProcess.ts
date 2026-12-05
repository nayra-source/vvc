import { app } from 'electron';
import { ChildProcessWithoutNullStreams, spawn, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

export type BridgeConnectionState =
  | 'starting'
  | 'handshaking'
  | 'running'
  | 'reconnecting'
  | 'stopped'
  | 'failed';

export interface BridgeStatus {
  state: BridgeConnectionState;
  pid: number | null;
  error: string | null;
  hint: string | null;
  reconnectAttempt: number;
}

export class BridgeUnavailableError extends Error {
  constructor(message = 'Python backend is unavailable.') {
    super(message);
    this.name = 'BridgeUnavailableError';
  }
}

interface PendingRequest {
  resolve: (value: unknown) => void;
  reject: (reason: Error) => void;
  timer: ReturnType<typeof setTimeout>;
}

interface JsonRpcResponse {
  jsonrpc?: string;
  id?: number | string | null;
  result?: unknown;
  error?: { code: number; message: string; data?: unknown };
  method?: string;
  params?: unknown;
}

const GONE_CODES = new Set(['EPIPE', 'ECONNRESET', 'ERR_STREAM_DESTROYED', 'ERR_STREAM_WRITE_AFTER_END']);

function isStreamGoneError(err: unknown): boolean {
  if (!err || typeof err !== 'object') return false;
  const code = (err as { code?: unknown }).code;
  return typeof code === 'string' && GONE_CODES.has(code);
}

function augmentedPath(basePath: string | undefined): string {
  const sep = path.delimiter;
  const parts = (basePath ?? '').split(sep).filter(Boolean);
  const extra: string[] = [];
  if (process.platform === 'darwin') {
    extra.push('/opt/homebrew/bin', '/usr/local/bin', '/opt/local/bin');
    extra.push(path.join(app.getPath('appData'), 'ViralVideoClipper', 'bin'));
  } else if (process.platform === 'linux') {
    const xdgData = process.env.XDG_DATA_HOME || path.join(app.getPath('home'), '.local', 'share');
    extra.push(path.join(xdgData, 'ViralVideoClipper', 'bin'));
    extra.push(path.join(app.getPath('home'), '.local', 'bin'), '/usr/local/bin', '/usr/bin');
  } else if (process.platform === 'win32') {
    extra.push(path.join(app.getPath('appData'), 'ViralVideoClipper', 'bin'));
  }
  for (const dir of extra) {
    if (dir && !parts.includes(dir)) parts.unshift(dir);
  }
  return parts.join(sep);
}

export class BridgeProcess {
  private proc: ChildProcessWithoutNullStreams | null = null;
  private generation = 0;
  private buffer = '';
  private nextId = 1;
  private pending = new Map<number, PendingRequest>();
  private writeQueue: Promise<void> = Promise.resolve();
  private shuttingDown = false;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private reconnectAttempt = 0;
  private failureTimestamps: number[] = [];
  private hasCompletedInit = false;
  private coldStartNoticeTimer: ReturnType<typeof setTimeout> | null = null;
  private status: BridgeStatus = { state: 'starting', pid: null, error: null, hint: null, reconnectAttempt: 0 };
  private stderrTail: string[] = [];

  private readonly onStatus: (status: BridgeStatus) => void;
  private readonly onNotification: (method: string, params: unknown) => void;
  private readonly onReady: (gen: number) => void;

  constructor(opts: {
    onStatus: (status: BridgeStatus) => void;
    onNotification: (method: string, params: unknown) => void;
    onReady: (gen: number) => void;
  }) {
    this.onStatus = opts.onStatus;
    this.onNotification = opts.onNotification;
    this.onReady = opts.onReady;
  }

  public getStatus(): BridgeStatus {
    return { ...this.status };
  }

  public getGeneration(): number {
    return this.generation;
  }

  private setStatus(partial: Partial<BridgeStatus>): void {
    this.status = { ...this.status, ...partial };
    this.onStatus(this.getStatus());
  }

  private logBridgeEvent(text: string): void {
    try {
      const logFile = path.join(app.getPath('logs'), 'bridge-sidecar.log');
      fs.mkdirSync(path.dirname(logFile), { recursive: true });
      fs.appendFileSync(logFile, `[${new Date().toISOString()}] ${text}\n`, 'utf-8');
    } catch {
      // Ignore logging errors
    }
  }

  private configPath(): string {
    return path.join(app.getPath('userData'), 'app-config.json');
  }

  private readRawConfig(): Record<string, unknown> {
    try {
      const parsed = JSON.parse(fs.readFileSync(this.configPath(), 'utf-8')) as Record<string, unknown>;
      if (parsed && typeof parsed === 'object') {
        if ('output_dir' in parsed) {
          delete parsed.output_dir;
          fs.writeFileSync(this.configPath(), JSON.stringify(parsed, null, 2), 'utf-8');
        }
        return parsed;
      }
      return {};
    } catch {
      return {};
    }
  }

  private readConfig(): { pythonPath: string; projectRoot: string } {
    const parsed = this.readRawConfig();
    return {
      pythonPath: typeof parsed.pythonPath === 'string' ? parsed.pythonPath : '',
      projectRoot: typeof parsed.projectRoot === 'string' ? parsed.projectRoot : '',
    };
  }

  public getUiPrefs(): Record<string, unknown> {
    const parsed = this.readRawConfig();
    return typeof parsed.uiPrefs === 'object' && parsed.uiPrefs !== null
      ? (parsed.uiPrefs as Record<string, unknown>)
      : {};
  }

  public setUiPrefs(prefs: Record<string, unknown>): Record<string, unknown> {
    const raw = this.readRawConfig();
    const cur = this.getUiPrefs();
    const nextPrefs = { ...cur, ...prefs };
    const next = { ...raw, uiPrefs: nextPrefs };
    fs.mkdirSync(path.dirname(this.configPath()), { recursive: true });
    fs.writeFileSync(this.configPath(), JSON.stringify(next, null, 2), 'utf-8');
    return nextPrefs;
  }

  public getUserPythonPath(): string {
    return this.readConfig().pythonPath;
  }

  public getProjectRootConfig(): string {
    return this.readConfig().projectRoot;
  }

  public setUserConfig(opts: { pythonPath?: string; projectRoot?: string }): void {
    const raw = this.readRawConfig();
    const cur = this.readConfig();
    const next = {
      ...raw,
      pythonPath: opts.pythonPath !== undefined ? opts.pythonPath.trim() : cur.pythonPath,
      projectRoot: opts.projectRoot !== undefined ? opts.projectRoot.trim() : cur.projectRoot,
    };
    fs.mkdirSync(path.dirname(this.configPath()), { recursive: true });
    fs.writeFileSync(this.configPath(), JSON.stringify(next, null, 2), 'utf-8');
  }

  private resourceRoot(): string {
    return app.isPackaged ? process.resourcesPath : path.resolve(__dirname, '..', '..', '..');
  }

  private allowE2eBridgeOverride(): boolean {
    return !app.isPackaged || process.env.VVC_E2E_ALLOW_BRIDGE_OVERRIDE === '1';
  }

  private packagedBridgePath(): string {
    return path.join(
      this.resourceRoot(),
      'vvc-bridge',
      process.platform === 'win32' ? 'vvc-bridge.exe' : 'vvc-bridge',
    );
  }

  private logFilePath(): string {
    return path.join(app.getPath('logs'), 'bridge-sidecar.log');
  }

  private packagedReinstallHint(): string {
    const logPath = this.logFilePath();
    if (process.platform === 'darwin') {
      return `Reinstall Viral Video Clipper from the DMG. Check logs at ${logPath}.`;
    }
    if (process.platform === 'win32') {
      return `Reinstall Viral Video Clipper using the Windows installer. Check logs at ${logPath}.`;
    }
    return `Reinstall Viral Video Clipper from the AppImage or your package manager. Check logs at ${logPath}.`;
  }

  private isExecutableFile(filePath: string): boolean {
    if (!fs.existsSync(filePath)) return false;
    try {
      fs.accessSync(
        filePath,
        process.platform === 'win32' ? fs.constants.R_OK : fs.constants.X_OK,
      );
      return true;
    } catch {
      return false;
    }
  }

  private resolvePython(): { cmd: string; prefixArgs: string[] } {
    if (app.isPackaged && !this.allowE2eBridgeOverride()) {
      throw new Error('resolvePython() must not be called in packaged mode.');
    }
    const envPython = process.env.VVC_PYTHON?.trim();
    if (envPython) {
      if (fs.existsSync(envPython)) {
        return { cmd: envPython, prefixArgs: [] };
      }
      console.error(`[vvc-bridge] VVC_PYTHON is set to "${envPython}" but does not exist; falling back.`);
    }

    const cfg = this.readConfig();
    if (cfg.pythonPath && fs.existsSync(cfg.pythonPath)) {
      return { cmd: cfg.pythonPath, prefixArgs: [] };
    }

    const candidateRoots = [cfg.projectRoot, this.resourceRoot()].filter(Boolean);
    for (const r of candidateRoots) {
      const venv = process.platform === 'win32'
        ? path.join(r, '.venv', 'Scripts', 'python.exe')
        : path.join(r, '.venv', 'bin', 'python');
      if (fs.existsSync(venv)) return { cmd: venv, prefixArgs: [] };
    }

    if (process.platform === 'win32') {
      const pyCheck = spawnSync('py', ['-3', '--version'], { encoding: 'utf-8' });
      if (pyCheck.status === 0) return { cmd: 'py', prefixArgs: ['-3'] };
      return { cmd: 'python', prefixArgs: [] };
    }
    return { cmd: 'python3', prefixArgs: [] };
  }

  public testPython(candidatePath?: string): {
    ok: boolean;
    pythonPath: string;
    pythonVersion: string;
    vvcVersion: string;
    error: string | null;
    hint: string | null;
  } {
    const resRoot = this.resourceRoot();
    if (app.isPackaged && !this.allowE2eBridgeOverride()) {
      const packagedExe = this.packagedBridgePath();
      const exists = fs.existsSync(packagedExe);
      const executable = this.isExecutableFile(packagedExe);
      if (!exists || !executable) {
        return {
          ok: false,
          pythonPath: packagedExe,
          pythonVersion: '',
          vvcVersion: '',
          error: !exists
            ? `Bundled backend executable not found at ${packagedExe}.`
            : `Bundled backend executable is not executable: ${packagedExe}.`,
          hint: this.packagedReinstallHint(),
        };
      }
      const res = spawnSync(packagedExe, ['--self-test'], {
        cwd: resRoot,
        env: {
          ...process.env,
          PYTHONUNBUFFERED: '1',
          PYTHONIOENCODING: 'utf-8',
          PYTHONUTF8: '1',
          VVC_RESOURCES: resRoot,
          PATH: process.env.PATH ?? '/usr/bin:/bin',
        },
        encoding: 'utf-8',
        timeout: 15_000,
      });
      const combined = `${res.stdout || ''}\n${res.stderr || ''}`.trim();
      const pyMatch = /Python(?:\s*>=?\s*3\.10\s*:\s*|\s*:\s*)(\d+\.\d+\.\d+)/.exec(combined);
      const pyVer = pyMatch?.[1] ?? '';
      if (res.error) {
        return {
          ok: false,
          pythonPath: packagedExe,
          pythonVersion: pyVer,
          vvcVersion: '',
          error: `Could not run bundled backend (${packagedExe}): ${res.error.message}`,
          hint: this.packagedReinstallHint(),
        };
      }
      if (res.status === 0) {
        return {
          ok: true,
          pythonPath: packagedExe,
          pythonVersion: pyVer,
          vvcVersion: app.getVersion(),
          error: null,
          hint: null,
        };
      }
      const errTail = combined.split(/\r?\n/).slice(-5).join(' | ');
      return {
        ok: false,
        pythonPath: packagedExe,
        pythonVersion: pyVer,
        vvcVersion: '',
        error: errTail || `Bundled backend self-test failed (exit code ${res.status ?? 'unknown'}).`,
        hint: this.packagedReinstallHint(),
      };
    }

    const chosen = candidatePath?.trim()
      ? { cmd: candidatePath.trim(), prefixArgs: [] as string[] }
      : this.resolvePython();
    const res = spawnSync(
      chosen.cmd,
      [
        ...chosen.prefixArgs,
        '-c',
        'import sys; print(f"PY:{sys.version_info[0]}.{sys.version_info[1]}.{sys.version_info[2]}"); import vvc; print(f"VVC:{vvc.__version__}")',
      ],
      {
        cwd: resRoot,
        env: { ...process.env, PYTHONPATH: resRoot, PATH: augmentedPath(process.env.PATH) },
        encoding: 'utf-8',
        timeout: 8000,
      },
    );

    const out = (res.stdout || '').trim();
    const pyMatch = /PY:(\d+\.\d+\.\d+)/.exec(out);
    const vvcMatch = /VVC:([^\s]+)/.exec(out);
    const pyVer = pyMatch?.[1] ?? '';
    const vvcVer = vvcMatch?.[1] ?? '';

    if (res.error) {
      return {
        ok: false,
        pythonPath: chosen.cmd,
        pythonVersion: pyVer,
        vvcVersion: vvcVer,
        error: `Could not run Python (${chosen.cmd}): ${res.error.message}`,
        hint: 'Set a valid Python 3.10+ path (for example your project .venv) in Settings & System Setup.',
      };
    }

    if (pyVer) {
      const [maj = 0, min = 0] = pyVer.split('.').map(Number);
      if (maj < 3 || (maj === 3 && min < 10)) {
        return {
          ok: false,
          pythonPath: chosen.cmd,
          pythonVersion: pyVer,
          vvcVersion: '',
          error: `Python ${pyVer} found; Python 3.10+ is required.`,
          hint: 'Select your project .venv Python 3.10–3.12 executable in Settings & System Setup.',
        };
      }
    }

    if (res.status === 0 && vvcVer) {
      return { ok: true, pythonPath: chosen.cmd, pythonVersion: pyVer, vvcVersion: vvcVer, error: null, hint: null };
    }

    const errText = (res.stderr || `Exit code ${res.status ?? 'unknown'}`).trim();
    const isMissingMod = errText.includes('No module named');
    return {
      ok: false,
      pythonPath: chosen.cmd,
      pythonVersion: pyVer,
      vvcVersion: vvcVer,
      error: isMissingMod ? `Backend dependency missing (${errText.split('\n').pop() ?? errText})` : errText,
      hint: isMissingMod
        ? 'Select the Python executable inside your .venv where requirements.txt was installed.'
        : 'Check Python installation in Settings & System Setup.',
    };
  }

  private forwardedCliFlags(): string[] {
    const flagsOnly = new Set(['--self-test', '--reset-settings', '--version', '--cpu']);
    const withValue = new Set(['--log-level', '--ffmpeg', '--ffprobe', '--config-dir']);
    const out: string[] = [];
    const argv = process.argv.slice(1);
    for (let i = 0; i < argv.length; i += 1) {
      const arg = argv[i];
      if (!arg) continue;
      if (flagsOnly.has(arg)) {
        out.push(arg);
      } else if (withValue.has(arg) && i + 1 < argv.length && argv[i + 1]) {
        out.push(arg, argv[i + 1]!);
        i += 1;
      }
    }
    return out;
  }

  private resolveBundledTool(name: string): string | null {
    const target = `${process.platform}-${process.arch}`;
    const binName = process.platform === 'win32' ? `${name}.exe` : name;
    const candidates = [
      path.join(this.resourceRoot(), 'bin', target, binName),
      path.join(this.resourceRoot(), 'packaging', 'bin', target, binName),
      path.join(this.resourceRoot(), 'build', name, 'macos-arm64', binName),
    ];
    for (const c of candidates) {
      if (fs.existsSync(c)) return c;
    }
    return null;
  }

  private resolveBundledDeno(): string | null {
    return this.resolveBundledTool('deno');
  }

  public start(): void {
    if (this.shuttingDown) return;
    const gen = ++this.generation;
    this.terminateChildSync(this.proc);
    this.proc = null;

    const root = this.resourceRoot();
    const rawOverrideBridgeCmd = process.env.VVC_BRIDGE_CMD?.trim();
    const overrideBridgeCmd = this.allowE2eBridgeOverride() ? rawOverrideBridgeCmd : '';
    if (app.isPackaged && rawOverrideBridgeCmd && !overrideBridgeCmd) {
      this.logBridgeEvent(`gen=${gen} ignoring VVC_BRIDGE_CMD in packaged mode`);
    }
    const packagedBridgeExe = this.packagedBridgePath();
    const serverScript = path.join(root, 'bridge', 'server.py');

    let spawnCmd: string;
    let spawnArgs: string[];
    let usePackagedSidecar = false;

    if (overrideBridgeCmd) {
      spawnCmd = overrideBridgeCmd;
      spawnArgs = this.forwardedCliFlags();
      usePackagedSidecar = true;
    } else if (app.isPackaged) {
      const exists = fs.existsSync(packagedBridgeExe);
      const executable = this.isExecutableFile(packagedBridgeExe);
      if (!exists || !executable) {
        const errMsg = !exists
          ? `Bundled backend executable not found at ${packagedBridgeExe}.`
          : `Bundled backend executable is not executable: ${packagedBridgeExe}.`;
        this.logBridgeEvent(`gen=${gen} packaged=true binary=${packagedBridgeExe} exists=${exists} executable=${executable}`);
        this.setStatus({
          state: 'failed',
          pid: null,
          error: errMsg,
          hint: this.packagedReinstallHint(),
        });
        return;
      }
      spawnCmd = packagedBridgeExe;
      spawnArgs = this.forwardedCliFlags();
      usePackagedSidecar = true;
    } else {
      if (!fs.existsSync(serverScript)) {
        this.setStatus({
          state: 'failed',
          pid: null,
          error: `Python bridge script not found at ${serverScript}.`,
          hint: 'Reinstall the app or verify bridge/server.py is present.',
        });
        return;
      }
      const pyCheck = this.testPython();
      if (!pyCheck.ok) {
        const errMsg = pyCheck.error ?? 'Python verification failed.';
        console.error(`[vvc-bridge] Python check failed (${pyCheck.pythonPath}): ${errMsg}`);
        this.logBridgeEvent(`gen=${gen} python check failed (${pyCheck.pythonPath}): ${errMsg}`);
        this.setStatus({
          state: 'failed',
          pid: null,
          error: errMsg,
          hint: pyCheck.hint,
        });
        return;
      }
      const { cmd, prefixArgs } = this.resolvePython();
      spawnCmd = cmd;
      spawnArgs = [...prefixArgs, '-u', serverScript, ...this.forwardedCliFlags()];
    }

    const cmdExists = fs.existsSync(spawnCmd);
    const cmdExecutable = this.isExecutableFile(spawnCmd);
    console.error(
      `[vvc-bridge] gen=${gen} packaged=${app.isPackaged} binary=${spawnCmd} exists=${cmdExists} executable=${cmdExecutable} args=${JSON.stringify(spawnArgs)}`,
    );
    this.logBridgeEvent(
      `gen=${gen} packaged=${app.isPackaged} binary=${spawnCmd} exists=${cmdExists} executable=${cmdExecutable} args=${JSON.stringify(spawnArgs)}`,
    );

    const bundledDeno = this.resolveBundledDeno();
    const bundledFfmpeg = this.resolveBundledTool('ffmpeg');
    const bundledFfprobe = this.resolveBundledTool('ffprobe');
    const env: NodeJS.ProcessEnv = {
      ...process.env,
      ...(usePackagedSidecar ? {} : { PYTHONPATH: root }),
      PYTHONUNBUFFERED: '1',
      PYTHONIOENCODING: 'utf-8',
      PYTHONUTF8: '1',
      VVC_RESOURCES: root,
      PATH: app.isPackaged ? (process.env.PATH ?? '/usr/bin:/bin') : augmentedPath(process.env.PATH),
      ...(bundledFfmpeg && !process.env.VVC_FFMPEG ? { VVC_FFMPEG: bundledFfmpeg } : {}),
      ...(bundledFfprobe && !process.env.VVC_FFPROBE ? { VVC_FFPROBE: bundledFfprobe } : {}),
      ...(bundledDeno && !process.env.VVC_DENO ? { VVC_DENO: bundledDeno } : {}),
    };
    if (usePackagedSidecar) {
      delete env.PYTHONPATH;
      delete env.PYTHONHOME;
      delete env.VVC_PYTHON;
    }

    this.stderrTail = [];
    this.buffer = '';
    this.writeQueue = Promise.resolve();

    try {
      const child = spawn(spawnCmd, spawnArgs, {
        cwd: root,
        env,
        stdio: ['pipe', 'pipe', 'pipe'],
        detached: process.platform !== 'win32',
      });
      this.proc = child;
      this.setStatus({ state: 'handshaking', pid: child.pid ?? null, error: null, hint: null });

      const onStreamGone = (streamName: string) => (err: Error): void => {
        if (gen !== this.generation) return;
        this.logBridgeEvent(`gen=${gen} ${streamName} error: ${err.message}`);
        if (!isStreamGoneError(err)) {
          this.handleDeadGeneration(gen, `${streamName} error: ${err.message}`, null);
        }
      };

      child.stdin.on('error', onStreamGone('stdin'));
      child.stdout.on('error', onStreamGone('stdout'));
      child.stderr.on('error', onStreamGone('stderr'));

      child.stdout.setEncoding('utf-8');
      child.stdout.on('data', (chunk: string) => {
        if (gen === this.generation) this.handleStdout(gen, chunk);
      });

      child.stderr.setEncoding('utf-8');
      child.stderr.on('data', (chunk: string) => {
        if (gen !== this.generation) return;
        for (const l of chunk.split(/\r?\n/)) {
          if (l.length > 0) {
            console.error(`[vvc-bridge:stderr] ${l}`);
            this.stderrTail.push(l);
            if (this.stderrTail.length > 50) this.stderrTail.shift();
          }
        }
      });

      child.on('error', (err: Error) => {
        if (gen !== this.generation) return;
        console.error(`[vvc-bridge] gen=${gen} spawn error: ${err.message}`);
        this.logBridgeEvent(`gen=${gen} spawn error: ${err.message}`);
        const errText = app.isPackaged
          ? `Failed to start bundled backend (${spawnCmd}): ${err.message}`
          : `Failed to start Python (${spawnCmd}): ${err.message}`;
        const errHint = app.isPackaged
          ? this.packagedReinstallHint()
          : 'Check Python path in Settings & System Setup.';
        this.handleDeadGeneration(gen, errText, errHint);
      });

      child.on('exit', (code, signal) => {
        if (gen !== this.generation) return;
        console.error(`[vvc-bridge] gen=${gen} exit code=${code ?? 'null'} signal=${signal ?? 'null'}`);
        this.logBridgeEvent(`gen=${gen} exit code=${code ?? 'null'} signal=${signal ?? 'null'}\n${this.stderrTail.slice(-50).join('\n')}`);
        if (this.proc === child) this.proc = null;
        if (this.shuttingDown) return;
        const detail = this.stderrTail.slice(-3).join(' | ');
        const msg = detail
          ? `Python backend stopped unexpectedly: ${detail}`
          : `Python backend stopped unexpectedly (exit code ${code ?? 'unknown'}).`;
        this.handleDeadGeneration(gen, msg, null);
      });

      this.onReady(gen);
    } catch (err) {
      this.handleDeadGeneration(gen, `Could not launch Python backend: ${err instanceof Error ? err.message : String(err)}`, null);
    }
  }

  public getPackagedReinstallHint(): string {
    return this.packagedReinstallHint();
  }

  private clearColdStartNoticeTimer(): void {
    if (this.coldStartNoticeTimer) {
      clearTimeout(this.coldStartNoticeTimer);
      this.coldStartNoticeTimer = null;
    }
  }

  private getInitTimeoutMs(): number {
    const raw = process.env.VVC_BRIDGE_INIT_TIMEOUT_MS?.trim();
    if (raw) {
      const parsed = Number(raw);
      if (Number.isFinite(parsed) && parsed > 0) return parsed;
    }
    if (app.isPackaged && !this.hasCompletedInit) {
      return 240_000;
    }
    return 30_000;
  }

  private getColdStartNoticeMs(): number {
    const raw = process.env.VVC_BRIDGE_COLD_START_NOTICE_MS?.trim();
    if (raw) {
      const parsed = Number(raw);
      if (Number.isFinite(parsed) && parsed >= 0) return parsed;
    }
    return 5_000;
  }

  public async callInit(gen: number, clientVersion: string): Promise<unknown> {
    const timeoutMs = this.getInitTimeoutMs();
    const isFirstPackagedInit = app.isPackaged && !this.hasCompletedInit;
    this.clearColdStartNoticeTimer();
    if (isFirstPackagedInit) {
      const noticeMs = this.getColdStartNoticeMs();
      this.coldStartNoticeTimer = setTimeout(() => {
        this.coldStartNoticeTimer = null;
        if (gen !== this.generation || this.shuttingDown) return;
        if (this.status.state === 'handshaking' && this.proc && this.proc.exitCode === null) {
          this.logBridgeEvent(`gen=${gen} cold-start verification notice shown after ${noticeMs}ms`);
          this.setStatus({
            state: 'handshaking',
            error: null,
            hint: 'First launch: your system is verifying the app. This can take a few minutes.',
          });
        }
      }, noticeMs);
    }

    try {
      return await this.call('app.init', { client_version: clientVersion, protocol_version: 1 }, timeoutMs);
    } catch (err) {
      this.clearColdStartNoticeTimer();
      if (gen === this.generation && this.status.state === 'handshaking') {
        const msg = err instanceof Error ? err.message : String(err);
        const hint = app.isPackaged
          ? this.packagedReinstallHint()
          : 'Open Settings & System Setup to inspect Python configuration.';
        this.logBridgeEvent(`gen=${gen} app.init failed (${timeoutMs}ms): ${msg}`);
        this.terminateChildSync(this.proc);
        this.proc = null;
        this.setStatus({ state: 'failed', pid: null, error: msg, hint });
      }
      throw err;
    }
  }

  public markReady(gen: number): void {
    if (gen !== this.generation || this.shuttingDown) return;
    this.clearColdStartNoticeTimer();
    this.hasCompletedInit = true;
    this.reconnectAttempt = 0;
    this.setStatus({ state: 'running', pid: this.proc?.pid ?? null, error: null, hint: null, reconnectAttempt: 0 });
  }

  public restart(): void {
    this.reconnectAttempt = 0;
    this.failureTimestamps = [];
    this.shuttingDown = false;
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.start();
  }

  private handleDeadGeneration(gen: number, message: string, hint: string | null): void {
    if (gen !== this.generation) return;
    this.clearColdStartNoticeTimer();
    this.generation += 1;
    this.proc = null;
    this.rejectAllPending(new BridgeUnavailableError(message));
    if (this.shuttingDown) return;

    const now = Date.now();
    this.failureTimestamps = this.failureTimestamps.filter((t) => now - t < 30_000);
    this.failureTimestamps.push(now);
    this.reconnectAttempt += 1;

    if (this.reconnectAttempt > 5 || this.failureTimestamps.length >= 4) {
      this.setStatus({
        state: 'failed',
        pid: null,
        error: `${message} Stopped retrying after repeated failures.`,
        hint: hint ?? (app.isPackaged ? this.packagedReinstallHint() : 'Open Settings & System Setup to verify Python and FFmpeg.'),
        reconnectAttempt: this.reconnectAttempt,
      });
      return;
    }

    const delayMs = Math.min(8000, 400 * Math.pow(2, this.reconnectAttempt - 1));
    this.setStatus({ state: 'reconnecting', pid: null, error: message, hint, reconnectAttempt: this.reconnectAttempt });

    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      this.start();
    }, delayMs);
  }

  private handleStdout(gen: number, chunk: string): void {
    if (gen !== this.generation) return;
    this.buffer += chunk;
    let nlIdx = this.buffer.indexOf('\n');
    while (nlIdx !== -1) {
      const line = this.buffer.slice(0, nlIdx).trim();
      this.buffer = this.buffer.slice(nlIdx + 1);
      if (line.length > 0) this.processLine(line);
      nlIdx = this.buffer.indexOf('\n');
    }
  }

  private processLine(line: string): void {
    let msg: JsonRpcResponse;
    try {
      msg = JSON.parse(line) as JsonRpcResponse;
    } catch {
      console.warn(`[vvc-bridge:stdout-nonjson] ${line}`);
      this.logBridgeEvent(`stdout-nonjson: ${line}`);
      return;
    }

    if (msg.method === 'bridge.fatal' && msg.params && typeof msg.params === 'object') {
      const p = msg.params as { message?: unknown; hint?: unknown };
      this.setStatus({
        state: 'failed',
        error: typeof p.message === 'string' ? p.message : 'Python startup failed.',
        hint: typeof p.hint === 'string' ? p.hint : null,
      });
      return;
    }

    if (typeof msg.method === 'string') {
      this.onNotification(msg.method, msg.params);
      return;
    }

    if (typeof msg.id === 'number') {
      const pending = this.pending.get(msg.id);
      if (!pending) return;
      this.pending.delete(msg.id);
      clearTimeout(pending.timer);
      if (msg.error) {
        const errData = (msg.error as { data?: unknown }).data;
        if (errData && typeof errData === 'object') {
          pending.reject(new Error(`VVC_ERR:${JSON.stringify(errData)}`));
        } else {
          pending.reject(new Error(msg.error.message || `RPC error ${msg.error.code}`));
        }
      } else {
        pending.resolve(msg.result);
      }
    }
  }

  private send(payload: string, allowHandshake = false): Promise<void> {
    const run = async (): Promise<void> => {
      const st = this.status.state;
      const stateOk = st === 'running' || (allowHandshake && st === 'handshaking');
      const child = this.proc;
      if (
        !stateOk ||
        !child ||
        child.killed ||
        child.exitCode !== null ||
        !child.stdin ||
        child.stdin.destroyed ||
        !child.stdin.writable ||
        child.stdin.writableEnded
      ) {
        const reason = this.status.error ? `${this.status.state}: ${this.status.error}` : `state=${this.status.state}`;
        throw new BridgeUnavailableError(`Python backend is not connected (${reason}).`);
      }

      await new Promise<void>((resolve, reject) => {
        let settled = false;
        const finish = (err?: Error | null): void => {
          if (settled) return;
          settled = true;
          if (err) reject(isStreamGoneError(err) ? new BridgeUnavailableError(err.message) : err);
          else resolve();
        };

        try {
          const ok = child.stdin.write(payload, 'utf-8', (err) => {
            if (err) finish(err);
            else if (ok) finish(null);
          });
          if (!ok) child.stdin.once('drain', () => finish(null));
        } catch (err) {
          finish(err instanceof Error ? err : new Error(String(err)));
        }
      });
    };

    const next = this.writeQueue.then(run, run);
    this.writeQueue = next.catch(() => undefined);
    return next;
  }

  public call(method: string, params: Record<string, unknown> = {}, timeoutMs = 30_000): Promise<unknown> {
    const allowHandshake = method === 'app.init';
    const id = this.nextId++;
    const payload = JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n';

    return new Promise<unknown>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(
          new Error(
            `VVC_ERR:${JSON.stringify({
              code: 'BACKEND_UNAVAILABLE',
              user_message: 'The background engine took too long to respond.',
              user_hint: 'Please try again. If this keeps happening, restart the app.',
              technical_detail: `RPC timeout calling ${method}`,
              retryable: true,
            })}`,
          ),
        );
      }, timeoutMs);

      this.pending.set(id, { resolve, reject, timer });
      void this.send(payload, allowHandshake).catch((err: unknown) => {
        if (this.pending.delete(id)) {
          clearTimeout(timer);
          reject(err instanceof Error ? err : new BridgeUnavailableError(String(err)));
        }
      });
    });
  }

  private rejectAllPending(err: Error): void {
    for (const [id, req] of this.pending.entries()) {
      clearTimeout(req.timer);
      req.reject(err);
      this.pending.delete(id);
    }
  }

  private terminateChildSync(child: ChildProcessWithoutNullStreams | null): void {
    if (!child || child.pid === undefined) return;
    const pid = child.pid;
    try {
      if (!child.stdin.destroyed && !child.stdin.writableEnded) child.stdin.end();
    } catch {
      // Ignore
    }
    try {
      if (process.platform === 'win32') {
        spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], { stdio: 'ignore' });
      } else {
        try {
          process.kill(-pid, 'SIGTERM');
        } catch {
          child.kill('SIGTERM');
        }
        setTimeout(() => {
          try {
            process.kill(-pid, 'SIGKILL');
          } catch {
            // Already exited
          }
        }, 500);
      }
    } catch {
      // Ignore
    }
  }

  public async shutdown(): Promise<void> {
    if (this.shuttingDown) return;
    this.shuttingDown = true;
    this.clearColdStartNoticeTimer();
    this.generation += 1;
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.setStatus({ state: 'stopped', pid: null });
    this.rejectAllPending(new BridgeUnavailableError('Application shutting down'));

    const child = this.proc;
    this.proc = null;
    if (!child || child.pid === undefined) return;

    try {
      if (!child.stdin.destroyed && !child.stdin.writableEnded) child.stdin.end();
    } catch {
      // Ignore
    }

    const exited = await new Promise<boolean>((resolve) => {
      if (child.exitCode !== null) {
        resolve(true);
        return;
      }
      const t = setTimeout(() => resolve(false), 2000);
      child.once('exit', () => {
        clearTimeout(t);
        resolve(true);
      });
    });

    if (!exited) this.terminateChildSync(child);
  }
}
