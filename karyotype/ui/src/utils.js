import { QC_LABEL } from './constants.js';

export const num = v => typeof v === 'number' && isFinite(v);
export const fx = (v, d) => (num(v) ? v.toFixed(d) : '–');
export const label = c => (c.classification || {}).label;
export const humanize = k => QC_LABEL[k] || k.replace(/^n_/, '').replace(/_/g, ' ').replace(/^./, m => m.toUpperCase());
export const needsReview = c => !c.deleted && (c.flags || []).length > 0;

export function expectedOk(count, expected) {
  if (typeof expected === 'number') return count === expected;
  const m = /^\s*(\d+)\s*(?:[-–]\s*(\d+))?\s*$/.exec(String(expected == null ? '' : expected));
  if (!m) return true;
  const lo = +m[1], hi = m[2] != null ? +m[2] : lo;
  return count >= lo && count <= hi;
}
export const expectsPair = expected => (typeof expected === 'number' ? expected >= 2 : /^\s*2\s*$/.test(String(expected)));

export function splitKaryotype(k) {      // "46,XY: no numerical deviation ..." -> ["46,XY", "no numerical deviation ..."]
  const s = String(k || '–'), i = s.indexOf(': ');
  return i > 0 ? [s.slice(0, i), s.slice(i + 2)] : [s, ''];
}

export function describeCorrection(c) {
  switch (c.op) {
    case 'relabel': return `Relabel #${c.id} → ${c.value}`;
    case 'pair': return `Pair #${(c.ids || [])[0]} + #${(c.ids || [])[1]}`;
    case 'unpair': return `Unpair #${c.id}`;
    case 'delete': return `Exclude #${c.id} from counts and karyogram`;
    case 'restore': return `Restore #${c.id}`;
    case 'verify': return `Mark #${c.id} as human verified`;
    case 'unverify': return `Remove verification of #${c.id}`;
    default: return JSON.stringify(c);
  }
}
