import React, { useState } from 'react';
import { downloadFile, netMessage } from '../api.js';
import { pct } from '../utils.js';
import ClinicalTab from './ClinicalTab.jsx';
import FindingsTab from './FindingsTab.jsx';
import QCTab from './QCTab.jsx';
import ViewPanel from './ViewPanel.jsx';
import ViewsTab from './ViewsTab.jsx';

export default function Results({ R, sid, sel, setSel, expired, toast, onNew }) {
  const [tab, setTab] = useState('find');
  const p = R.prediction, n = R.inputs.n_views;
  const stats = [
    [`${n} / 4`, 'views used', n < 4 ? 'warn' : ''],
    [pct(p.confidence), 'confidence', p.confidence < 0.7 ? 'warn' : ''],
    [p.label, 'screening result', `wide ${p.flagged ? 'warn' : ''}`],
    [R.inputs.clinical, 'clinical inputs', R.inputs.clinical === 'zeros' ? 'warn' : ''],
    [R.model.kind, 'model', ''],
  ];
  const dl = (what, fb) => downloadFile(sid, what, fb).catch(e => toast(netMessage(e), 'err'));
  const tabs = [['find', 'Findings', (R.flags || []).length, true], ['views', 'Views', R.per_view.length], ['clin', 'Clinical'], ['qc', 'QC & notes']];

  return (
    <div id="results">
      <section className="card sumbar">
        <div className="stats">{stats.map(([v, l, k]) => <div key={l} className={`stat ${k}`}><b>{v}</b><span>{l}</span></div>)}</div>
        <div className="acts">
          <button className="btn" disabled={expired} onClick={() => dl('result.json', 'balsuraksha_result.json')} title="Result JSON without the images">Download JSON</button>
          <button className="btn p" disabled={expired} onClick={() => dl('report.docx', 'balsuraksha_report.docx')} title="Word document (.docx)">Download report (DOCX)</button>
          <button className="btn" disabled={expired} onClick={() => dl('draft.docx', 'balsuraksha_draft_report.docx')} title="Editable Word draft with blank child details, measurements and sign-off lines">Draft report (DOCX)</button>
          <button className="btn" onClick={onNew}>New analysis</button>
        </div>
      </section>

      <div className="workspace">
        <aside className="ws-left"><ViewPanel R={R} sel={sel} setSel={setSel} /></aside>
        <div className="ws-right">
          <div className="wtabs" role="tablist" aria-label="Result sections">
            {tabs.map(([k, t, c, warn]) => (
              <button key={k} role="tab" aria-selected={tab === k} className={`wtab ${tab === k ? 'on' : ''}`} onClick={() => setTab(k)}>
                {t} {c ? <span className={`cnt ${warn ? 'warn' : ''}`}>{c}</span> : null}</button>))}
          </div>
          <div className="wbody">
            <section className={`wpane ${tab === 'find' ? 'on' : ''}`} role="tabpanel"><FindingsTab R={R} /></section>
            <section className={`wpane ${tab === 'views' ? 'on' : ''}`} role="tabpanel"><ViewsTab R={R} sel={sel} setSel={setSel} /></section>
            <section className={`wpane ${tab === 'clin' ? 'on' : ''}`} role="tabpanel"><ClinicalTab R={R} /></section>
            <section className={`wpane ${tab === 'qc' ? 'on' : ''}`} role="tabpanel"><QCTab R={R} /></section>
          </div>
        </div>
      </div>
    </div>
  );
}
