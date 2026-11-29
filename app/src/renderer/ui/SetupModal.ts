import { client } from '../api/client';
import { store } from '../state/store';
import { createBadge } from './Badge';
import { createButton } from './Button';
import { createField } from './Field';
import { createModal } from './Modal';
import { createSection } from './Section';
import type { ToastManager } from './Toast';

export async function openSetupModal(toasts: ToastManager): Promise<void> {
  const api = client.api();
  const appPaths = await api.appPaths().catch(() => null);
  const isPackaged = Boolean(appPaths?.isPackaged);
  const body = document.createElement('div');
  body.className = 'stack-md';

  // 1. Engine Configuration
  const pyField = createField({
    label: 'Engine Path (optional)',
    placeholder: '/path/to/.venv/bin/python',
    helper: 'Leave blank to use the built-in environment.',
  });
  pyField.input.id = 'setup-python-input';

  try {
    const cfg = await api.getPythonConfig();
    pyField.setValue(cfg.pythonPath);
  } catch {
    // Ignore outside Electron
  }

  const pyResult = document.createElement('div');
  pyResult.className = 'vvc-field-helper mono';
  pyResult.id = 'setup-python-result';

  const pyBtns = document.createElement('div');
  pyBtns.className = 'ks-row';

  const testBtn = createButton({
    label: 'Test Connection',
    variant: 'secondary',
    size: 'sm',
    iconName: 'bolt',
    onClick: async () => {
      testBtn.setLoading(true);
      try {
        const res = await api.testPython(pyField.input.value);
        pyResult.textContent = res.ok
          ? `OK: Python ${res.pythonVersion} · vvc ${res.vvcVersion} (${res.pythonPath})`
          : `Failed (${res.pythonPath}): ${res.error ?? 'Unknown error'}`;
      } catch (err) {
        pyResult.textContent = err instanceof Error ? err.message : String(err);
      } finally {
        testBtn.setLoading(false);
      }
    },
  });
  testBtn.el.id = 'setup-test-python';

  const saveRestartBtn = createButton({
    label: 'Save & Restart',
    variant: 'primary',
    size: 'sm',
    iconName: 'refresh',
    onClick: async () => {
      await api.setPythonConfig(pyField.input.value);
      await api.restartBridge();
      toasts.show('Restarting background engine…', 'info');
    },
  });
  saveRestartBtn.el.id = 'setup-save-python';

  pyBtns.append(testBtn.el, saveRestartBtn.el);

  // 2. First-Run System Checklist
  const checklist = document.createElement('div');
  checklist.className = 'stack-sm';

  const st = store.getState();
  const pyTest = isPackaged
    ? { ok: true, pythonPath: '', pythonVersion: '', vvcVersion: '', error: null }
    : await api.testPython(pyField.input.value).catch(() => ({
      ok: false,
      pythonPath: '',
      pythonVersion: '',
      vvcVersion: '',
      error: 'Not tested',
    }));

  const makeRow = (label: string, ok: boolean, detail: string): HTMLElement => {
    const row = document.createElement('div');
    row.className = 'ks-pane-item';
    const left = document.createElement('span');
    left.textContent = `${label} — ${detail}`;
    const badge = createBadge(ok ? 'Ready' : 'Missing', ok ? 'ok' : 'warn');
    row.append(left, badge);
    return row;
  };

  if (!isPackaged) {
    checklist.append(
      makeRow('Runtime Environment', pyTest.ok, pyTest.ok ? `v${pyTest.pythonVersion}` : (pyTest.error ?? 'Not found')),
      makeRow('Core Engine', pyTest.ok, pyTest.ok ? `v${pyTest.vvcVersion}` : 'Missing dependencies'),
    );
  }
  checklist.append(
    makeRow(
      'Media Tools',
      Boolean(st.toolsOk && st.hardware),
      st.hardware ? 'Bundled & Ready' : (st.toolsError ?? 'Not detected'),
    ),
  );

  const selfTestOut = document.createElement('pre');
  selfTestOut.className = 'vvc-field-helper mono';
  selfTestOut.style.whiteSpace = 'pre-wrap';

  const selfTestBtn = createButton({
    label: 'Run System Check',
    variant: 'secondary',
    size: 'sm',
    onClick: async () => {
      selfTestBtn.setLoading(true);
      try {
        const res = await client.runSelfTest();
        selfTestOut.textContent = res.formatted;
      } catch (err) {
        selfTestOut.textContent = err instanceof Error ? err.message : String(err);
      } finally {
        selfTestBtn.setLoading(false);
      }
    },
  });

  // 3. OS Install Instructions
  const guide = createSection({ title: 'Install Instructions by OS', expanded: !st.toolsOk || !pyTest.ok });
  const guidePre = document.createElement('pre');
  guidePre.className = 'vvc-field-helper mono';
  guidePre.style.whiteSpace = 'pre-wrap';
  guidePre.textContent = [
    'macOS:   brew install ffmpeg python@3.12',
    'Windows: winget install Gyan.FFmpeg Python.Python.3.12',
    'Linux:   sudo apt install ffmpeg python3 python3-venv',
    'Backend: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt',
  ].join('\n');
  guide.body.appendChild(guidePre);

  // 4. Download Engine Section
  const dlSection = createSection({ title: 'Download Engine', expanded: true });
  const dlStatusEl = document.createElement('div');
  dlStatusEl.className = 'stack-sm';
  const dlVerLine = document.createElement('div');
  dlVerLine.className = 'vvc-field-helper mono';
  dlVerLine.id = 'setup-dl-status';
  dlVerLine.textContent = 'Checking download engine…';
  const dlJsLine = document.createElement('div');
  dlJsLine.className = 'vvc-field-helper';
  dlJsLine.id = 'setup-dl-js-status';
  const dlUpdateMsg = document.createElement('div');
  dlUpdateMsg.className = 'vvc-field-helper';
  dlUpdateMsg.id = 'setup-dl-update-msg';

  const refreshDlStatus = async (): Promise<void> => {
    try {
      const es = await client.downloadEngineStatus(st.uiPrefs.js_runtime_path);
      store.updateDownload({ engineStatus: es });
      dlVerLine.textContent = `Version ${es.yt_dlp_version}`;
      dlJsLine.textContent = es.js_runtime.found
        ? 'High-resolution (4K/8K) support ready'
        : 'High-resolution support missing — some 4K/8K formats may be unavailable.';
    } catch {
      dlVerLine.textContent = 'Download engine status unavailable.';
    }
  };
  void refreshDlStatus();

  const dlBtns = document.createElement('div');
  dlBtns.className = 'ks-row';
  let pendingLatestVersion: string | null = null;

  const updateEngineBtn = createButton({
    label: 'Update',
    variant: 'primary',
    size: 'sm',
    disabled: true,
    onClick: async () => {
      updateEngineBtn.setLoading(true);
      dlUpdateMsg.textContent = `Updating to ${pendingLatestVersion ?? 'latest'}…`;
      try {
        const res = await client.downloadEngineUpdate();
        dlUpdateMsg.textContent = res.message;
        toasts.show(res.message, 'ok');
        await refreshDlStatus();
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        dlUpdateMsg.textContent = msg;
        toasts.show(msg, 'danger');
      } finally {
        updateEngineBtn.setLoading(false);
      }
    },
  });
  updateEngineBtn.el.id = 'setup-dl-update';

  const checkUpdateBtn = createButton({
    label: 'Check for updates',
    variant: 'secondary',
    size: 'sm',
    onClick: async () => {
      checkUpdateBtn.setLoading(true);
      try {
        const res = await client.downloadEngineCheckUpdate();
        if (res.error) {
          dlUpdateMsg.textContent = `Update check failed: ${res.error}`;
        } else if (res.update_available && res.latest_version) {
          pendingLatestVersion = res.latest_version;
          dlUpdateMsg.textContent = `Update available: ${res.current_version} → ${res.latest_version}`;
          updateEngineBtn.setDisabled(false);
        } else {
          dlUpdateMsg.textContent = `Up to date (${res.current_version}).`;
          updateEngineBtn.setDisabled(true);
        }
      } catch (err) {
        dlUpdateMsg.textContent = err instanceof Error ? err.message : String(err);
      } finally {
        checkUpdateBtn.setLoading(false);
      }
    },
  });
  checkUpdateBtn.el.id = 'setup-dl-check-update';

  const revertBtn = createButton({
    label: 'Restore Default',
    variant: 'ghost',
    size: 'sm',
    onClick: async () => {
      await client.downloadEngineRevert();
      dlUpdateMsg.textContent = 'Restored default engine. Click Restart to apply.';
      await refreshDlStatus();
    },
  });
  revertBtn.el.id = 'setup-dl-revert';

  const restartEngBtn = createButton({
    label: 'Restart Engine',
    variant: 'ghost',
    size: 'sm',
    iconName: 'refresh',
    onClick: async () => {
      await client.downloadEngineRestart();
      await api.restartBridge();
      toasts.show('Restarting download engine…', 'info');
    },
  });
  restartEngBtn.el.id = 'setup-dl-restart';

  dlBtns.append(checkUpdateBtn.el, updateEngineBtn.el, revertBtn.el, restartEngBtn.el);
  dlStatusEl.append(dlVerLine, dlJsLine, dlBtns, dlUpdateMsg);
  dlSection.body.append(dlStatusEl);

  if (isPackaged) {
    body.append(checklist, selfTestBtn.el, selfTestOut, dlSection.el);
  } else {
    body.append(pyField.el, pyBtns, pyResult, checklist, selfTestBtn.el, selfTestOut, dlSection.el, guide.el);
  }

  const m = createModal({
    title: 'Settings & System Setup',
    body,
    actions: [createButton({ label: 'Close', variant: 'primary', onClick: () => m.close() }).el],
  });
  m.open();
}
