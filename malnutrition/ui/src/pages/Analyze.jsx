import React, { useCallback, useContext, useEffect, useRef, useState } from 'react';
import { HostContext } from '../host.js';
import { analyze, netMessage } from '../api.js';
import { DESKTOP } from '../config.js';
import Results from '../components/Results.jsx';
import Upload from '../components/Upload.jsx';
import Icon from '../components/Icons.jsx';

export default function Analyze({ stageNames, status, refreshStatus, go }) {
  const [R, setR] = useState(null), [sid, setSid] = useState(null), [sel, setSel] = useState(null);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [toastMsg, setToastMsg] = useState(null);
  const timer = useRef(null);

  const toast = useCallback((msg, kind) => {
    clearTimeout(timer.current);
    setToastMsg({ msg, kind });
    if (kind !== 'busy') timer.current = setTimeout(() => setToastMsg(null), kind === 'err' ? 9000 : 4500);
  }, []);

  const host = useContext(HostContext);
  useEffect(() => {          // bring a new result into view below the notes
    const el = sid && ((host && host.shadowRoot) || document).getElementById('results');
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, [sid]);
  useEffect(() => { (host || document.body).classList.toggle('busy', busy && !!R); }, [busy, R]);

  const onAnalyze = async req => {
    setError(''); setBusy(true);
    try {
      const j = await analyze(req);
      setR(j); setSid(j.session_id); setSel(j.inputs.views[0]);
    } catch (e) { setError(netMessage(e)); } finally { setBusy(false); refreshStatus(); }
  };
  const newAnalysis = () => { setR(null); setSid(null); setSel(null); window.scrollTo(0, 0); };

  return (
    <section className="pane on" id="p-main">
      <h1 className="svc-h"><Icon name="child" size={24} />Balsuraksha: Child Malnutrition Screening</h1>
      <p className="svc-sub">Upload the front, right, left and back photos of a child to get a screening result, then review each view and the model's confidence.</p>
      <div className="nbox">
        <div><Icon name="clock" size={15} /><span><b>Note:</b> processing takes a few seconds on CPU (the first request loads the models). <b>Please do not close or refresh this tab</b> while processing is in progress.</span></div>
        <div><Icon name="lock" size={15} /><span><b>Privacy:</b> {DESKTOP && 'the photos and clinical values are sent to the TANUH server (dpi.tanuh.ai) for analysis; '}the photos, result and clinical values are kept in server memory only (recent analyses, expiring after a while) and are never written to disk. File names are not stored.</span></div>
        <div><Icon name="file" size={15} /><span><b>Limit:</b> up to four photos, <b>JPG / PNG / BMP / WebP</b>, up to <b>25 MB</b> each.</span></div>
        <div className="drow" role="note" aria-label="Disclosures"><Icon name="alert" size={15} /><span><b>Disclosures:</b>{' '}
          {['AI generated', 'Not an approved tool', 'Should not be used for clinical judgement', 'Upload only de-identified images, never photos of identifiable children'].map((t, i) =>
            <React.Fragment key={t}>{i > 0 && <span className="dsep" aria-hidden="true"> · </span>}<span className="ditem">{t}</span></React.Fragment>)}</span></div>
      </div>
      {!R && <Upload onAnalyze={onAnalyze} busy={busy} error={error} setError={setError} stageNames={stageNames} status={status} go={go} />}
      {R && <Results R={R} sid={sid} sel={sel} setSel={setSel} expired={false} toast={toast} onNew={newAnalysis} />}
      <p className="disclaimer">Prototype. Not a validated diagnostic device. The result is a screening flag generated automatically and requires review by a qualified clinician. Models can be wrong, especially with poor photos, unusual poses or children unlike the training data.</p>
      {toastMsg && <div className={`toast ${toastMsg.kind || ''}`} role="status" aria-live="polite">{toastMsg.msg}</div>}
    </section>
  );
}
