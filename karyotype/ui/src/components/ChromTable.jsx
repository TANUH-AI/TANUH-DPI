import React, { useEffect, useRef, useState } from 'react';
import { CEN_NOTE, CLASSES } from '../constants.js';
import { fx, needsReview } from '../utils.js';
import { CenBadge, Conf, MaskCell, PairCell, TopK } from './common.jsx';

export default function ChromTable({ R, sel, onSelect, correct, visible, toast }) {
  const [filter, setFilter] = useState('all');
  const wrap = useRef(null);
  const rows = R.chromosomes.filter(c => filter === 'all' || (filter === 'review' && needsReview(c)) ||
    (filter === 'unverified' && !c.deleted && !(c.provenance || {}).human_verified) || (filter === 'excluded' && c.deleted));

  useEffect(() => {   // keep the selected row in view (only while this tab is visible)
    const w = wrap.current;
    if (!visible || !w || !w.clientHeight || sel == null) return;
    const tr = w.querySelector(`tr[data-id="${sel}"]`);
    if (!tr) return;
    if (tr.offsetTop - 30 < w.scrollTop || tr.offsetTop + tr.offsetHeight > w.scrollTop + w.clientHeight) w.scrollTop = Math.max(0, tr.offsetTop - w.clientHeight / 3);
  }, [sel, visible]);

  const verifyShown = () => {
    const ops = rows.filter(c => !c.deleted && !(c.provenance || {}).human_verified).map(c => ({ op: 'verify', id: c.id }));
    if (!ops.length) return toast('Every included row in this view is already verified.');
    correct(ops);
  };

  return (
    <section className="card">
      <div className="ch"><h2>Chromosome table</h2>
        <div className="tools">
          <label>Show <select value={filter} onChange={e => setFilter(e.target.value)}>
            <option value="all">all</option><option value="review">needs review (flagged)</option>
            <option value="unverified">not yet verified</option><option value="excluded">excluded</option></select></label>
          <span className="muted">{rows.length} of {R.chromosomes.length} shown</span>
          <button className="mini" onClick={verifyShown} title="Mark every included row in the current view as human verified">Verify shown rows</button>
        </div></div>
      <div className="tw" ref={wrap}>
        <table className="t"><thead><tr>
          <th className="s0">#</th><th className="s1">Class</th><th>Conf.</th><th>Top-3 (model)</th>
          <th className="num">Length px</th><th className="num" title="Relative length: % of the haploid autosomal length">Rel. length %</th><th className="num">CI</th><th>Morphology</th>
          <th>Centromere</th><th>Mask (source, quality)</th><th>Pair</th><th>Flags</th><th>Verified</th><th>Exclude / restore</th>
        </tr></thead>
          <tbody>
            {rows.length ? rows.map(c => {
              const cl = c.classification || {}, mo = c.morphology || {}, cen = mo.centromere || {}, pv = c.provenance || {};
              return (
                <tr key={c.id} data-id={c.id} tabIndex={0} className={`${sel === c.id ? 'sel' : ''} ${c.deleted ? 'del' : ''}`}
                  onClick={e => { if (!e.target.closest('select,input,button,a')) onSelect(c.id); }}
                  onKeyDown={e => { if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); onSelect(c.id); } }}>
                  <td className="s0">{c.id}</td>
                  <td className="s1"><select value={cl.label} disabled={c.deleted} aria-label={`Class of chromosome ${c.id}`}
                    onChange={e => correct([{ op: 'relabel', id: c.id, value: e.target.value }])}>{CLASSES.map(k => <option key={k}>{k}</option>)}</select></td>
                  <td><Conf cl={cl} />{cl.source === 'manual' && cl.model_label && cl.model_label !== cl.label && <> <small title="Label predicted by the model before the manual relabel">model: {cl.model_label}</small></>}</td>
                  <td className="top3"><TopK top3={cl.top3} /></td>
                  <td className="num">{fx(mo.length_px, 1)}</td><td className="num">{fx(mo.relative_length, 2)}</td>
                  <td className="num" title={CEN_NOTE}>{fx(cen.centromeric_index, 2)}</td>
                  <td>{cen.morph_class || '–'}</td><td><CenBadge cen={cen} /></td><td><MaskCell m={c.mask} /></td><td><PairCell p={c.pair} /></td>
                  <td className="fl">{(c.flags || []).length ? c.flags.map((f, i) => <span key={i}>{f}</span>) : <small>–</small>}</td>
                  <td style={{ textAlign: 'center' }}><input type="checkbox" checked={!!pv.human_verified} aria-label={`Chromosome ${c.id} human verified`}
                    onChange={e => correct([{ op: e.target.checked ? 'verify' : 'unverify', id: c.id }])} /></td>
                  <td>{c.deleted ? <button className="mini" onClick={() => correct([{ op: 'restore', id: c.id }])}>Restore</button>
                    : <button className="mini danger" onClick={() => correct([{ op: 'delete', id: c.id }])} title="Exclude from counts, pairing and karyogram (debris / not a chromosome). Reversible.">Exclude</button>}</td>
                </tr>);
            }) : <tr><td colSpan="14" className="empty">No chromosomes match this filter.</td></tr>}
          </tbody></table>
      </div>
      <details className="legend"><summary>Legend</summary>
        <div><b>Conf.</b> model probability of the predicted class: green ≥ 0.90, amber ≥ 0.70, red below; <i>manual</i> = class set by a reviewer.</div>
        <div><b>Masks:</b> AI-generated instance mask (pseudo-label model), or box-constrained threshold mask (not instance segmentation).</div>
        <div><b>Centromere, CI, morphology:</b> estimated, not validated against expert ground truth. CI = centromeric index (short arm / total length).</div>
        <div><b>Exclude</b> removes debris or non-chromosome objects from counts, pairing and the karyogram; <b>Restore</b> undoes it.</div>
      </details>
    </section>
  );
}
