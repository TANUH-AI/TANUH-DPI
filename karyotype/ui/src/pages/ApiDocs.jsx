import React, { useState } from 'react';
import { developerToken, netMessage } from '../api.js';
import { API_BASE, API_ORIGIN } from '../config.js';
import Icon from '../components/Icons.jsx';

function TokenButton() {
  const [t, setT] = useState(null), [msg, setMsg] = useState(''), [busy, setBusy] = useState(false);
  const get = async () => {
    setBusy(true); setMsg(''); setT(null);
    try {
      const j = await developerToken();
      if (j && j.access_token) setT(j); else setMsg('Sign in on the platform first, then try again.');
    } catch (e) { setMsg(netMessage(e)); } finally { setBusy(false); }
  };
  return (
    <>
      <p><button className="btn p" disabled={busy} onClick={get}><Icon name="code" size={16} />{busy ? 'Requesting...' : 'Show my developer token'}</button></p>
      {msg && <div className="errbox" role="alert">{msg}</div>}
      {t && <><pre className="code" style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-all' }}>{t.access_token}</pre>
        <p className="muted">Expires {t.expires_at}. Treat it like a password.</p></>}
    </>
  );
}

export default function ApiDocs() {
  const B = API_ORIGIN;
  return (
    <section className="pane on">
      <h1 className="svc-h"><Icon name="code" size={24} />API Access</h1>
      <p className="svc-sub">Send a metaphase image, poll the job, read the result as JSON. Interactive reference: <a href={API_BASE + '/docs'} target="_blank" rel="noreferrer">{B}/docs</a>.</p>

      <h3>1. Get a developer token</h3>
      <p>Sign in on the platform with an authorised account and request a token for the service <code>karyotype</code>. Send it as <code>Authorization: Bearer &lt;token&gt;</code>.</p>
      <TokenButton />

      <h3>2. Submit an image and poll the job</h3>
      <pre className="code">{`curl -X POST "${B}/jobs" -H "Authorization: Bearer $TOKEN" -F "file=@sample.jpg"
# -> 202 {"job_id": "...", "status": "queued"}

curl "${B}/jobs/<job_id>" -H "Authorization: Bearer $TOKEN"
# status: queued | processing | complete | error

curl "${B}/jobs/<job_id>/results?view=summary" -H "Authorization: Bearer $TOKEN"`}</pre>
      <p><code>view=summary</code> returns a compact answer (candidate karyotype, findings, one row per chromosome). Leave it out for the full result (<code>karyo-result/1.0</code>: masks, probabilities, centromere data, pairs, karyogram). Add <code>include_images=true</code> for the four overlay images as data URLs.</p>

      <h3>3. From Python</h3>
      <pre className="code">{`import time, requests
B, H = "${B}", {"Authorization": "Bearer YOUR_TOKEN"}
with open("sample.jpg", "rb") as f:
    job = requests.post(f"{B}/jobs", headers=H, files={"file": f}, timeout=60).json()["job_id"]
while True:
    s = requests.get(f"{B}/jobs/{job}", headers=H, timeout=30).json()
    if s["status"] in ("complete", "error"):
        break
    time.sleep(3)
r = requests.get(f"{B}/jobs/{job}/results", headers=H, params={"view": "summary"}, timeout=60)
r.raise_for_status()
print(r.json()["karyotype_candidate"])`}</pre>

      <h3>4. Corrections, downloads, delete</h3>
      <pre className="code">{`# manual corrections (cumulative per job); ops: relabel, pair, unpair, delete, restore, verify, unverify
curl -X POST ${B}/jobs/<job_id>/corrections -H "Authorization: Bearer $TOKEN" \\
  -H "Content-Type: application/json" -d '{"corrections": [{"op": "relabel", "id": 5, "value": "21"}]}'

curl -O -J -H "Authorization: Bearer $TOKEN" ${B}/jobs/<job_id>/files/result.json
curl -O -J -H "Authorization: Bearer $TOKEN" ${B}/jobs/<job_id>/files/report.docx
curl -O -J -H "Authorization: Bearer $TOKEN" ${B}/jobs/<job_id>/files/report.pdf
curl -O -J -H "Authorization: Bearer $TOKEN" ${B}/jobs/<job_id>/files/karyogram.png
# or a signed link to the private bucket, valid for a few minutes: {"url", "expires_in", "filename"}
curl -H "Authorization: Bearer $TOKEN" ${B}/jobs/<job_id>/links/report.pdf
curl -X DELETE -H "Authorization: Bearer $TOKEN" ${B}/jobs/<job_id>
curl ${B}/status        # models and limits
curl ${B}/health        # liveness`}</pre>
      <p>Errors are JSON <code>{'{"detail": "...", "code": "...", "request_id": "..."}'}</code>: 400 empty upload or invalid correction, 401 missing or expired token, 404 unknown or expired job, 413 file over 25 MB, 415 / 422 not a readable image or no chromosomes found, 429 too many requests, 503 models or queue unavailable.</p>
      <p>A job and its files are removed about an hour after the last change; you can delete them earlier. Only the token's owner can read a job. The service is a research prototype: every finding is a candidate that needs expert review, never a diagnosis.</p>
    </section>
  );
}
