import React from 'react';
import { CEN_NOTE, MASK_SRC } from '../constants.js';
import { fx, num } from '../utils.js';

export function Conf({ cl }) {
  if (!cl) return '–';
  if (cl.source === 'manual') return <span className="conf man" title="Class set by a reviewer">manual</span>;
  const p = cl.confidence;
  if (!num(p)) return <span className="muted" title="No model probability (heuristic or demo stage)">–</span>;
  return <span className={`conf ${p >= 0.9 ? 'hi' : p >= 0.7 ? 'mid' : 'lo'}`}>{p.toFixed(2)}</span>;
}

export function CenBadge({ cen }) {
  const s = (cen && cen.status) || 'unmeasurable';
  const k = s === 'estimated' ? 'info' : s === 'uncertain' ? 'warn' : 'bad';
  const tip = s === 'estimated' ? CEN_NOTE : s === 'uncertain' ? 'uncertain estimate; ' + CEN_NOTE : 'could not be measured';
  return <span className={`badge ${k}`} title={tip}>{s}</span>;
}

export function MaskCell({ m }) {
  if (!m) return <span className="muted">none</span>;
  const src = MASK_SRC[m.source] || [m.source || '?', m.source || 'unknown source'];
  const k = m.status === 'ok' ? 'ok' : m.status === 'low_quality' ? 'warn' : 'bad';
  const why = (m.reject_reasons || []).length ? ': ' + m.reject_reasons.join('; ') : '';
  return (<>
    <span title={src[1]}>{src[0]}</span>{' '}
    <span className={`badge ${k}`} title={(m.status || '') + why}>{(m.status || '?').replace('_', ' ')}</span>
    {num(m.quality_score) && <> <small>{m.quality_score.toFixed(2)}</small></>}
  </>);
}

export function PairCell({ p }) {
  if (!p) return '–';
  if (p.pair_id) {
    return (<>{p.pair_id} <span className={`badge ${p.status === 'confident' ? 'ok' : 'warn'}`}>{p.status}</span>
      {p.partner_id != null && <> <small>with #{p.partner_id}</small></>}</>);
  }
  return <span className={`badge ${p.role === 'extra' ? 'bad' : 'warn'}`}>{p.role || p.status || 'unpaired'}</span>;
}

/** Clickable id chip "#12". */
export function Chip({ id, sel, onPick, extra }) {
  return (
    <button type="button" className={`idchip ${extra || ''} ${sel === id ? 'sel' : ''}`} onClick={() => onPick(id)}
      title={`Select chromosome #${id}`}>#{id}</button>
  );
}

/** Text with "#12" references turned into chips for ids that exist. */
export function LinkIds({ text, ids, sel, onPick }) {
  const parts = String(text == null ? '' : text).split(/(#\d{1,4}\b)/);
  return parts.map((s, i) => {
    const m = /^#(\d{1,4})$/.exec(s);
    return m && ids.has(+m[1]) ? <Chip key={i} id={+m[1]} sel={sel} onPick={onPick} /> : <React.Fragment key={i}>{s}</React.Fragment>;
  });
}

export const TopK = ({ top3 }) => {
  const t = top3 || [];
  if (!t.length) return '–';
  return t.map((x, i) => <React.Fragment key={i}>{i ? ' · ' : ''}{x[0]} <small>{fx(x[1], 2)}</small></React.Fragment>);
};
