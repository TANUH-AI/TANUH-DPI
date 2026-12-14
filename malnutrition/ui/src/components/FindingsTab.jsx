import React from 'react';
import { pct } from '../utils.js';
import { ProbBars } from './common.jsx';

export default function FindingsTab({ R }) {
  const p = R.prediction, inp = R.inputs;
  const note = 'The class with the highest probability is shown; every class other than Healthy raises the flag.';
  return (
    <>
      <section className="card">
        <div className="ch"><h2>Screening result</h2><span className="badge cand">screening flag — requires clinical review</span></div>
        <div className="abn-head"><div><div className="lbl">Model output</div>
          <div className="kstr">{p.label}</div>
          <div className="krest">confidence {pct(p.confidence)} · {R.model.name}</div>
          <span className={`badge ${p.flagged ? 'warn' : 'ok'}`}>{p.flagged ? 'flagged: refer for assessment' : 'not flagged by the model'}</span></div>
          <div className="muted" style={{ fontSize: 13 }}>{inp.n_views} of 4 views · clinical inputs: {inp.clinical}</div></div>
        <h3 className="sm">Class probabilities</h3>
        <ProbBars rows={p.probabilities} top={p.class_index} />
        <p className="cap">{note}</p>
        <p className="disc">Research prototype. Not a validated diagnostic device. A flag means "refer for assessment by a qualified clinician", never a diagnosis. A "not flagged" result does not rule out malnutrition.</p>
      </section>
      <div className="flags">{(R.flags || []).map((t, i) => <div key={i} className="flag" role="note">{t}</div>)}</div>
    </>
  );
}
