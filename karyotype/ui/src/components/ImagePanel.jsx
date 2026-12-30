import React, { useCallback, useEffect, useRef } from 'react';
import { MASK_SRC } from '../constants.js';
import { label } from '../utils.js';

/** Left column: image with views (boxes / masks / classes) and a click-to-select overlay. */
export default function ImagePanel({ R, sel, view, setView, onSelect, imgRef, onImageLoad }) {
  const cvRef = useRef(null);
  const byId = id => (id != null ? R.chromosomes.find(c => c.id === id) : null);
  const src = (R.images || {})[view];

  const dims = img => [(R.image && R.image.width) || img.naturalWidth, (R.image && R.image.height) || img.naturalHeight];

  const draw = useCallback(() => {
    const img = imgRef.current, cv = cvRef.current;
    if (!img || !cv) return;
    const w = img.clientWidth, h = img.clientHeight;
    if (!w || !h) return;
    const dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    const g = cv.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    const c = byId(sel);
    if (!c || !Array.isArray(c.box)) return;
    const [W, H] = dims(img), sx = w / W, sy = h / H, pad = 3;
    const rx = c.box[0] * sx - pad, ry = c.box[1] * sy - pad;
    const rw = (c.box[2] - c.box[0]) * sx + 2 * pad, rh = (c.box[3] - c.box[1]) * sy + 2 * pad;
    g.fillStyle = 'rgba(15,23,32,0.32)'; g.fillRect(0, 0, w, h); g.clearRect(rx, ry, rw, rh);
    g.lineWidth = 5; g.strokeStyle = '#ffffff'; g.strokeRect(rx, ry, rw, rh);
    g.lineWidth = 2.5; g.strokeStyle = '#f59e0b'; g.strokeRect(rx, ry, rw, rh);
    const txt = `#${c.id} · ${label(c)}${c.deleted ? ' (excluded)' : ''}`;
    g.font = '600 12px system-ui, sans-serif';
    const tw = g.measureText(txt).width + 10, th = 18;
    const tx = Math.min(Math.max(0, rx), w - tw);
    let ty = ry - th - 3;
    if (ty < 0) ty = Math.min(h - th, ry + rh + 3);
    g.fillStyle = '#f59e0b'; g.fillRect(tx, ty, tw, th);
    g.fillStyle = '#111827'; g.fillText(txt, tx + 5, ty + 13);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [R, sel, view]);

  useEffect(() => { draw(); }, [draw, src]);
  useEffect(() => {
    const img = imgRef.current;
    if (!img || !('ResizeObserver' in window)) return undefined;
    const ro = new ResizeObserver(() => draw());
    ro.observe(img);
    return () => ro.disconnect();
  }, [draw, imgRef, src]);

  const click = e => {
    const img = imgRef.current;
    if (!img) return;
    const r = e.currentTarget.getBoundingClientRect(), [W, H] = dims(img);
    const x = (e.clientX - r.left) / r.width * W, y = (e.clientY - r.top) / r.height * H, tol = 0.004 * Math.max(W, H);
    const hits = R.chromosomes.filter(c => Array.isArray(c.box) && x >= c.box[0] - tol && x <= c.box[2] + tol &&
      y >= c.box[1] - tol && y <= c.box[3] + tol)
      .sort((a, b) => (a.box[2] - a.box[0]) * (a.box[3] - a.box[1]) - (b.box[2] - b.box[0]) * (b.box[3] - b.box[1]));
    onSelect(hits.length ? hits[0].id : null, true);
  };

  const n = {};
  R.chromosomes.forEach(c => { const s = (c.mask || {}).source || 'none'; n[s] = (n[s] || 0) + 1; });
  const box = n['box-threshold'] || 0, inst = (n.sam2 || 0) + (n['yolo-seg'] || 0);
  const maskBtn = box && !inst ? 'Box-threshold masks' : box ? 'Masks (mixed sources)' : 'Instance masks';
  let cap;
  if (view === 'detected') cap = 'Detection (bounding boxes): one box per detected object. A box is not a segmentation mask; touching chromosomes can share a box.';
  else if (view === 'masks') {
    const parts = Object.keys(n).filter(k => k !== 'none').map(k => `${n[k]} × ${(MASK_SRC[k] || [0, k])[1]}`);
    if (n.none) parts.push(`${n.none} without a mask`);
    cap = 'Masks: ' + parts.join('; ') + '.';
  } else cap = 'Predicted class per object, as drawn by the pipeline. Updated after every correction.';

  return (
    <section className="card">
      <div className="ch"><h2>Images</h2>
        <div className="seg full" role="tablist" aria-label="Image view">
          {[['detected', 'Detection (bounding boxes)'], ['masks', maskBtn], ['classified', 'Classification']].map(([v, t]) =>
            <button key={v} className={view === v ? 'on' : ''} onClick={() => setView(v)}>{t}</button>)}
        </div></div>
      <div className="imgstage">
        {src ? (
          <div className="imgbox">
            <img ref={imgRef} src={src} alt="Pipeline output image" onLoad={() => { draw(); onImageLoad(); }} />
            <canvas ref={cvRef} onClick={click} aria-label="Click a chromosome to select it" />
          </div>
        ) : <div className="noimg">This image was not provided by the pipeline.</div>}
      </div>
      <p className="cap">{cap} Click a chromosome to select it.</p>
    </section>
  );
}
