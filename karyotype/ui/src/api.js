// Client of the KaryoAI service: submit an image, poll the job, read the result. Same endpoints as the "API" page.
import { API_BASE, DESKTOP } from './config.js';

const POLL_MS = 1500;
const GIVE_UP_MS = 15 * 60 * 1000;
const sleep = ms => new Promise(done => setTimeout(done, ms));

export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

// Sign-in for this service is not set up yet: the web app sends no token and asks the platform for none.
const request = (path, options = {}) => fetch(API_BASE + path, { cache: 'no-store', ...options });

// Whether the server offers signed download links (GET /status); off unless it says so.
let signedLinks = false;

const errorText = (j, fallback, status) => (typeof j.detail === 'string' && j.detail) || j.message || `${fallback} (HTTP ${status}).`;

async function parse(r, fallback) {
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(errorText(j, fallback, r.status), r.status);
  return j;
}

export function netMessage(e) {
  return e && (e.name === 'TypeError' || e.message === 'Failed to fetch')
    ? 'Could not reach the analysis server. Check your connection and try again.' : (e && e.message) || String(e);
}

const UNREACHABLE = 'The KaryoAI analysis server is not reachable right now. Try again later.';

export async function getStatus() {
  const r = await request('/status');
  const j = r.ok ? await r.json().catch(() => null) : null;
  if (!j || typeof j !== 'object') throw new ApiError(r.ok ? UNREACHABLE : `${UNREACHABLE} (HTTP ${r.status})`, r.status);
  signedLinks = j.signed_links === true;
  return j;
}

export async function analyze(file, onPhase = () => {}) {
  const fd = new FormData();
  fd.append('file', file, file.name);
  const { job_id: id } = await parse(await request('/jobs', { method: 'POST', body: fd }), 'Upload failed');
  const started = Date.now();
  let misses = 0;
  for (;;) {
    await sleep(POLL_MS);
    let job;
    try {
      job = await parse(await request(`/jobs/${id}`), 'Status failed');
      misses = 0;
    } catch (e) {                       // a restarting server or a rate limit is worth waiting out
      if (e.status && e.status < 500 && e.status !== 429) throw e;
      if (++misses > 20) throw e;
      continue;
    }
    onPhase(job.status);
    if (job.status === 'complete') { countUsage(); break; }
    if (job.status === 'error') throw new ApiError(job.message || 'The analysis failed.', job.http_status);
    if (Date.now() - started > GIVE_UP_MS) throw new ApiError('The analysis is taking too long. The service may be busy; try again later.', 504);
  }
  return parse(await request(`/jobs/${id}/results?include_images=true`), 'Could not read the result');
}

export async function applyCorrections(id, ops) {
  const r = await request(`/jobs/${id}/corrections?include_images=true`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ corrections: ops }) });
  return parse(r, 'Correction failed');
}

// One processed image on the platform's usage counter. Only the service name is sent: no file name, no image.
function countUsage() {
  try {
    fetch(`${window.location.origin}/session-logger/log`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ service: 'karyotype' }),
    }).catch(() => {});
  } catch { /* never block the analysis */ }
}

// Desktop window: the app shows the system's Save dialog. Without a window (browser mode) this is an ordinary download.
async function saveWithDialog(path, fallbackName) {
  const saved = await window.pywebview.api.save(path, fallbackName);
  if (saved && saved.error) throw new ApiError(saved.error, saved.status);
}

// Downloads are streamed by the API (/files). Only when the server says it offers signed links is a short-lived signed
// URL to the private bucket tried first; if signing fails, the file is streamed by the API instead.
export async function downloadFile(id, what, fallbackName) {
  if (DESKTOP && window.pywebview) return saveWithDialog(`${API_BASE}/jobs/${id}/files/${what}`, fallbackName);
  if (signedLinks) {
    const link = await request(`/jobs/${id}/links/${what}`);
    if (link.ok) {
      const { url } = await link.json();
      const a = document.createElement('a');
      a.href = url; a.rel = 'noopener noreferrer';
      document.body.appendChild(a); a.click(); a.remove();
      return;
    }
    if (link.status !== 503 && link.status !== 404) {
      const j = await link.json().catch(() => ({}));
      throw new ApiError(errorText(j, 'Download failed', link.status), link.status);
    }
  }
  const r = await request(`/jobs/${id}/files/${what}`);
  if (!r.ok) { const j = await r.json().catch(() => ({})); throw new ApiError(errorText(j, 'Download failed', r.status), r.status); }
  const m = /filename="([^"]+)"/.exec(r.headers.get('Content-Disposition') || '');
  const blob = await r.blob();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob); a.download = m ? m[1] : fallbackName;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
}
