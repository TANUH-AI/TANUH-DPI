import React, { useEffect, useRef, useState } from 'react';
import { CLIN, CLIN_ASK, EXT_OK, STAGES, STAGE_LABEL, VIEWS } from '../constants.js';
import { MAX_MB } from '../config.js';
import Icon from './Icons.jsx';

function Tile({ view, file, preview, onFile, onClear }) {
  const input = useRef(null), [hot, setHot] = useState(false);
  return (
    <div className={`drop vt ${hot ? 'hot' : ''} ${file ? 'has' : ''}`} role="button" tabIndex={0} aria-label={`Choose the ${view} view image`}
      onClick={() => !file && input.current.click()}
      onKeyDown={e => { if (!file && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); input.current.click(); } }}
      onDragEnter={e => { e.preventDefault(); setHot(true); }} onDragOver={e => { e.preventDefault(); setHot(true); }}
      onDragLeave={e => { e.preventDefault(); setHot(false); }} onDrop={e => { e.preventDefault(); setHot(false); onFile(e.dataTransfer.files[0]); }}>
      <input ref={input} type="file" accept="image/*" hidden onChange={e => { onFile(e.target.files[0]); e.target.value = ''; }} />
      {file ? (
        <>
          <img src={preview} alt={`${view} view preview`} />
          <div className="vn"><b>{view}</b><small className="muted">{(file.size / 1048576).toFixed(2)} MB</small></div>
          <button type="button" className="vx" title="Remove this image" aria-label={`Remove the ${view} image`} onClick={e => { e.stopPropagation(); onClear(); }}><Icon name="x" size={14} /></button>
        </>
      ) : (
        <>
          <div className="cl"><Icon name="camera" size={22} /></div>
          <b>{view} view</b>
          <small>drop an image or <a href="#browse" onClick={e => e.preventDefault()}>browse</a></small>
        </>
      )}
    </div>
  );
}

export default function Upload({ onAnalyze, busy, error, setError, stageNames, status, go }) {
  const [files, setFiles] = useState({}), [previews, setPreviews] = useState({}), [secs, setSecs] = useState(0);
  const [useClin, setUseClin] = useState(false), [clin, setClin] = useState({});
  const means = (status && status.clinical_means) || {};

  useEffect(() => () => Object.values(previews).forEach(u => URL.revokeObjectURL(u)), []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!busy) { setSecs(0); return undefined; }
    const t0 = Date.now(), h = setInterval(() => setSecs(Math.round((Date.now() - t0) / 1000)), 1000);
    return () => clearInterval(h);
  }, [busy]);

  const choose = (view, f) => {
    if (!f) return;
    setError('');
    if (!((f.type && f.type.startsWith('image/')) || EXT_OK.test(f.name))) return setError('Please choose an image file (JPG, PNG, BMP, WebP).');
    if (f.size > MAX_MB * 1048576) return setError(`The ${view} file is larger than the ${MAX_MB} MB limit.`);
    if (f.size === 0) return setError('The file is empty.');
    if (previews[view]) URL.revokeObjectURL(previews[view]);
    setFiles(s => ({ ...s, [view]: f })); setPreviews(s => ({ ...s, [view]: URL.createObjectURL(f) }));
  };
  const drop = view => {
    if (previews[view]) URL.revokeObjectURL(previews[view]);
    setFiles(s => ({ ...s, [view]: null })); setPreviews(s => ({ ...s, [view]: '' }));
  };
  const clear = () => { Object.values(previews).forEach(u => u && URL.revokeObjectURL(u)); setFiles({}); setPreviews({}); setError(''); };

  const n = VIEWS.filter(v => files[v]).length;
  const toggleClin = on => setUseClin(on);
  const num = k => (clin[k] === '' || clin[k] == null ? null : Number(clin[k]));
  const asked = CLIN_ASK.map(([k]) => num(k));
  const filled = asked.filter(v => v !== null);
  const h = num('Height'), w = num('Weight');
  const bmi = h > 0 && w > 0 ? Math.round(w / (h / 100) ** 2 * 100) / 100 : null;
  const haveMeans = CLIN.every(([k]) => means[k] != null);
  const clinOk = !useClin || (haveMeans && filled.every(v => Number.isFinite(v) && v > 0));
  const clinical = () => {
    if (!useClin || !filled.length) return null;
    const given = k => (k === 'BMI' ? bmi : CLIN_ASK.some(([a]) => a === k) ? num(k) : null);
    return Object.fromEntries(CLIN.map(([k]) => [k, given(k) ?? means[k]]));
  };
  const go1 = () => onAnalyze({ files, clinical: clinical() });
  const names = (stageNames && stageNames.length ? stageNames : STAGES);

  return (
    <div className="up flat" id="upCard">
      <div className="vgrid">{VIEWS.map(v => <Tile key={v} view={v} file={files[v]} preview={previews[v]} onFile={f => choose(v, f)} onClear={() => drop(v)} />)}</div>
      <p className="muted vhint">Upload the four standard views (front, right, left, back). One to four images work: image features are averaged over the views you supply.</p>

      {(
        <div className="clin">
          <label className="opt"><input type="checkbox" checked={useClin} onChange={e => toggleClin(e.target.checked)} />
            <span><b>Provide clinical measurements</b> <span className="muted">(optional; fill in what you have)</span></span></label>
          {useClin && <>
            <div className="cgrid">{CLIN_ASK.map(([k, l, u]) => (
              <label key={k} className="cf"><span>{l} <small>{u}</small></span>
                <input type="number" step="any" min="0" value={clin[k] ?? ''} onChange={e => setClin(s => ({ ...s, [k]: e.target.value }))} /></label>))}
              <label className="cf"><span>BMI <small>kg/m², calculated</small></span><input type="text" value={bmi ?? ''} placeholder="from height and weight" readOnly /></label></div>
            <p className="muted cnote">Empty fields, the WHO z-scores and the flag inputs are sent as the training average.</p>
            {!haveMeans && <div className="banner warn">The model's reference values could not be loaded, so measurements cannot be used right now.</div>}
          </>}
        </div>
      )}

      <div className="row-r">
        {n > 0 && !busy && <button className="btn" onClick={clear}>Clear</button>}
        <button className="btn p lg" disabled={!n || busy || !clinOk} onClick={go1}>{busy ? <><span className="spin" />Analyzing...</> : `Analyze ${n || ''} ${n === 1 ? 'image' : 'images'}`.replace('  ', ' ')}</button>
      </div>
      {busy && <div className="proc"><span className="spin" aria-hidden="true" />
        <div><b>Analyzing...</b> <span className="muted">{secs} s</span>
          <div className="muted" style={{ fontSize: 13 }}>The server runs the selected model on CPU in one request. The first request after a restart is slower.</div>
          <div className="stg">{names.map(k => <span key={k}>{STAGE_LABEL[k] || k}</span>)}</div></div></div>}
      {error && <div className="errbox" role="alert">{error}</div>}
      <div className="up-foot">
        <a className="btn mc" href="#/models" onClick={e => { e.preventDefault(); go('models'); }}><Icon name="card" size={16} />Model Cards</a>
      </div>
    </div>
  );
}
