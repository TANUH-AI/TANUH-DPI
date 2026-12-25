import React from 'react';
import { CLIN } from '../constants.js';

export default function ClinicalTab({ R }) {
  const c = R.inputs.clinical_values, mode = R.inputs.clinical, src = R.inputs.clinical_sources || {};
  return (
    <section className="card">
      <div className="ch"><h2>Clinical inputs</h2><span className={`badge ${mode === 'provided' ? 'info' : 'warn'}`}>{mode === 'provided' ? 'provided' : 'not provided (zeros)'}</span></div>
      {c ? (
        <div className="tw"><table className="t"><thead><tr><th>Input</th><th className="num">Value</th><th>Unit</th><th>Source</th></tr></thead>
          <tbody>{CLIN.map(([k, l, u]) => <tr key={k}><td>{l}</td><td className="num">{c[k]}</td><td className="muted">{u}</td><td className={src[k] === 'entered' ? '' : 'muted'}>{src[k] || ''}</td></tr>)}</tbody></table></div>
      ) : (
        <p className="muted">No clinical measurements were supplied, so the model received zeros for all 13 inputs (the average of its training data). The model depends heavily on these inputs, so an image-only result is weak. Provide the measurements on the upload form to use the full model.</p>
      )}
    </section>
  );
}
