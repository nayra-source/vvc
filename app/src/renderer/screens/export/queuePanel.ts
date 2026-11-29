import { client } from '../../api/client';
import { store, type AppStoreState, type ExportQueueItem } from '../../state/store';
import {
  createBadge,
  createButton,
  createCard,
  createMiddleEllipsis,
  createModal,
  openContextMenu,
  ToastManager,
} from '../../ui';

export function buildQueuePanel(state: AppStoreState, toasts: ToastManager): HTMLElement {
  const card = createCard({ title: 'Export Queue' });
  card.el.id = 'exp-queue-card';
  const qList = document.createElement('div');
  qList.className = 'exp-queue-list';
  qList.id = 'exp-queue-list';

  const queueItems: ExportQueueItem[] =
    state.exportQueue.length > 0
      ? state.exportQueue
      : state.clips
          .filter((c) => c.approved)
          .map((c, idx) => ({
            clipId: c.id,
            rank: idx + 1,
            filename: `${state.uiPrefs.naming.base_name || 'Clip'}_${String(idx + 1).padStart(2, '0')}${state.settings?.export.ext ?? '.mov'}`,
            duration: Math.max(0.1, c.end - c.start),
            status: 'pending' as const,
            encoder: '',
            seconds: null,
            error: null,
            notes: [],
            path: null,
          }));

  if (queueItems.length === 0) {
    const empty = document.createElement('div');
    empty.className = 'vvc-field-helper';
    empty.textContent = 'Queue will appear here when clips are approved.';
    qList.appendChild(empty);
    card.body.appendChild(qList);
    return card.el;
  }

  for (const item of queueItems) {
    const row = document.createElement('div');
    row.className = 'exp-queue-row';
    row.dataset.clipId = String(item.clipId);
    row.dataset.status = item.status;
    if (item.error) row.dataset.error = item.error;

    const mainRow = document.createElement('div');
    mainRow.className = 'exp-queue-main';

    const name = createMiddleEllipsis(item.filename, 34);
    name.title = item.path ?? item.filename;

    const wasReplaced = item.notes.some((n) => n.toLowerCase().includes('replaced'));
    const statusLabel =
      item.status === 'done'
        ? wasReplaced
          ? 'Replaced'
          : 'Done'
        : item.status === 'failed'
          ? 'Failed'
          : item.status === 'running'
            ? 'Exporting'
            : item.status === 'skipped'
              ? 'Skipped'
              : item.status === 'deleted'
                ? 'Deleted'
                : 'Pending';
    const badgeKind =
      item.status === 'done'
        ? 'ok'
        : item.status === 'failed'
          ? 'danger'
          : item.status === 'running'
            ? 'accent'
            : item.status === 'skipped'
              ? 'warn'
              : 'neutral';
    const badge = createBadge(statusLabel, badgeKind);

    const meta = document.createElement('span');
    meta.className = 'vvc-field-helper mono exp-queue-meta';
    if (item.status === 'skipped') {
      meta.textContent = 'Already exists';
    } else if (item.status === 'done' && item.seconds !== null) {
      meta.textContent = `Exported in ${item.seconds.toFixed(1)}s`;
    } else if (item.seconds !== null) {
      meta.textContent = `${item.seconds.toFixed(1)}s`;
    } else {
      meta.textContent = `${item.duration.toFixed(1)}s`;
    }

    const rightCluster = document.createElement('div');
    rightCluster.className = 'exp-queue-right';

    const ov = state.clipCaptionOverrides[item.clipId];
    const hasCaptions = ov ? ov.captions : Boolean(state.settings?.export.captions);
    if (hasCaptions) {
      rightCluster.appendChild(createBadge('Captions', 'accent'));
    }
    if (ov) {
      rightCluster.appendChild(createBadge('Customised', 'warn'));
    }
    rightCluster.append(badge, meta);

    mainRow.append(name, rightCluster);
    row.appendChild(mainRow);

    if (item.status === 'failed' && item.error) {
      row.title = item.error;
      const errRow = document.createElement('div');
      errRow.className = 'exp-queue-err';
      const noteEl = document.createElement('div');
      noteEl.className = 'vvc-field-helper';
      noteEl.textContent = item.error;
      const copyErrBtn = createButton({
        label: 'Copy error',
        variant: 'ghost',
        size: 'sm',
        onClick: () => {
          void client.api().clipboardWrite(item.error ?? '');
          toasts.show('Error copied to clipboard', 'info');
        },
      });
      errRow.append(noteEl, copyErrBtn.el);
      row.appendChild(errRow);
    }

    if (item.status === 'done' && item.path) {
      const targetPath = item.path;
      row.addEventListener('contextmenu', (ev) => {
        ev.preventDefault();
        openContextMenu(ev.clientX, ev.clientY, 'Clip actions', [
          {
            id: 'reveal',
            label: 'Show in Finder / Explorer',
            onSelect: () => void client.api().revealInFolder(targetPath),
          },
          {
            id: 'copy',
            label: 'Copy path',
            onSelect: () => {
              void client.api().clipboardWrite(targetPath);
              toasts.show('Path copied', 'info');
            },
          },
          {
            id: 'trash',
            label: 'Move file to Trash',
            onSelect: () => confirmTrashItem(item, targetPath, toasts),
          },
        ]);
      });
    }

    qList.appendChild(row);
  }

  card.body.appendChild(qList);
  return card.el;
}

/**
 * Replaces only the Export Queue card in-place so per-clip status updates
 * never tear down or refresh the rest of the Export screen.
 */
export function updateQueuePanel(container: HTMLElement, state: AppStoreState, toasts: ToastManager): boolean {
  const existing = container.querySelector<HTMLElement>('#exp-queue-card');
  if (!existing) {
    return false;
  }
  existing.replaceWith(buildQueuePanel(state, toasts));
  return true;
}

function confirmTrashItem(item: ExportQueueItem, targetPath: string, toasts: ToastManager): void {
  const msg = document.createElement('p');
  msg.className = 'vvc-field-helper';
  msg.textContent = `Move "${item.filename}" to the Trash?`;

  const modal = createModal({
    title: 'Move file to Trash',
    body: msg,
    actions: [
      createButton({ label: 'Cancel', variant: 'secondary', onClick: () => modal.close() }).el,
      createButton({
        label: 'Move to Trash',
        variant: 'danger',
        onClick: () => {
          void (async () => {
            await client.api().trashItem(targetPath);
            const nextQ = store.getState().exportQueue.map((q) =>
              q.clipId === item.clipId ? { ...q, status: 'deleted' as const } : q,
            );
            store.update({ exportQueue: nextQ });
            modal.close();
            toasts.show('Moved file to Trash', 'info');
          })();
        },
      }).el,
    ],
  });
  modal.open();
}
