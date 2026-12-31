import React, { useCallback, useContext, useEffect, useRef, useState } from 'react';
import { HostContext } from '../host.js';
import { analyze, applyCorrections, netMessage } from '../api.js';
import { DESKTOP } from '../config.js';
import Results from '../components/Results.jsx';
import Upload from '../components/Upload.jsx';
import Icon from '../components/Icons.jsx';
import { describeCorrection } from '../utils.js';

export default function Analyze({ stageNames, refreshStatus, go }) {
  const [R, setR] = useState(null), [sid, setSid] = useState(null), [sel, setSel] = useState(null);
  const [busy, setBusy] = useState(false), [phase, setPhase] = useState(''), [error, setError] = useState(''), [expired, setExpired] = useState(null);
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
  useEffect(() => { (host || document.body).classList.toggle('busy', busy && !!R); (host || document.body).classList.toggle('expired', !!expired); }, [busy, R, expired]);

  const onAnalyze = async file => {
    setError(''); setBusy(true); setPhase('uploading');
    try {
      const j = await analyze(file, setPhase);
      setR(j); setSid(j.session_id); setSel(null); setExpired(null);
    } catch (e) { setError(netMessage(e)); } finally { setBusy(false); refreshStatus(); }
  };

  const correct = async ops => {
    if (!sid || busy || expired || !ops.length) return;
    setBusy(true);
    toast(ops.length === 1 ? describeCorrection(ops[0]) + '...' : `Applying ${ops.length} corrections...`, 'busy');
    try {
      setR(await applyCorrections(sid, ops));
      toast((ops.length === 1 ? describeCorrection(ops[0]) : `${ops.length} corrections applied`) + '. Pairing, karyogram and candidates recomputed.', 'ok');
    } catch (e) {
      if (e.status === 404) setExpired(e.message || 'This session has expired.');
      toast(netMessage(e), 'err');
    } finally { setBusy(false); }
  };

  const newAnalysis = () => { setR(null); setSid(null); setSel(null); setExpired(null); window.scrollTo(0, 0); };

  return (
    <section className="pane on" id="p-main">
      <h1 className="svc-h"><Icon name="dna" size={24} />Karyotype Analysis and Review</h1>
      <p className="svc-sub">Upload a metaphase image to get chromosomes detected, classified, paired and a candidate karyotype, then review and correct every step.</p>
      <div className="nbox">
        <div><Icon name="clock" size={15} /><span><b>Note:</b> processing takes about 10 s to a minute on CPU (the first request loads the models). <b>Please do not close or refresh this tab</b> while processing is in progress.</span></div>
        <div><Icon name="lock" size={15} /><span><b>Privacy:</b> {DESKTOP && 'the image is sent to the TANUH server (dpi.tanuh.ai) for analysis; '}the uploaded file is deleted as soon as it has been analysed. The grayscale image, result and your corrections stay in the platform's temporary storage for about an hour after your last change, so you can review and download, and are then removed.</span></div>
        <div><Icon name="file" size={15} /><span><b>Limit:</b> one metaphase cell per image, <b>JPG / PNG / BMP / TIFF</b>, up to <b>25 MB</b> and <b>50 megapixels</b>.</span></div>
        <div className="drow" role="note" aria-label="Disclosures"><Icon name="alert" size={15} /><span><b>Disclosures:</b>{' '}
          {['AI generated', 'Not an approved tool', 'Should not be used for clinical judgement', 'Upload only de-identified images, never patient-identifiable ones'].map((t, i) =>
            <React.Fragment key={t}>{i > 0 && <span className="dsep" aria-hidden="true"> · </span>}<span className="ditem">{t}</span></React.Fragment>)}</span></div>
      </div>
      {!R && <Upload onAnalyze={onAnalyze} busy={busy} phase={phase} error={error} setError={setError} stageNames={stageNames} go={go} />}
      {expired && <div className="banner bad">{expired} Corrections and downloads are no longer available for it.</div>}
      {R && <Results R={R} sid={sid} sel={sel} setSel={setSel} correct={correct} expired={!!expired} toast={toast} onNew={newAnalysis} />}
      <p className="disclaimer">{((R || {}).abnormality || {}).disclaimer || 'Prototype. Not a validated diagnostic device. All findings are candidates generated automatically and require review by a qualified cytogeneticist.'} Detection, masks, classification, centromere positions and pairing can be wrong.</p>
      {toastMsg && <div className={`toast ${toastMsg.kind || ''}`} role="status" aria-live="polite">{toastMsg.msg}</div>}
    </section>
  );
}
