import React, { useRef, useState } from 'react';
import { downloadFile, netMessage } from '../api.js';
import { num, splitKaryotype } from '../utils.js';
import ChromTable from './ChromTable.jsx';
import FindingsTab from './FindingsTab.jsx';
import ImagePanel from './ImagePanel.jsx';
import Inspector from './Inspector.jsx';
import KaryogramTab from './KaryogramTab.jsx';
import PairsTab from './PairsTab.jsx';
import QCTab from './QCTab.jsx';

export default function Results({ R, sid, sel, setSel, correct, expired, toast, onNew }) {
  const [tab, setTab] = useState('find');
  const [view, setView] = useState('detected');
  const [imgTick, setImgTick] = useState(0);
  const imgRef = useRef(null);
  const ids = new Set(R.chromosomes.map(c => c.id));
  const active = R.chromosomes.filter(c => !c.deleted);
  const ab = R.abnormality || {}, qc = R.qc || {};

  const onSelect = (id, goTable) => { setSel(id != null && ids.has(id) ? id : null); if (goTable && id != null && tab === 'find') { /* keep tab */ } };
  const pick = id => onSelect(id);

  const total = num(ab.total_count) ? ab.total_count : active.length, expectedTotal = ab.expected_total || 46;
  const amb = (R.pairs || []).filter(p => p.status === 'ambiguous').length;
  const ver = R.chromosomes.filter(c => (c.provenance || {}).human_verified && !c.deleted).length;
  const stats = [
    [qc.n_detected != null ? qc.n_detected : R.chromosomes.length, 'objects detected', ''],
    [`${total} / ${expectedTotal}`, 'counted / expected', total !== expectedTotal ? 'warn' : ''],
    [splitKaryotype(ab.karyotype_candidate)[0], 'candidate karyotype', 'wide'],
    [amb, 'ambiguous pairs', amb ? 'warn' : ''],
    [`${ver} / ${active.length}`, 'human verified', ''],
  ];
  const dl = (what, fb) => downloadFile(sid, what, fb).catch(e => toast(netMessage(e), 'err'));
  const nFind = (ab.findings || []).length + (R.review_suggestions || []).length;
  const tabs = [['find', 'Findings', nFind, true], ['table', 'Chromosomes', active.length], ['pairs', 'Pairs', (R.pairs || []).length],
    ['karyo', 'Karyogram'], ['qc', 'QC & log', (R.corrections || []).length]];

  return (
    <div id="results">
      <section className="card sumbar">
        <div className="stats">{stats.map(([v, l, k]) => <div key={l} className={`stat ${k}`}><b>{v}</b><span>{l}</span></div>)}</div>
        <div className="acts">
          <button className="btn" disabled={expired} onClick={() => dl('result.json', 'karyotype_result.json')} title="Result JSON without the images">Download JSON</button>
          <button className="btn" disabled={expired} onClick={() => dl('karyogram.png', 'karyogram.png')}>Karyogram PNG</button>
          <button className="btn p" disabled={expired} onClick={() => dl('report.docx', 'karyotype_report.docx')} title="Word document (.docx)">Download report (DOCX)</button>
          <button className="btn" disabled={expired} onClick={() => dl('draft.docx', 'karyotype_draft_report.docx')} title="Editable Word draft with blank patient fields and sign-off lines">Draft report (DOCX)</button>
          <button className="btn" onClick={onNew}>New analysis</button>
        </div>
      </section>

      <div className="workspace">
        <aside className="ws-left">
          <ImagePanel R={R} sel={sel} view={view} setView={setView} onSelect={onSelect} imgRef={imgRef} onImageLoad={() => setImgTick(t => t + 1)} />
          <section className="card">
            <div className="ch"><h2>Selected chromosome</h2><span className="sub">click a row, a box in the image or an id chip</span></div>
            <div id="insp"><Inspector R={R} sel={sel} correct={correct} imgRef={imgRef} imgTick={imgTick} /></div>
          </section>
        </aside>

        <div className="ws-right">
          <div className="wtabs" role="tablist" aria-label="Result sections">
            {tabs.map(([k, t, n, warn]) => (
              <button key={k} role="tab" aria-selected={tab === k} className={`wtab ${tab === k ? 'on' : ''}`} onClick={() => setTab(k)}>
                {t} {n ? <span className={`cnt ${warn ? 'warn' : ''}`}>{n}</span> : null}</button>))}
          </div>
          <div className="wbody">
            <section className={`wpane ${tab === 'find' ? 'on' : ''}`} role="tabpanel"><FindingsTab R={R} sel={sel} onPick={pick} correct={correct} ids={ids} /></section>
            <section className={`wpane fill ${tab === 'table' ? 'on' : ''}`} role="tabpanel"><ChromTable R={R} sel={sel} onSelect={pick} correct={correct} visible={tab === 'table'} toast={toast} /></section>
            <section className={`wpane ${tab === 'pairs' ? 'on' : ''}`} role="tabpanel"><PairsTab R={R} sel={sel} onPick={pick} correct={correct} ids={ids} /></section>
            <section className={`wpane ${tab === 'karyo' ? 'on' : ''}`} role="tabpanel"><KaryogramTab R={R} sel={sel} onSelect={onSelect} onPick={pick} /></section>
            <section className={`wpane ${tab === 'qc' ? 'on' : ''}`} role="tabpanel"><QCTab R={R} /></section>
          </div>
        </div>
      </div>
    </div>
  );
}
