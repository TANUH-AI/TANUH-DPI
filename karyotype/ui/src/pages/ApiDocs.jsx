import React from 'react';
import { API_BASE, API_ORIGIN } from '../config.js';
import Icon from '../components/Icons.jsx';

export default function ApiDocs() {
  const B = API_ORIGIN;
  return (
    <section className="pane on">
      <h1 className="svc-h"><Icon name="code" size={24} />API Access</h1>
      <p className="svc-sub">Send a metaphase image, poll the job, read the result as JSON. Interactive reference: <a href={API_BASE + '/docs'} target="_blank" rel="noreferrer">{B}/docs</a>.</p>

      <h3>1. Access</h3>
      <p>Sign-in for KaryoAI is not set up yet, so developer tokens are not issued for this service. Once sign-in is switched on, every job request will need <code>Authorization: Bearer &lt;token&gt;</code>; the examples below already send it. Until then the service accepts a limited number of jobs at a time.</p>
      <div className="banner warn"><b>Research prototype.</b> Upload only synthetic or de-identified images. Do not upload patient-identifiable images.</div>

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
# signed links to the private bucket are switched off on this server (404); use the four lines above
curl -H "Authorization: Bearer $TOKEN" ${B}/jobs/<job_id>/links/report.pdf
curl -X DELETE -H "Authorization: Bearer $TOKEN" ${B}/jobs/<job_id>
curl ${B}/status        # models and limits
curl ${B}/health        # liveness`}</pre>
      <p>Errors are JSON <code>{'{"detail": "...", "code": "...", "request_id": "..."}'}</code>: 400 empty upload or invalid correction, 401 missing or expired token, 404 unknown or expired job, 413 file over 25 MB or image over 50 megapixels, 415 / 422 not a readable image or no chromosomes found, 429 too many requests or the analysis queue is full, 503 models or queue unavailable.</p>
      <p>A job and its files are removed about an hour after the last change; you can delete them earlier. With sign-in on, only the token's owner can read a job. The service is a research prototype: every finding is a candidate that needs expert review, never a diagnosis.</p>
    </section>
  );
}
