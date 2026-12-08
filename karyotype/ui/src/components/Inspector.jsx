import React, { useEffect, useRef, useState } from 'react';
import { CEN_NOTE, CLASSES, MASK_SRC } from '../constants.js';
import { fx, label, num } from '../utils.js';
import { CenBadge, Conf, MaskCell, PairCell, TopK } from './common.jsx';

function line(arr) {
  const n = arr.length, lo = Math.min(...arr), hi = Math.max(...arr), rng = (hi - lo) || 1;
  return arr.map((v, i) => `${(i / (n - 1) * 100).toFixed(2)},${(40 - (v - lo) / rng * 34).toFixed(2)}`).join(' ');
}

function Band({ bp, t, wp }) {
  if (!Array.isArray(bp) || bp.length < 2) return null;
  const hasW = Array.isArray(wp) && wp.length > 1;
  return (
    <div className="band">
      <svg viewBox="0 0 100 46" preserveAspectRatio="none" role="img" aria-label="Band profile">
        {num(t) && <line x1={(t * 100).toFixed(2)} x2={(t * 100).toFixed(2)} y1="0" y2="46" stroke="#f59e0b" strokeWidth="1.2" vectorEffect="non-scaling-stroke" />}
        {hasW && <polyline points={line(wp)} fill="none" stroke="#94a3b8" strokeWidth="1.2" strokeDasharray="3 2" vectorEffect="non-scaling-stroke" />}
        <polyline points={line(bp)} fill="none" stroke="#2f7f86" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
      </svg>
      <small>Along the centreline, p-ter (left) to q-ter (right): band profile (teal){hasW ? ', width profile (grey dashed)' : ''}. Orange line: estimated centromere (not validated).</small>
    </div>
  );
}

function Crop({ c, R, imgRef, imgTick }) {
  const ref = useRef(null);
  useEffect(() => {
    const cv = ref.current, img = imgRef.current;
    if (!cv || !img || !img.complete || !img.naturalWidth || !Array.isArray(c.box)) return;
    const W = (R.image && R.image.width) || img.naturalWidth, H = (R.image && R.image.height) || img.naturalHeight;
    const kx = img.naturalWidth / W, ky = img.naturalHeight / H;
    const bw = c.box[2] - c.box[0], bh = c.box[3] - c.box[1], pad = 0.25 * Math.max(bw, bh);
    const x0 = Math.max(0, c.box[0] - pad), y0 = Math.max(0, c.box[1] - pad);
    const x1 = Math.min(W, c.box[2] + pad), y1 = Math.min(H, c.box[3] + pad);
    const s = Math.min(120 / (x1 - x0), 160 / (y1 - y0), 6);
    const dw = Math.max(1, Math.round((x1 - x0) * s)), dh = Math.max(1, Math.round((y1 - y0) * s));
    const dpr = window.devicePixelRatio || 1;
    cv.width = dw * dpr; cv.height = dh * dpr; cv.style.width = dw + 'px'; cv.style.height = dh + 'px';
    const g = cv.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.imageSmoothingEnabled = s < 2;
    g.drawImage(img, x0 * kx, y0 * ky, (x1 - x0) * kx, (y1 - y0) * ky, 0, 0, dw, dh);
    const mo = c.morphology || {}, cen = mo.centromere || {};
    const P = pt => [(pt[0] - x0) * s, (pt[1] - y0) * s];
    if (Array.isArray(mo.centreline) && mo.centreline.length > 1) {
      g.strokeStyle = 'rgba(47,127,134,.9)'; g.lineWidth = 1.2; g.setLineDash([3, 2]); g.beginPath();
      mo.centreline.forEach((pt, i) => { const [x, y] = P(pt); if (i) g.lineTo(x, y); else g.moveTo(x, y); });
      g.stroke(); g.setLineDash([]);
    }
    if (Array.isArray(cen.position)) {
      const [x, y] = P(cen.position), r = Math.max(6, ((mo.width_mean_px || 10) * s) * 0.8);
      g.strokeStyle = '#f59e0b'; g.lineWidth = 2; g.beginPath(); g.moveTo(x - r, y); g.lineTo(x + r, y); g.stroke();
    }
  }, [c, R, imgRef, imgTick]);
  return <canvas ref={ref} className="crop" width="120" height="160" aria-label={`Crop of chromosome ${c.id}`} />;
}

export default function Inspector({ R, sel, correct, imgRef, imgTick }) {
  const c = sel != null ? R.chromosomes.find(x => x.id === sel) : null;
  const [other, setOther] = useState('');
  const active = R.chromosomes.filter(x => !x.deleted);
  const same = c ? active.filter(o => o.id !== c.id && label(o) === label(c)) : [];
  useEffect(() => { setOther(same.length ? String(same[0].id) : ''); }, [sel, R]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!c) {
    return <p className="muted" style={{ margin: 0 }}>Nothing selected. Click a table row, a box in the image, an id chip in the pairs, karyogram or abnormality panels.</p>;
  }
  const cl = c.classification || {}, mo = c.morphology || {}, cen = mo.centromere || {}, m = c.mask || null, p = c.pair || {}, pv = c.provenance || {};
  const src = m ? (MASK_SRC[m.source] || [m.source, m.source]) : null;
  const pairRec = p.pair_id ? (R.pairs || []).find(x => x.pair_id === p.pair_id) : null;
  const kv = [
    ['Class', <>{cl.label} <Conf cl={cl} /> <small>{cl.source === 'manual' ? 'set by reviewer' + (cl.model_label ? '; model said ' + cl.model_label : '') : 'source: ' + (cl.source || '?')}</small></>],
    ['Top-3 (model)', <TopK top3={cl.top3} />],
    ['Detection conf.', fx(c.det_conf, 2)],
    ['Length', <>{fx(mo.length_px, 1)} px{num(mo.relative_length) && <> <small>(relative length {mo.relative_length.toFixed(2)} %)</small></>}</>],
    ['Centromere', <><CenBadge cen={cen} /> CI {fx(cen.centromeric_index, 2)} · arm ratio {fx(cen.arm_ratio, 2)} · {cen.morph_class || '–'}<br />
      <small>{CEN_NOTE}{cen.method ? '; method: ' + cen.method : ''}{num(cen.confidence) ? '; confidence ' + cen.confidence.toFixed(2) : ''}</small></>],
    ['Mask', m ? <><MaskCell m={m} /><br /><small>{src[1]}; area {m.area_px} px{(m.reject_reasons || []).length ? '; reasons: ' + m.reject_reasons.join('; ') : ''}</small></> : 'none'],
    ['Pair', <><PairCell p={p} />{pairRec && <> <small>score {fx(pairRec.score, 2)}</small></>}</>],
    ['Flags', (c.flags || []).join('; ') || '–'],
    ['Provenance', <>{pv.ai_generated ? 'AI-generated' : 'manual'}{pv.human_verified && <> · <span className="badge ok">human verified</span></>}{(pv.edited_fields || []).length > 0 && ' · edited: ' + pv.edited_fields.join(', ')}</>],
  ];
  return (
    <>
      <div className="insp-head"><b>#{c.id}</b><span className="badge info">class {cl.label}</span>
        {c.deleted && <span className="badge bad">excluded from counts</span>}{pv.human_verified && <span className="badge ok">verified</span>}</div>
      <div className="insp-acts">
        <label>Class <select value={cl.label} disabled={c.deleted} onChange={e => correct([{ op: 'relabel', id: c.id, value: e.target.value }])}>
          {CLASSES.map(k => <option key={k}>{k}</option>)}</select></label>
        <button className="mini" onClick={() => correct([{ op: pv.human_verified ? 'unverify' : 'verify', id: c.id }])}>{pv.human_verified ? 'Unverify' : 'Mark verified'}</button>
        {c.deleted ? <button className="mini" onClick={() => correct([{ op: 'restore', id: c.id }])}>Restore</button>
          : <button className="mini danger" onClick={() => correct([{ op: 'delete', id: c.id }])}>Exclude</button>}
        {p.pair_id && <button className="mini" onClick={() => correct([{ op: 'unpair', id: c.id }])}>Unpair</button>}
        {!c.deleted && same.length > 0 && <span>Pair with <select value={other} onChange={e => setOther(e.target.value)} aria-label="Pair with">
          {same.map(o => <option key={o.id} value={o.id}>#{o.id} ({(o.pair || {}).pair_id || (o.pair || {}).role || ''})</option>)}</select>
          <button className="mini" onClick={() => other && correct([{ op: 'pair', ids: [c.id, +other] }])}>Pair</button></span>}
      </div>
      <div className="insp-body"><Crop c={c} R={R} imgRef={imgRef} imgTick={imgTick} />
        <dl className="kv">{kv.map(([k, v]) => <React.Fragment key={k}><dt>{k}</dt><dd>{v}</dd></React.Fragment>)}</dl></div>
      <Band bp={mo.band_profile} t={cen.t} wp={mo.width_profile} />
    </>
  );
}
