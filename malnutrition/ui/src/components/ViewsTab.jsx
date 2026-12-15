import React from 'react';
import { pct } from '../utils.js';
import { Conf } from './common.jsx';

export default function ViewsTab({ R, sel, setSel }) {
  const classes = R.model.classes, top = R.prediction.class_index;
  return (
    <section className="card">
      <div className="ch"><h2>Per-view results</h2><span className="sub">click a row to show that view</span></div>
      <div className="tw"><table className="t">
        <thead><tr><th className="s0">#</th><th className="s1">View</th><th>Label</th><th>Conf.</th>
          {classes.map(c => <th key={c} className="num">{c}</th>)}<th>vs combined</th></tr></thead>
        <tbody>{R.per_view.map((v, i) => (
          <tr key={v.view} className={sel === v.view ? 'sel' : ''} onClick={() => setSel(v.view)}>
            <td className="s0">{i + 1}</td><td className="s1"><b>{v.view}</b></td><td>{v.label}</td><td><Conf p={v.confidence} /></td>
            {v.probabilities.map((p, j) => <td key={j} className="num">{pct(p)}</td>)}
            <td><span className={`badge ${v.class_index === top ? 'ok' : 'warn'}`}>{v.class_index === top ? 'agrees' : 'differs'}</span></td></tr>))}</tbody>
      </table></div>
      <details className="legend">
        <summary>Legend</summary>
        <div><b>Conf.</b> probability of the predicted class: green &ge; 0.90, amber &ge; 0.70, red below.</div>
        <div><b>vs combined</b> compares the view's label with the final result. Disagreement between views is a reason to retake photos or review manually.</div>
      </details>
    </section>
  );
}
