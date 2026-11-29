import { client } from '../../api/client';
import type { ExportNamingPrefs, ExportPreflightItem } from '../../api/types';
import { DEFAULT_UI_PREFS, store, type AppStoreState } from '../../state/store';
import {
  createBadge,
  createButton,
  createCard,
  createField,
  createPopover,
  createSection,
  createSwitch,
} from '../../ui';
import { plural } from '../../utils/format';

const INVALID_FILENAME_RE = /[/\\:*?"<>|]/g;

export function sanitizeBaseName(raw: string): { value: string; hadInvalid: boolean } {
  const hadInvalid = INVALID_FILENAME_RE.test(raw);
  INVALID_FILENAME_RE.lastIndex = 0;
  const cleaned = raw.replace(INVALID_FILENAME_RE, '').slice(0, 40);
  return { value: cleaned, hadInvalid };
}

export function formatNamingExample(
  naming: ExportNamingPrefs,
  ext: string,
  stem: string,
  clipCount: number,
): string {
  const normExt = ext.startsWith('.') ? ext : `.${ext}`;
  const n = Math.max(1, clipCount);
  const width = Math.max(2, String(n).length);
  const base = naming.base_name.trim() || 'Clip';

  const makeOne = (rank: number, score: number, id: number): string => {
    if (naming.advanced_enabled) {
      const tpl = naming.advanced_template.trim() || DEFAULT_UI_PREFS.naming.advanced_template;
      try {
        return tpl
          .replace(/\{score(?::[^}]*)?\}/g, String(score).padStart(2, '0'))
          .replace(/\{stem\}/g, stem)
          .replace(/\{rank:0*(\d+)d\}/g, (_m, w) => String(rank).padStart(Number(w), '0'))
          .replace(/\{rank\}/g, String(rank))
          .replace(/\{id\}/g, String(id)) + normExt;
      } catch {
        return `${base}_${String(rank).padStart(width, '0')}${normExt}`;
      }
    }
    const parts: string[] = [];
    if (naming.add_score_prefix) parts.push(`score_${String(score).padStart(2, '0')}`);
    parts.push(base);
    if (naming.add_source_stem) parts.push(stem);
    parts.push(String(rank).padStart(width, '0'));
    return `${parts.join('_')}${normExt}`;
  };

  if (n === 1) return makeOne(1, 92, 1);
  return `${makeOne(1, 92, 1)} · ${makeOne(2, 87, 2)} · …`;
}

export function saveUiPrefs(patch: Partial<AppStoreState['uiPrefs']>): void {
  const cur = store.getState().uiPrefs;
  const next = {
    ...cur,
    ...patch,
    naming: patch.naming ? { ...cur.naming, ...patch.naming } : cur.naming,
  };
  store.update({ uiPrefs: next });
  void client.api().setUiPrefs(next as unknown as Record<string, unknown>);
}

export function createNamingCard(
  state: AppStoreState,
  onPreflightResult: (items: ExportPreflightItem[]) => void,
): HTMLElement {
  const exp = state.settings!.export;
  const naming = state.uiPrefs.naming;
  const approvedCount = state.clips.filter((c) => c.approved).length;
  const stem = state.video?.path.split(/[/\\]/).pop()?.replace(/\.[^.]+$/, '') ?? 'video';

  const card = createCard({ title: 'File Name' });

  const baseField = createField({
    label: 'Base name',
    value: naming.base_name,
    placeholder: 'Clip',
  });
  baseField.input.id = 'exp-base-name';

  const exampleEl = document.createElement('div');
  exampleEl.className = 'vvc-field-helper mono';
  exampleEl.id = 'exp-name-example';
  const refreshExample = (n: ExportNamingPrefs): void => {
    exampleEl.textContent = formatNamingExample(n, exp.ext, stem, approvedCount);
  };
  refreshExample(naming);

  // Conflict preflight chip + popover
  const conflictSlot = document.createElement('div');
  conflictSlot.className = 'ks-row';
  conflictSlot.id = 'exp-preflight-slot';

  let preflightTimer: number | undefined;
  const runPreflight = (n: ExportNamingPrefs, immediate = false): void => {
    if (!exp.output_dir || approvedCount === 0) {
      conflictSlot.replaceChildren();
      onPreflightResult([]);
      return;
    }
    window.clearTimeout(preflightTimer);
    const exec = (): void => {
      void client.exportPreflight(exp, n).then((res) => {
        if (!conflictSlot.isConnected) return;
        onPreflightResult(res.items);
        const existing = res.items.filter((i) => i.exists);
        conflictSlot.replaceChildren();
        if (existing.length > 0) {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'badge badge--warn';
          btn.id = 'exp-preflight-chip';
          btn.style.cursor = 'pointer';
          btn.style.border = 'none';
          btn.textContent = `${existing.length} of ${plural(res.items.length, 'file')} already exist in this folder`;
          btn.addEventListener('click', () => {
            const list = document.createElement('div');
            list.className = 'vvc-preflight-pop';
            for (const item of existing.slice(0, 12)) {
              const row = document.createElement('div');
              row.className = 'mono';
              row.style.fontSize = '12px';
              row.textContent = item.filename;
              list.appendChild(row);
            }
            if (existing.length > 12) {
              const more = document.createElement('div');
              more.className = 'vvc-field-helper';
              more.textContent = `…and ${existing.length - 12} more`;
              list.appendChild(more);
            }
            createPopover({ anchor: btn, label: 'Existing files', content: list });
          });
          conflictSlot.appendChild(btn);
        }
      }).catch(() => undefined);
    };
    if (immediate) {
      exec();
    } else {
      preflightTimer = window.setTimeout(exec, 300);
    }
  };

  baseField.input.addEventListener('input', () => {
    const raw = baseField.input.value;
    const { value, hadInvalid } = sanitizeBaseName(raw);
    if (value !== raw) {
      baseField.input.value = value;
    }
    if (hadInvalid) {
      baseField.setError('Characters / \\ : * ? " < > | are not allowed');
    } else if (raw.length > 40) {
      baseField.setError('Maximum 40 characters');
    } else {
      baseField.setError('');
    }
    const nextNaming = { ...store.getState().uiPrefs.naming, base_name: value || 'Clip' };
    saveUiPrefs({ naming: nextNaming });
    refreshExample(nextNaming);
    runPreflight(nextNaming);
  });

  const swScore = createSwitch({
    label: 'Add viral score prefix',
    checked: naming.add_score_prefix,
    onChange: (checked) => {
      const nextNaming = { ...store.getState().uiPrefs.naming, add_score_prefix: checked };
      saveUiPrefs({ naming: nextNaming });
      refreshExample(nextNaming);
      runPreflight(nextNaming);
    },
  });

  const swStem = createSwitch({
    label: 'Add source video name',
    checked: naming.add_source_stem,
    onChange: (checked) => {
      const nextNaming = { ...store.getState().uiPrefs.naming, add_source_stem: checked };
      saveUiPrefs({ naming: nextNaming });
      refreshExample(nextNaming);
      runPreflight(nextNaming);
    },
  });

  // Collapsed Advanced Pattern section
  const advBody = document.createElement('div');
  advBody.style.display = 'flex';
  advBody.style.flexDirection = 'column';
  advBody.style.gap = 'var(--sp-2)';

  const swAdv = createSwitch({
    label: 'Use custom pattern',
    checked: naming.advanced_enabled,
    onChange: (checked) => {
      const nextNaming = { ...store.getState().uiPrefs.naming, advanced_enabled: checked };
      saveUiPrefs({ naming: nextNaming });
      refreshExample(nextNaming);
      runPreflight(nextNaming);
    },
  });

  const advField = createField({
    label: 'Pattern template',
    value: naming.advanced_template,
    placeholder: DEFAULT_UI_PREFS.naming.advanced_template,
  });
  advField.input.id = 'exp-adv-template';

  const tokenRow = document.createElement('div');
  tokenRow.className = 'ks-row';
  for (const tok of ['{score}', '{stem}', '{rank}', '{id}']) {
    const tokBtn = createButton({
      label: tok,
      variant: 'ghost',
      size: 'sm',
      onClick: () => {
        advField.input.value += tok;
        advField.input.dispatchEvent(new Event('input'));
      },
    });
    tokenRow.appendChild(tokBtn.el);
  }
  const resetBtn = createButton({
    label: 'Reset to default',
    variant: 'ghost',
    size: 'sm',
    onClick: () => {
      advField.setValue(DEFAULT_UI_PREFS.naming.advanced_template);
      const nextNaming = { ...store.getState().uiPrefs.naming, advanced_template: DEFAULT_UI_PREFS.naming.advanced_template };
      saveUiPrefs({ naming: nextNaming });
      refreshExample(nextNaming);
      runPreflight(nextNaming);
    },
  });
  tokenRow.appendChild(resetBtn.el);

  advField.input.addEventListener('input', () => {
    const val = advField.input.value;
    if (!val.trim()) {
      advField.setError('Pattern cannot be empty');
    } else {
      advField.setError('');
    }
    const nextNaming = { ...store.getState().uiPrefs.naming, advanced_template: val };
    saveUiPrefs({ naming: nextNaming });
    refreshExample(nextNaming);
    runPreflight(nextNaming);
  });

  const advSection = createSection({
    title: 'Advanced pattern',
    expanded: naming.advanced_enabled,
  });
  advSection.body.append(swAdv.el, advField.el, tokenRow);

  const infoBadge = createBadge(`Zero-padded ${Math.max(2, String(Math.max(1, approvedCount)).length)} digits`, 'neutral');
  card.body.append(baseField.el, swScore.el, swStem.el, exampleEl, infoBadge, conflictSlot, advSection.el);

  // Trigger initial preflight check immediately
  runPreflight(naming, true);
  return card.el;
}
