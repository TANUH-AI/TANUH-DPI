import React, { useEffect, useRef, useState } from 'react';
import { EXT_OK, STAGES, STAGE_LABEL } from '../constants.js';
import { MAX_MB } from '../config.js';
import Icon from './Icons.jsx';

const PHASE = { uploading: 'Uploading...', queued: 'Waiting for a free worker...', processing: 'Analyzing...', complete: 'Loading the result...' };

export default function Upload({ onAnalyze, busy, phase, error, setError, stageNames, go }) {
  const [file, setFile] = useState(null), [hot, setHot] = useState(false), [secs, setSecs] = useState(0);
  const input = useRef(null);

  const thumb = useRef(null);

  useEffect(() => {                                 // thumbnail drawn on a canvas: the file never becomes a URL or markup
    const c = thumb.current;
    if (!file || !c) return undefined;
    let live = true;
    createImageBitmap(file).then(bmp => {
      if (!live) { bmp.close(); return; }
      const k = Math.min(1, 128 / bmp.height, 240 / bmp.width);
      c.width = Math.max(1, Math.round(bmp.width * k)); c.height = Math.max(1, Math.round(bmp.height * k));
      c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
      c.style.display = '';
      bmp.close();
    }).catch(() => { if (live) c.style.display = 'none'; });   // e.g. TIFF: no preview, the upload still works
    return () => { live = false; };
  }, [file]);
  useEffect(() => {
    if (!busy) { setSecs(0); return undefined; }
    const t0 = Date.now(), h = setInterval(() => setSecs(Math.round((Date.now() - t0) / 1000)), 1000);
    return () => clearInterval(h);
  }, [busy]);

  const choose = f => {
    if (!f) return;
    setError('');
    if (!((f.type && f.type.startsWith('image/')) || EXT_OK.test(f.name))) return setError('Please choose an image file (JPG, PNG, BMP, TIFF).');
    if (f.size > MAX_MB * 1048576) return setError(`File is larger than the ${MAX_MB} MB limit.`);
    if (f.size === 0) return setError('The file is empty.');
    setFile(f);
  };
  const clear = () => { setFile(null); setError(''); if (input.current) input.current.value = ''; };
  const names = (stageNames && stageNames.length ? stageNames : STAGES);

  return (
    <div className="up flat" id="upCard">
      <div className="banner warn" role="note" style={{ margin: '0 0 12px' }}><b>Research prototype.</b> Upload only synthetic or de-identified images. Do not upload patient-identifiable images.</div>
      <div className="upload-row">
        <div className={`drop ${hot ? 'hot' : ''}`} role="button" tabIndex={0} aria-label="Choose a metaphase image" onClick={() => input.current.click()}
          onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.current.click(); } }}
          onDragEnter={e => { e.preventDefault(); setHot(true); }} onDragOver={e => { e.preventDefault(); setHot(true); }}
          onDragLeave={e => { e.preventDefault(); setHot(false); }} onDrop={e => { e.preventDefault(); setHot(false); choose(e.dataTransfer.files[0]); }}>
          <div className="cl"><Icon name="cloud" size={24} /></div>
          <b>Drag &amp; drop a metaphase image here, or <a href="#browse" onClick={e => e.preventDefault()}>browse files</a></b>
          <small>JPG / PNG / BMP / TIFF (max {MAX_MB} MB)</small>
          <input ref={input} type="file" accept="image/*,.tif,.tiff,.bmp" hidden onChange={e => choose(e.target.files[0])} />
        </div>
        <div className="go">
          {file && !busy && <button className="btn" style={{ marginRight: 10 }} onClick={clear}>Clear</button>}
          <button className="btn p lg" disabled={!file || busy} onClick={() => onAnalyze(file)}>{busy ? <><span className="spin" />Analyzing...</> : 'Analyze Image'}</button>
        </div>
      </div>
      {file && <div className="prev"><canvas ref={thumb} role="img" aria-label="Selected image preview" /><div><b>{file.name}</b><br /><small className="muted">{(file.size / 1048576).toFixed(2)} MB</small></div></div>}
      {busy && <div className="proc"><span className="spin" aria-hidden="true" />
        <div><b>{PHASE[phase] || 'Analyzing...'}</b> <span className="muted">{secs} s</span>
          <div className="muted" style={{ fontSize: 13 }}>A worker runs every stage below in one task, so no per-stage progress is available.</div>
          <div className="stg">{names.map(k => <span key={k}>{STAGE_LABEL[k] || k}</span>)}</div></div></div>}
      {error && <div className="errbox" role="alert">{error}</div>}
      <div className="up-foot">
        <a className="btn mc" href="#/models" onClick={e => { e.preventDefault(); go('models'); }}><Icon name="card" size={16} />Model Cards</a>
      </div>
    </div>
  );
}
