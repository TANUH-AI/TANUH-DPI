import React from 'react';
import { API_ORIGIN } from '../config.js';
import Icon from '../components/Icons.jsx';

export default function ApiDocs() {
  const B = API_ORIGIN + '/api/v1';
  return (
    <section className="pane on">
      <h1 className="svc-h"><Icon name="code" size={24} />API Access</h1>
      <p className="svc-sub">Any website or script can send photos to Balsuraksha and get the result back as JSON. If the service is protected, send your key in the <code>X-API-Key</code> header.</p>

      <h3>1. Analyse photos</h3>
      <pre className="code">{`curl -X POST "${B}/analyze" \\
  -F "front=@front.jpg" -F "right=@right.jpg" -F "left=@left.jpg" -F "back=@back.jpg"`}</pre>
      <p>Fields: any of <code>front</code>, <code>right</code>, <code>left</code>, <code>back</code> (at least one), and optionally <code>clinical</code>, a JSON object with all 13 inputs (see <code>/status</code> → <code>clinical_columns</code>). The response includes the prediction, per-view results, flags, QC and the images as small data URLs.</p>

      <h3>2. With clinical inputs</h3>
      <pre className="code">{`curl -X POST "${B}/analyze" -F "front=@front.jpg" \\
  -F 'clinical={"Height":110,"Weight":17,"MUAC":15,"HC":50,"Age":48,"BMI":14,"BMIz_who":-1.2,"wfa_zscore":-1.5,
                "hfa_zscore":-1.0,"target_bmi":15,"target_bmizscore":0,"wasting_underweight":0,"stunting":0}'`}</pre>

      <h3>3. From Python</h3>
      <pre className="code">{`import requests
r = requests.post("${B}/analyze", files={"front": open("front.jpg", "rb")}, timeout=300)
r.raise_for_status()
print(r.json()["prediction"])`}</pre>

      <h3>4. Downloads, status</h3>
      <pre className="code">{`curl -O -J ${B}/sessions/<session_id>/result.json
curl -O -J ${B}/sessions/<session_id>/report.docx     # Word report (same as the website)
curl -O -J ${B}/sessions/<session_id>/draft.docx      # editable draft report
curl -X DELETE ${B}/sessions/<session_id>
curl ${B}/status        # models, limits, clinical column order
curl ${B}/health        # liveness`}</pre>
      <p>Errors are JSON <code>{'{"error": "..."}'}</code>: 400 no image or invalid request, 404 unknown or expired session, 413 file over 25 MB or image over 50 megapixels, 415 unsupported image type, 422 not a readable image, 429 the service is busy, 503 models unavailable.</p>
      <p>Sign-in is not set up yet, so the API is open and limited: upload de-identified test images only.</p>
      <p>Sessions live in server memory only (most recent analyses, expiring after a while). Only one analysis runs at a time on this CPU server. This is a prototype: every result is a screening flag that needs clinical review, never a diagnosis.</p>
    </section>
  );
}
