import React from 'react';
import { Conf, ProbBars } from './common.jsx';

/** Left column: the uploaded views (switch) and the per-view result of the selected view. */
export default function ViewPanel({ R, sel, setSel }) {
  const views = R.inputs.views, cur = views.includes(sel) ? sel : views[0];
  const pv = R.per_view.find(v => v.view === cur) || {};
  const classes = R.model.classes;
  const rows = classes.map((label, i) => ({ label, p: (pv.probabilities || [])[i] || 0 }));
  return (
    <>
      <section className="card">
        <div className="ch"><h2>Images</h2>
          <div className="seg" role="tablist" aria-label="Image view">
            {views.map(v => <button key={v} className={cur === v ? 'on' : ''} onClick={() => setSel(v)}>{v}</button>)}
          </div></div>
        <div className="imgstage"><div className="imgbox"><img src={R.images[cur]} alt={`${cur} view`} /></div></div>
        <p className="cap">{cur} view as received (shown at reduced size). Images are not stored; they are discarded with the session.</p>
      </section>
      <section className="card">
        <div className="ch"><h2>Selected view</h2><span className="sub">this view scored alone (same clinical inputs)</span></div>
        <div id="insp">
          <div className="insp-head"><b>{cur}</b><span className="badge info">{pv.label}</span> <Conf p={pv.confidence} /></div>
          <ProbBars rows={rows} top={pv.class_index} />
          <p className="cap">Per-view scores are a consistency check. The reported result comes from all views combined, not from a vote.</p>
        </div>
      </section>
    </>
  );
}
