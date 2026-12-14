import React from 'react';
import { confClass, pct } from '../utils.js';

/** Confidence pill, coloured like the reference "Conf." cells (green >= 0.90, amber >= 0.70, red below). */
export function Conf({ p }) {
  if (typeof p !== 'number') return '–';
  return <span className={`conf ${confClass(p)}`}>{p.toFixed(2)}</span>;
}

/** Horizontal probability bars, one row per class; `top` marks the predicted class. */
export function ProbBars({ rows, top }) {
  return (
    <div className="pbars" role="list">
      {rows.map((r, i) => (
        <div key={r.label} role="listitem" className={`pbar ${i === top ? 'top' : ''}`}>
          <span className="pl">{r.label}</span>
          <span className="pt"><i style={{ width: `${Math.max(0, Math.min(1, r.p)) * 100}%` }} /></span>
          <span className="pv">{pct(r.p)}</span>
        </div>
      ))}
    </div>
  );
}
