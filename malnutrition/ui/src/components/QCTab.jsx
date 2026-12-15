import React from 'react';
import { MODE_LABEL, STAGE_LABEL } from '../constants.js';
import { humanize, num } from '../utils.js';

export default function QCTab({ R }) {
  const qc = R.qc || {}, st = R.stages || {};
  return (
    <>
      <section className="card">
        <div className="ch"><h2>Quality control</h2></div>
        <div className="qc">{Object.keys(qc).map(k => {
          const v = qc[k];
          const shown = typeof v === 'boolean' ? (v ? 'yes' : 'no') : num(v) ? (Number.isInteger(v) ? v : v.toFixed(2)) : String(v);
          return <div key={k}><b>{shown}</b><span>{humanize(k)}</span></div>;
        })}</div>
        <h3 className="sm">Model for this result</h3>
        <div className="tw"><table className="t"><thead><tr><th>Model</th><th>Mode</th><th>Architecture</th><th>Note</th></tr></thead><tbody>
          {Object.keys(st).map(k => { const v = st[k]; return (
            <tr key={k}><td>{STAGE_LABEL[k] || k}</td><td><span className={`chip mode-${v.mode}`}>{MODE_LABEL[v.mode] || v.mode}</span></td>
              <td style={{ whiteSpace: 'normal' }}>{v.model || '–'}{v.weights_sha256 && <><br /><small>sha256 {String(v.weights_sha256).slice(0, 12)}…</small></>}</td>
              <td style={{ whiteSpace: 'normal', minWidth: 160 }}><small>{v.note || ''}</small></td></tr>); })}
        </tbody></table></div>
      </section>
      <section className="card">
        <div className="ch"><h2>Limitations</h2></div>
        <ul className="plain">{(R.limitations || []).map((l, i) => <li key={i}>{l}</li>)}</ul>
        <h3 className="sm">Session</h3>
        <ul className="log"><li><span>Created</span><time>{R.created_at}</time></li><li><span>Session id</span><time>{R.session_id}</time></li>
          <li><span>Stored</span><time>server memory only, expires after a while</time></li></ul>
      </section>
    </>
  );
}
