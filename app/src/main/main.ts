import { app, BrowserWindow, dialog, session } from 'electron';
import fs from 'node:fs';
import path from 'node:path';
import { BridgeProcess, BridgeStatus } from './bridgeProcess';
import { registerIpcHandlers } from './ipc';
import { installMediaProtocolHandler, registerMediaProtocolSchema, allowMediaPath } from './mediaProtocol';
import { installAppMenu } from './menu';
import { loadWindowState, saveWindowState } from './windowState';

registerMediaProtocolSchema();

// Pin userData to "ViralVideoClipper" regardless of CFBundleExecutable ("vvc")
const hasUserDataArg = process.argv.some((a) => a === '--user-data-dir' || a.startsWith('--user-data-dir='));
if (!hasUserDataArg) {
  app.setPath('userData', path.join(app.getPath('appData'), 'ViralVideoClipper'));
}
app.setName('Viral Video Clipper');

let mainWindow: BrowserWindow | null = null;
let bridge: BridgeProcess | null = null;
let windowShown = false;
let uncaughtExceptionCount = 0;
let activeTaskKind: string | null = null;
let isQuittingConfirmed = false;
let closePromptOpen = false;
let bridgeShuttingDown = false;

function confirmAppQuit(targetWin: BrowserWindow | null): boolean {
  if (isQuittingConfirmed || process.env.VVC_E2E_MODE === '1') {
    return true;
  }
  if (closePromptOpen) {
    return false;
  }
  closePromptOpen = true;
  try {
    const detail = activeTaskKind
      ? 'A task is currently in progress. Closing now will cancel it.'
      : 'Any unsaved progress will be closed.';
    const opts: Electron.MessageBoxSyncOptions = {
      type: 'question',
      title: 'Viral Video Clipper',
      message: 'Do you want to close the Viral Video Clipper?',
      detail,
      buttons: ['Close', 'Cancel'],
      defaultId: 1,
      cancelId: 1,
    };
    const choice =
      targetWin && !targetWin.isDestroyed()
        ? dialog.showMessageBoxSync(targetWin, opts)
        : dialog.showMessageBoxSync(opts);
    if (choice === 0) {
      isQuittingConfirmed = true;
      activeTaskKind = null;
      return true;
    }
    return false;
  } finally {
    closePromptOpen = false;
  }
}

export function getUncaughtExceptionCount(): number {
  return uncaughtExceptionCount;
}

function handleMainProcessError(kind: string, err: unknown): void {
  uncaughtExceptionCount += 1;
  const msg = err instanceof Error ? (err.stack || err.message) : String(err);
  try {
    const logPath = path.join(app.getPath('logs'), 'main-errors.log');
    fs.mkdirSync(path.dirname(logPath), { recursive: true });
    fs.appendFileSync(logPath, `[${new Date().toISOString()}] [${kind}] ${msg}\n`, 'utf-8');
  } catch {
    // Ignore log failure
  }
  if (mainWindow && !mainWindow.isDestroyed() && !mainWindow.webContents.isDestroyed()) {
    mainWindow.webContents.send('vvc:bridge-status', {
      state: 'failed',
      pid: bridge?.getStatus().pid ?? null,
      error: `Main process error (${kind}): ${err instanceof Error ? err.message : String(err)}`,
      hint: 'Check logs or restart the backend.',
      reconnectAttempt: 0,
    } satisfies BridgeStatus);
  } else if (app.isReady()) {
    dialog.showErrorBox('Viral Video Clipper Error', msg);
  }
}

process.on('uncaughtException', (err) => handleMainProcessError('uncaughtException', err));
process.on('unhandledRejection', (reason) => handleMainProcessError('unhandledRejection', reason));

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
}

function showMainWindow(): void {
  if (mainWindow && !mainWindow.isDestroyed() && !windowShown) {
    windowShown = true;
    mainWindow.show();
  }
}

function sendToRenderer(channel: string, payload: unknown): void {
  if (mainWindow && !mainWindow.isDestroyed() && !mainWindow.webContents.isDestroyed()) {
    mainWindow.webContents.send(channel, payload);
  }
}

async function runBridgeInit(gen: number): Promise<void> {
  if (!bridge) {
    return;
  }
  try {
    const result = await bridge.callInit(gen, app.getVersion());
    bridge.markReady(gen);
    sendToRenderer('vvc:init-data', result);
  } catch (err) {
    if (bridge.getGeneration() !== gen) return;
    const msg = err instanceof Error ? err.message : String(err);
    console.error('[vvc-bridge] app.init failed:', msg);
    if (bridge.getStatus().state !== 'failed') {
      sendToRenderer('vvc:bridge-status', {
        state: 'failed',
        pid: null,
        error: msg,
        hint: app.isPackaged
          ? bridge.getPackagedReinstallHint()
          : 'Open Settings & System Setup to inspect Python configuration.',
        reconnectAttempt: 0,
      } satisfies BridgeStatus);
    }
  }
}

function createWindow(): void {
  const bounds = loadWindowState();
  const isMac = process.platform === 'darwin';
  const isWin = process.platform === 'win32';

  const win = new BrowserWindow({
    width: bounds.width,
    height: bounds.height,
    ...(bounds.x !== undefined && bounds.y !== undefined ? { x: bounds.x, y: bounds.y } : {}),
    minWidth: 1040,
    minHeight: 680,
    show: false,
    backgroundColor: '#0f0f11',
    title: 'Viral Video Clipper',
    icon: path.resolve(__dirname, '..', 'renderer', 'assets', 'brand', 'app-icon.png'),
    titleBarStyle: isMac ? 'hiddenInset' : (isWin ? 'hidden' : 'hidden'),
    ...(isWin
      ? {
        titleBarOverlay: {
          color: '#090a0b',
          symbolColor: '#f6f6f6',
          height: 40,
        },
      }
      : {}),
    ...(isMac ? { trafficLightPosition: { x: 14, y: 12 } } : {}),
    webPreferences: {
      preload: path.resolve(__dirname, '..', 'preload', 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      allowRunningInsecureContent: false,
      devTools: !app.isPackaged || process.env.VVC_E2E_MODE === '1',
    },
  });

  if (bounds.isMaximized) {
    win.maximize();
  }

  mainWindow = win;
  installAppMenu(win);

  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.webContents.on('will-navigate', (event, url) => {
    if (!url.startsWith('file://')) {
      event.preventDefault();
    }
  });

  const persistBounds = (): void => {
    if (win.isDestroyed()) {
      return;
    }
    const rect = win.getNormalBounds();
    saveWindowState({
      width: rect.width,
      height: rect.height,
      x: rect.x,
      y: rect.y,
      isMaximized: win.isMaximized(),
    });
  };

  win.on('resize', persistBounds);
  win.on('move', persistBounds);
  win.on('close', (e) => {
    persistBounds();
    if (!confirmAppQuit(win)) {
      e.preventDefault();
      return;
    }
  });
  win.on('closed', () => {
    mainWindow = null;
  });

  const htmlPath = path.resolve(__dirname, '..', 'renderer', 'index.html');
  void win.loadFile(htmlPath);

  // Safety fallback in case renderer-ready is delayed
  setTimeout(() => showMainWindow(), 2500);
}

app.on('second-instance', () => {
  if (mainWindow) {
    if (mainWindow.isMinimized()) {
      mainWindow.restore();
    }
    mainWindow.focus();
  }
});

app.whenReady().then(() => {
  const dockIconPath = path.resolve(__dirname, '..', 'renderer', 'assets', 'brand', 'app-icon.png');
  if (process.platform === 'darwin' && app.dock && fs.existsSync(dockIconPath)) {
    app.dock.setIcon(dockIconPath);
  }

  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    callback({
      responseHeaders: {
        ...details.responseHeaders,
        'Content-Security-Policy': [
          "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data: vvc-media:; media-src 'self' vvc-media:; connect-src 'none'; object-src 'none'; frame-src 'none'; base-uri 'self'",
        ],
      },
    });
  });

  installMediaProtocolHandler();

  bridge = new BridgeProcess({
    onStatus: (status) => sendToRenderer('vvc:bridge-status', status),
    onNotification: (method, params) => {
      if (method === 'event') {
        if (typeof params === 'object' && params !== null) {
          const ev = params as Record<string, unknown>;
          if (
            typeof ev.kind === 'string' &&
            (ev.kind.startsWith('download') || ev.kind === 'analyze' || ev.kind === 'export')
          ) {
            if (ev.type === 'progress') activeTaskKind = ev.kind;
            else if (ev.type === 'done' || ev.type === 'error') activeTaskKind = null;
          }
          if (ev.type === 'item' && ev.name === 'clip_exported' && typeof ev.payload === 'object' && ev.payload !== null) {
            const p = (ev.payload as Record<string, unknown>).path;
            if (typeof p === 'string') {
              allowMediaPath(p);
            }
          } else if (ev.type === 'done' && ev.kind === 'export' && Array.isArray(ev.payload)) {
            for (const item of ev.payload) {
              if (typeof item === 'object' && item !== null && typeof (item as Record<string, unknown>).path === 'string') {
                allowMediaPath((item as Record<string, unknown>).path as string);
              }
            }
          } else if (ev.type === 'done' && ev.kind === 'download' && typeof ev.payload === 'object' && ev.payload !== null) {
            const p = (ev.payload as Record<string, unknown>).path;
            if (typeof p === 'string' && p) {
              allowMediaPath(p);
            }
          } else if (ev.type === 'item' && ev.name === 'stream_info' && typeof ev.payload === 'object' && ev.payload !== null) {
            const tp = (ev.payload as Record<string, unknown>).thumbnail_path;
            if (typeof tp === 'string' && tp) {
              allowMediaPath(tp);
            }
          } else if (ev.type === 'item' && ev.name === 'preview_ready' && typeof ev.payload === 'object' && ev.payload !== null) {
            const pp = (ev.payload as Record<string, unknown>).path;
            if (typeof pp === 'string' && pp) {
              allowMediaPath(pp);
            }
          }
        }
        sendToRenderer('vvc:bridge-event', params);
      }
    },
    onReady: (gen) => {
      void runBridgeInit(gen);
    },
  });

  registerIpcHandlers(
    () => mainWindow,
    bridge,
    () => showMainWindow(),
  );

  createWindow();
  bridge.start();
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    windowShown = false;
    createWindow();
  }
});

app.on('before-quit', (e) => {
  if (!confirmAppQuit(mainWindow)) {
    e.preventDefault();
    return;
  }
  if (bridgeShuttingDown || !bridge) {
    return;
  }
  e.preventDefault();
  bridgeShuttingDown = true;
  void bridge.shutdown().finally(() => {
    app.quit();
  });
});
