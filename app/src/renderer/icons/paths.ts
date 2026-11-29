export type IconName =
  | 'source'
  | 'analyze'
  | 'review'
  | 'export'
  | 'play'
  | 'pause'
  | 'step-back'
  | 'step-forward'
  | 'loop'
  | 'volume'
  | 'folder'
  | 'folder-open'
  | 'file-video'
  | 'check'
  | 'check-circle'
  | 'x'
  | 'x-circle'
  | 'lock'
  | 'unlock'
  | 'alert-triangle'
  | 'info'
  | 'gear'
  | 'sliders'
  | 'crop'
  | 'aspect-916'
  | 'aspect-45'
  | 'aspect-11'
  | 'aspect-169'
  | 'captions'
  | 'face-track'
  | 'bolt'
  | 'cpu'
  | 'gpu'
  | 'refresh'
  | 'trash'
  | 'copy'
  | 'search'
  | 'command'
  | 'chevrons'
  | 'chevron-down'
  | 'chevron-right'
  | 'plus'
  | 'minus'
  | 'drag-handle'
  | 'eye'
  | 'terminal'
  | 'external-link'
  | 'clock'
  | 'waveform'
  | 'sparkle'
  | 'scissors'
  | 'safe-zone'
  | 'grid-thirds'
  | 'state-lock'
  | 'state-ready'
  | 'state-active'
  | 'state-done'
  | 'link'
  | 'download'
  | 'clipboard-paste'
  | 'globe'
  | 'cloud-download'
  | 'history'
  | 'film-play'
  | 'hdr'
  | 'audio-wave'
  | 'shield-check'
  | 'format-compat-mov'
  | 'format-prores'
  | 'format-stream-copy'
  | 'format-original-mkv'
  | 'resolution-hd'
  | 'pipeline-info';

export const ICON_PATHS: Record<IconName, string> = {
  source: '<rect x="3" y="5" width="13" height="14" rx="2"/><path d="M16 9l5-3v12l-5-3z"/>',
  analyze: '<path d="M12 3l1.8 4.2L18 9l-4.2 1.8L12 15l-1.8-4.2L6 9l4.2-1.8z"/><path d="M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9z"/><path d="M5 16l.7 1.3L7 18l-1.3.7L5 20l-.7-1.3L3 18l1.3-.7z"/>',
  review: '<circle cx="6" cy="7" r="2.5"/><circle cx="6" cy="17" r="2.5"/><path d="M8.2 8.2L20 19"/><path d="M8.2 15.8L20 5"/>',
  export: '<path d="M12 15V4"/><path d="M8 8l4-4 4 4"/><path d="M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
  play: '<polygon points="7 5 19 12 7 19 7 5"/>',
  pause: '<rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/>',
  'step-back': '<path d="M6 5v14"/><polygon points="18 5 9 12 18 19 18 5"/>',
  'step-forward': '<polygon points="6 5 15 12 6 19 6 5"/><path d="M18 5v14"/>',
  loop: '<path d="M17 4l3 3-3 3"/><path d="M4 11V9a2 2 0 0 1 2-2h14"/><path d="M7 20l-3-3 3-3"/><path d="M20 13v2a2 2 0 0 1-2 2H4"/>',
  volume: '<polygon points="11 5 6 9 3 9 3 15 6 15 11 19 11 5"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M18.5 6a8.5 8.5 0 0 1 0 12"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  'folder-open': '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v2"/><path d="M3 11h15.5a1.5 1.5 0 0 1 1.45 1.88l-1.3 5A2 2 0 0 1 16.7 19H5a2 2 0 0 1-2-2z"/>',
  'file-video': '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/><polygon points="10 12 15 15 10 18 10 12"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  'check-circle': '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.5 2.5 4.5-5"/>',
  x: '<path d="M6 6l12 12"/><path d="M18 6L6 18"/>',
  'x-circle': '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6"/><path d="M15 9l-6 6"/>',
  lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  unlock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 7.5-2"/>',
  'alert-triangle': '<path d="M10.3 4.3L2.6 17.5A2 2 0 0 0 4.3 20.5h15.4a2 2 0 0 0 1.7-3L13.7 4.3a2 2 0 0 0-3.4 0z"/><path d="M12 9.5v4"/><circle cx="12" cy="16.5" r=".5"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11.5v5"/><circle cx="12" cy="8.2" r=".5"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3h.1a1.6 1.6 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8v.1a1.6 1.6 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1z"/>',
  sliders: '<path d="M4 7h16"/><path d="M4 12h16"/><path d="M4 17h16"/><circle cx="8" cy="7" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="10" cy="17" r="2"/>',
  crop: '<path d="M6 3v12a2 2 0 0 0 2 2h12"/><path d="M3 6h12a2 2 0 0 1 2 2v12"/>',
  'aspect-916': '<rect x="7.5" y="3" width="9" height="18" rx="1.5"/>',
  'aspect-45': '<rect x="6" y="4" width="12" height="16" rx="1.5"/>',
  'aspect-11': '<rect x="4" y="4" width="16" height="16" rx="1.5"/>',
  'aspect-169': '<rect x="3" y="6.5" width="18" height="11" rx="1.5"/>',
  captions: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 11h4"/><path d="M13 11h4"/><path d="M7 15h6"/><path d="M15 15h2"/>',
  'face-track': '<path d="M4 8V5a1 1 0 0 1 1-1h3"/><path d="M16 4h3a1 1 0 0 1 1 1v3"/><path d="M20 16v3a1 1 0 0 1-1 1h-3"/><path d="M8 20H5a1 1 0 0 1-1-1v-3"/><circle cx="12" cy="10" r="2.5"/><path d="M8.5 16.5a4 4 0 0 1 7 0"/>',
  bolt: '<polygon points="13 3 5 14 11.5 14 10.5 21 19 10 12.5 10 13 3"/>',
  cpu: '<rect x="7" y="7" width="10" height="10" rx="1.5"/><path d="M9 4v3"/><path d="M15 4v3"/><path d="M9 17v3"/><path d="M15 17v3"/><path d="M4 9h3"/><path d="M4 15h3"/><path d="M17 9h3"/><path d="M17 15h3"/>',
  gpu: '<rect x="3" y="6" width="18" height="11" rx="2"/><circle cx="9.5" cy="11.5" r="2.5"/><path d="M15 9.5h3"/><path d="M15 13.5h3"/><path d="M7 17v2"/><path d="M12 17v2"/>',
  refresh: '<path d="M20 11a8 8 0 0 0-14.5-4.5L4 8"/><path d="M4 4v4h4"/><path d="M4 13a8 8 0 0 0 14.5 4.5L20 16"/><path d="M20 20v-4h-4"/>',
  trash: '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13a1.5 1.5 0 0 0 1.5 1.5h7A1.5 1.5 0 0 0 17 20l1-13"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
  command: '<path d="M18 3a3 3 0 0 0-3 3v12a3 3 0 0 0 3 3 3 3 0 0 0 3-3 3 3 0 0 0-3-3H6a3 3 0 0 0-3 3 3 3 0 0 0 3 3 3 3 0 0 0 3-3V6a3 3 0 0 0-3-3 3 3 0 0 0-3 3 3 3 0 0 0 3 3h12a3 3 0 0 0 3-3 3 3 0 0 0-3-3z"/>',
  chevrons: '<path d="M8 9l4-4 4 4"/><path d="M8 15l4 4 4-4"/>',
  'chevron-down': '<path d="M6 9l6 6 6-6"/>',
  'chevron-right': '<path d="M9 6l6 6-6 6"/>',
  plus: '<path d="M12 5v14"/><path d="M5 12h14"/>',
  minus: '<path d="M5 12h14"/>',
  'drag-handle': '<circle cx="9" cy="6" r="1"/><circle cx="15" cy="6" r="1"/><circle cx="9" cy="12" r="1"/><circle cx="15" cy="12" r="1"/><circle cx="9" cy="18" r="1"/><circle cx="15" cy="18" r="1"/>',
  eye: '<path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6-10-6-10-6z"/><circle cx="12" cy="12" r="2.5"/>',
  terminal: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3.5 3L7 15"/><path d="M12.5 15h4.5"/>',
  'external-link': '<path d="M15 4h5v5"/><path d="M10 14L20 4"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
  waveform: '<path d="M4 12v-2"/><path d="M8 12V7"/><path d="M12 12V4"/><path d="M16 12V8"/><path d="M20 12v-3"/><path d="M4 12v2"/><path d="M8 12v5"/><path d="M12 12v8"/><path d="M16 12v4"/><path d="M20 12v3"/>',
  sparkle: '<path d="M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2z"/>',
  scissors: '<circle cx="6" cy="7" r="2.5"/><circle cx="6" cy="17" r="2.5"/><path d="M8.2 8.2L20 19"/><path d="M8.2 15.8L20 5"/>',
  'safe-zone': '<rect x="4" y="3" width="16" height="18" rx="2" stroke-dasharray="2 2"/><rect x="7" y="7" width="10" height="10" rx="1"/>',
  'grid-thirds': '<rect x="3" y="3" width="18" height="18" rx="1.5"/><path d="M9 3v18"/><path d="M15 3v18"/><path d="M3 9h18"/><path d="M3 15h18"/>',
  'state-lock': '<rect x="6" y="11" width="12" height="8" rx="2"/><path d="M9 11V8.5a3 3 0 0 1 6 0V11"/>',
  'state-ready': '<circle cx="12" cy="12" r="7.5"/>',
  'state-active': '<circle cx="12" cy="12" r="7.5"/><circle cx="12" cy="12" r="3" fill="currentColor" stroke="none"/>',
  'state-done': '<circle cx="12" cy="12" r="8"/><path class="vvc-check-draw" d="M8.5 12.2l2.4 2.4 4.8-5"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  download: '<path d="M12 4v11"/><path d="M7.5 11.5L12 16l4.5-4.5"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/>',
  'clipboard-paste': '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V3h6v1"/><path d="M9 12h6"/><path d="M9 16h4"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a13 13 0 0 1 0 18"/><path d="M12 3a13 13 0 0 0 0 18"/>',
  'cloud-download': '<path d="M7 18a4.5 4.5 0 0 1-.5-8.97A6 6 0 0 1 18 10.5a3.5 3.5 0 0 1 .5 6.96"/><path d="M12 12v8"/><path d="M9 17l3 3 3-3"/>',
  history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3.5 2"/>',
  'film-play': '<rect x="3" y="5" width="18" height="14" rx="2"/><polygon points="10 9 16 12 10 15 10 9"/>',
  hdr: '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 9v6"/><path d="M10.5 9v6"/><path d="M7 12h3.5"/><path d="M14 9v6h1.5a2 2 0 0 0 0-4H14"/>',
  'audio-wave': '<path d="M4 12v-2"/><path d="M8 12V7"/><path d="M12 12V5"/><path d="M16 12V8"/><path d="M20 12v-3"/><path d="M4 12v2"/><path d="M8 12v5"/><path d="M12 12v7"/><path d="M16 12v4"/><path d="M20 12v3"/>',
  'shield-check': '<path d="M12 3l7 3v5c0 4.5-3 8.2-7 10-4-1.8-7-5.5-7-10V6l7-3z"/><path d="M9 12l2 2 4-4"/>',
  'format-compat-mov': '<rect x="3" y="4" width="18" height="16" rx="2.5" fill="currentColor" fill-opacity="0.12"/><polygon points="9.5 8.5 15.5 12 9.5 15.5 9.5 8.5" fill="currentColor" stroke="none"/>',
  'format-prores': '<rect x="3" y="4" width="18" height="16" rx="2.5" fill="currentColor" fill-opacity="0.12"/><path d="M3 8.5h18"/><path d="M7.5 4l-1.5 4.5"/><path d="M12.5 4l-1.5 4.5"/><path d="M17.5 4l-1.5 4.5"/><path d="M7.5 13v3.5"/><path d="M10.5 11.5v5"/><path d="M13.5 12.5v4"/><path d="M16.5 13.5v3"/>',
  'format-stream-copy': '<rect x="3" y="4" width="12" height="12" rx="2" fill="currentColor" fill-opacity="0.12"/><path d="M9 16v2a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2v-8a2 2 0 0 0-2-2h-2"/><path d="M7 10h4.5"/><path d="M9.5 8l2 2-2 2"/>',
  'format-original-mkv': '<rect x="3" y="4.5" width="18" height="15" rx="2.5" fill="currentColor" fill-opacity="0.12"/><path d="M13 7.5l-3.5 4.5h3L11 16.5l4-5h-3l1-4z" fill="currentColor" stroke="none"/>',
  'resolution-hd': '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 9.5v5"/><path d="M10.5 9.5v5"/><path d="M7 12h3.5"/><path d="M14 9.5v5h1.5a2 2 0 0 0 0-5H14z"/>',
  'pipeline-info': '<circle cx="6" cy="12" r="2.5"/><circle cx="18" cy="12" r="2.5"/><path d="M8.5 12h7"/><path d="M13.5 9.5L16 12l-2.5 2.5"/>',
};

export function iconMarkup(name: IconName, size = 18): string {
  return `<svg class="vvc-icon" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON_PATHS[name]}</svg>`;
}
