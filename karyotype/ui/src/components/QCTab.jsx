import React from 'react';
import { MODE_LABEL, STAGES, STAGE_LABEL } from '../constants.js';
import { describeCorrection, humanize, num } from '../utils.js';

export default function QCTab({ R }) {
  const qc = R.qc || {}, st = R.stages || {};
  const names = STAGES.concat(Object.keys(st).filter(k => !STAGES.includes(k))).filter(k => st[k]);
  const cs = (R.corrections || []).slice().reverse();
  return (
    <>
      <section className="card">
        <div className="ch"><h2>Quality control</h2></div>
        <div className="qc">{Object.keys(qc).map(k => {
          const v = qc[k];
          const shown = num(v) ? (Number.isInteger(v) ? v : v.toFixed(3)) : (v == null ? '–' : typeof v === 'object' ? JSON.stringify(v) : String(v));
          return <div key={k}><b>{shown}</b><span>{humanize(k)}</span></div>;
        })}</div>
        <h3 className="sm">Stage modes for this result</h3>
        <div className="tw"><table className="t"><thead><tr><th>Stage</th><th>Mode</th><th>Model</th><th>Note</th></tr></thead><tbody>
          {names.map(k => { const v = st[k]; return (
            <tr key={k}><td>{STAGE_LABEL[k] || k}</td><td><span className={`chip mode-${v.mode}`}>{MODE_LABEL[v.mode] || v.mode}</span></td>
              <td style={{ whiteSpace: 'normal' }}>{v.model || '–'}{v.weights_sha256 && <><br /><small>sha256 {String(v.weights_sha256).slice(0, 12)}…</small></>}</td>
              <td style={{ whiteSpace: 'normal', minWidth: 160 }}><small>{v.note || ''}</small></td></tr>); })}
        </tbody></table></div>
      </section>
      <section className="card">
        <div className="ch"><h2>Limitations</h2></div>
        <ul className="plain">{(R.limitations || []).length ? R.limitations.map((l, i) => <li key={i}>{l}</li>) : <li className="muted">None listed.</li>}</ul>
        <h3 className="sm">Corrections log</h3>
        <ul className="log">{cs.length ? cs.map((c, i) => <li key={i}><span>{describeCorrection(c)}</span><time>{c.at ? new Date(c.at).toLocaleTimeString() : ''}</time></li>)
          : <li className="muted">No corrections yet. Every change you make is listed here and included in the JSON and the Word report.</li>}</ul>
      </section>
    </>
  );
}
