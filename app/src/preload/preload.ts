import { contextBridge, ipcRenderer, webUtils } from 'electron';

export type Unsubscribe = () => void;

export interface VvcPreloadApi {
  bridgeCall: (method: string, params?: Record<string, unknown>) => Promise<unknown>;
  bridgeStatus: () => Promise<unknown>;
  onBridgeStatus: (cb: (status: unknown) => void) => Unsubscribe;
  onBridgeEvent: (cb: (event: unknown) => void) => Unsubscribe;
  onInitData: (cb: (data: unknown) => void) => Unsubscribe;
  onShortcut: (cb: (action: string) => void) => Unsubscribe;
  openVideoDialog: () => Promise<string | null>;
  getPathForFile: (file: File) => string;
  chooseFolderDialog: (initialDir?: string) => Promise<string | null>;
  revealInFolder: (targetPath: string) => Promise<void>;
  trashItem: (targetPath: string) => Promise<boolean>;
  getUiPrefs: () => Promise<Record<string, unknown>>;
  setUiPrefs: (prefs: Record<string, unknown>) => Promise<Record<string, unknown>>;
  openPath: (targetPath: string) => Promise<string>;
  clipboardWrite: (text: string) => Promise<void>;
  clipboardRead: () => Promise<string>;
  appPaths: () => Promise<{
    userData: string;
    logs: string;
    temp: string;
    home: string;
    videos?: string;
    platform: string;
    arch: string;
    isPackaged?: boolean;
  }>;
  windowControl: (action: 'minimize' | 'maximize' | 'close') => Promise<boolean>;
  isWindowMaximized: () => Promise<boolean>;
  diskSpace: (targetDir: string) => Promise<{ exists: boolean; writable: boolean; freeBytes: number }>;
  mkdir: (targetDir: string) => Promise<boolean>;
  getPythonConfig: () => Promise<{ pythonPath: string }>;
  setPythonConfig: (pythonPath: string) => Promise<boolean>;
  testPython: (candidatePath?: string) => Promise<{
    ok: boolean;
    pythonPath: string;
    pythonVersion: string;
    vvcVersion: string;
    error: string | null;
  }>;
  restartBridge: () => Promise<boolean>;
  debugMainErrors: () => Promise<{ count: number }>;
  signalReady: () => void;
}

function subscribe(channel: string, cb: (payload: unknown) => void): Unsubscribe {
  const listener = (_event: Electron.IpcRendererEvent, payload: unknown): void => cb(payload);
  ipcRenderer.on(channel, listener);
  return () => ipcRenderer.removeListener(channel, listener);
}

const api: VvcPreloadApi = {
  bridgeCall: (method, params = {}) => ipcRenderer.invoke('vvc:bridge-call', method, params),
  bridgeStatus: () => ipcRenderer.invoke('vvc:bridge-status'),
  onBridgeStatus: (cb) => subscribe('vvc:bridge-status', cb),
  onBridgeEvent: (cb) => subscribe('vvc:bridge-event', cb),
  onInitData: (cb) => subscribe('vvc:init-data', cb),
  onShortcut: (cb) => subscribe('vvc:shortcut', (p) => cb(typeof p === 'string' ? p : '')),
  openVideoDialog: () => ipcRenderer.invoke('vvc:dialog-open-video'),
  getPathForFile: (file) => webUtils.getPathForFile(file),
  chooseFolderDialog: (initialDir) => ipcRenderer.invoke('vvc:dialog-choose-folder', initialDir),
  revealInFolder: (targetPath) => ipcRenderer.invoke('vvc:reveal-in-folder', targetPath),
  trashItem: (targetPath) => ipcRenderer.invoke('vvc:trash-item', targetPath),
  getUiPrefs: () => ipcRenderer.invoke('vvc:ui-prefs-get'),
  setUiPrefs: (prefs) => ipcRenderer.invoke('vvc:ui-prefs-set', prefs),
  openPath: (targetPath) => ipcRenderer.invoke('vvc:open-path', targetPath),
  clipboardWrite: (text) => ipcRenderer.invoke('vvc:clipboard-write', text),
  clipboardRead: () => ipcRenderer.invoke('vvc:clipboard-read'),
  appPaths: () => ipcRenderer.invoke('vvc:app-paths'),
  windowControl: (action) => ipcRenderer.invoke('vvc:window-control', action),
  isWindowMaximized: () => ipcRenderer.invoke('vvc:window-is-maximized'),
  diskSpace: (targetDir) => ipcRenderer.invoke('vvc:disk-space', targetDir),
  mkdir: (targetDir) => ipcRenderer.invoke('vvc:mkdir', targetDir),
  getPythonConfig: () => ipcRenderer.invoke('vvc:python-config-get'),
  setPythonConfig: (pythonPath) => ipcRenderer.invoke('vvc:python-config-set', pythonPath),
  testPython: (candidatePath) => ipcRenderer.invoke('vvc:python-test', candidatePath),
  restartBridge: () => ipcRenderer.invoke('vvc:bridge-restart'),
  debugMainErrors: () => ipcRenderer.invoke('vvc:debug-main-errors'),
  signalReady: () => ipcRenderer.send('vvc:renderer-ready'),
};

contextBridge.exposeInMainWorld('vvc', api);
