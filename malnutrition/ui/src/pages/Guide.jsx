import React from 'react';
import Icon from '../components/Icons.jsx';

export default function Guide({ go }) {
  return (
    <section className="pane on">
      <h1 className="svc-h"><Icon name="book" size={24} />User Guide</h1>
      <p className="svc-sub">How to screen a child from photos and read the result.</p>
      <div className="guide">
        <div className="card"><h3>1. Upload</h3><p>Open <a href="#/analyze" onClick={e => { e.preventDefault(); go('analyze'); }}>Balasuraksha</a>, add the front, right, left and back photos (JPG, PNG, BMP, WebP, up to 25 MB each) and press <b>Analyze</b>. Good light, the same distance in every photo, child facing the camera, plain background.</p></div>
        <div className="card"><h3>2. Add clinical measurements (optional)</h3><p>The model has four classes: Healthy, Underweight, Stunted, Stunted and Underweight. Tick <b>Provide clinical measurements</b> to enter the 13 inputs (height, weight, MUAC and so on). Without them the model runs on the photos alone, which is weak.</p></div>
        <div className="card"><h3>3. Read the summary</h3><p>The top bar shows views used, confidence, the screening result, and whether clinical inputs were used. The <b>Findings</b> tab shows class probabilities and flags. A flag is never a diagnosis.</p></div>
        <div className="card"><h3>4. Check the views</h3><p>The <b>Views</b> tab scores each photo on its own. If the views disagree, or fewer than four were supplied, treat the result with extra caution and consider retaking the photos.</p></div>
        <div className="card"><h3>5. Download</h3><p><b>Report (Word, .docx)</b> and <b>JSON</b> (without images). Photos are not included in either file.</p></div>
        <div className="card"><h3>What the labels mean</h3><ul>
          <li><b>Confidence</b>: green &ge; 0.90, amber &ge; 0.70, red below. It is the model's probability, not a measured accuracy.</li>
          <li><b>Clinical inputs: zeros</b>: no measurements were given; the model then runs on images only, which is weak.</li>
          <li><b>Flags</b>: for example, views that disagree or missing views.</li>
          <li>The <i>wasting_underweight</i> and <i>stunting</i> inputs are derived from the same measurements that define the labels; filling them in makes the result mostly restate them.</li></ul></div>
      </div>
    </section>
  );
}
