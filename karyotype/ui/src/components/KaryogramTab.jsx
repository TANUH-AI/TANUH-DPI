import React, { useCallback, useEffect, useRef } from 'react';
import { expectedOk, expectsPair } from '../utils.js';
import { Chip } from './common.jsx';

export default function KaryogramTab({ R, sel, onSelect, onPick }) {
  const imgRef = useRef(null), cvRef = useRef(null);
  const src = (R.images || {}).karyogram;
  const draw = useCallback(() => {
    const img = imgRef.current, cv = cvRef.current;
    if (!img || !cv) return;
    const w = img.clientWidth, h = img.clientHeight;
    if (!w || !h || !img.naturalWidth) return;
    const dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    const g = cv.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    const c = sel != null ? R.chromosomes.find(x => x.id === sel) : null, pl = c && (c.karyogram || {}).placement;
    if (!Array.isArray(pl) || pl.length !== 4) return;
    const sx = w / img.naturalWidth, sy = h / img.naturalHeight, pad = 3;
    g.lineWidth = 4; g.strokeStyle = '#ffffff'; g.strokeRect(pl[0] * sx - pad, pl[1] * sy - pad, pl[2] * sx + 2 * pad, pl[3] * sy + 2 * pad);
    g.lineWidth = 2; g.strokeStyle = '#f59e0b'; g.strokeRect(pl[0] * sx - pad, pl[1] * sy - pad, pl[2] * sx + 2 * pad, pl[3] * sy + 2 * pad);
  }, [R, sel]);
  useEffect(() => { draw(); }, [draw, src]);
  useEffect(() => {
    const img = imgRef.current;
    if (!img || !('ResizeObserver' in window)) return undefined;
    const ro = new ResizeObserver(() => draw());
    ro.observe(img);
    return () => ro.disconnect();
  }, [draw, src]);

  const click = e => {
    const img = imgRef.current;
    if (!img || !img.naturalWidth) return;
    const r = e.currentTarget.getBoundingClientRect();
    const x = (e.clientX - r.left) / r.width * img.naturalWidth, y = (e.clientY - r.top) / r.height * img.naturalHeight, tol = 4;
    const hit = R.chromosomes.filter(c => !c.deleted && Array.isArray((c.karyogram || {}).placement)).find(c => {
      const [px, py, pw, ph] = c.karyogram.placement;
      return x >= px - tol && x <= px + pw + tol && y >= py - tol && y <= py + ph + tol;
    });
    if (hit) onSelect(hit.id, true);
  };

  const cells = (R.karyogram || {}).cells || [];
  const pairById = {};
  (R.pairs || []).forEach(p => { pairById[p.pair_id] = p; });
  return (
    <section className="card karyo">
      <div className="ch"><h2>Karyogram</h2><span className="sub">candidate layout, refreshed after every correction; click a chromosome to select it; red cells differ from the expected count</span></div>
      <div className="kstage"><div className="imgbox kbox">
        {src ? <><img ref={imgRef} src={src} alt="Karyogram image" onLoad={draw} /><canvas ref={cvRef} onClick={click} aria-label="Click a chromosome in the karyogram to select it" /></>
          : <div className="noimg">Karyogram image not provided.</div>}
      </div></div>
      <div className="cells">{cells.map(c => {
        const off = !expectedOk(c.count, c.expected);
        return (
          <div key={c.class} className={`cell ${off ? 'off' : ''}`}>
            <div className="h"><b>{c.class}</b><span>{c.count} / {c.expected}</span></div>
            <div className="m">
              {(c.pairs || []).map(pid => ((pairById[pid] || { members: [] }).members).map(id => <Chip key={id} id={id} sel={sel} onPick={onPick} extra={(pairById[pid] || {}).status === 'ambiguous' ? 'amb' : ''} />))}
              {(c.extra || []).map(id => <Chip key={id} id={id} sel={sel} onPick={onPick} extra="extra" />)}
              {(c.unpaired || []).map(id => <Chip key={id} id={id} sel={sel} onPick={onPick} extra={expectsPair(c.expected) ? 'unp' : ''} />)}
              {!(c.members || []).length && <small className="muted">none</small>}
            </div>
            {(c.extra || []).length > 0 && <small className="muted">extra: {c.extra.length} </small>}
            {(c.unpaired || []).length > 0 && <small className="muted">unpaired: {c.unpaired.length}</small>}
          </div>);
      })}</div>
    </section>
  );
}
