// Thin client for the Balsuraksha (child malnutrition screening) REST API (/api/v1). The same endpoints are documented on the "API" page.
import { API_BASE, DESKTOP } from './config.js';

// same origin: the platform's load balancer sends /malnutrition/ to the Balsuraksha service
const url = p => API_BASE + '/api/v1' + p;

export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

const UNREACHABLE = 'The Balsuraksha analysis server is not reachable right now. Try again later.';

async function parse(r, fallback) {
  const j = await r.json().catch(() => ({}));
  // an error that came from the service has a message; a gateway or proxy page (502, 503, 504, a 500 or 404 without one) does not
  if (!r.ok) throw new ApiError(j.error || (r.status >= 500 || r.status === 404 ? `${UNREACHABLE} (HTTP ${r.status})` : `${fallback} (HTTP ${r.status}).`), r.status);
  return j;
}

export function netMessage(e) {
  return e && (e.name === 'TypeError' || e.message === 'Failed to fetch')
    ? UNREACHABLE : (e && e.message) || String(e);
}

let downloadMode = 'off';
export const getStatus = () => fetch(url('/status'), { cache: 'no-store' }).then(r => parse(r, 'Status failed'))
  .then(j => { downloadMode = (j.downloads && j.downloads.mode) || 'off'; return j; });

/** files: {Front: File, ...}; clinical: object | null */
export async function analyze({ files, clinical }) {
  const fd = new FormData();
  Object.entries(files).forEach(([view, f]) => { if (f) fd.append(view.toLowerCase(), f, f.name); });
  if (clinical) fd.append('clinical', JSON.stringify(clinical));
  const r = await fetch(url('/analyze'), { method: 'POST', body: fd });
  const j = await parse(r, 'Analysis failed');
  countUsage();
  return j;
}

// One screening on the platform's usage counter. Only the service name is sent: no photo, no file name, no result.
function countUsage() {
  try {
    fetch(`${window.location.origin}/session-logger/log`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ service: 'malnutrition' }),
    }).catch(() => {});
  } catch { /* never block the analysis */ }
}

function saveAs(href, name) {
  const a = document.createElement('a');
  a.href = href; a.rel = 'noopener noreferrer'; if (name) a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
}

// Desktop window: the app shows the system's Save dialog. Without a window (browser mode) this is an ordinary download.
async function saveWithDialog(path, fallbackName) {
  const saved = await window.pywebview.api.save(path, fallbackName);
  if (saved && saved.error) throw new ApiError(saved.error, saved.status);
}

/** Downloads leave the private bucket as short-lived signed links when the server offers them (mode auto/only);
 *  otherwise the API streams the file. Photos and clinical values are never part of a download. */
export async function downloadFile(sid, what, fallbackName) {
  if (DESKTOP && window.pywebview) return saveWithDialog(url(`/sessions/${sid}/${what}`), fallbackName);
  if (downloadMode !== 'off') {
    const l = await fetch(url(`/sessions/${sid}/links`), { cache: 'no-store' });
    if (l.ok) { const j = await l.json(); const u = j[what.replace('.', '_')]; if (u) return saveAs(u); }
    else if (downloadMode === 'only') {      // auto: fall back to the API download when links are not available
      const j = await l.json().catch(() => ({}));
      throw new ApiError(j.error || `Download failed (HTTP ${l.status}).`, l.status);
    }
  }
  const r = await fetch(url(`/sessions/${sid}/${what}`), { cache: 'no-store' });
  if (!r.ok) { const j = await r.json().catch(() => ({})); throw new ApiError(j.error || `Download failed (HTTP ${r.status}).`, r.status); }
  const m = /filename="([^"]+)"/.exec(r.headers.get('Content-Disposition') || '');
  const blob = await r.blob();
  const href = URL.createObjectURL(blob);
  saveAs(href, m ? m[1] : fallbackName);
  setTimeout(() => URL.revokeObjectURL(href), 3000);
}
