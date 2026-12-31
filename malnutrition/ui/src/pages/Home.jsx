import React from 'react';
import Icon from '../components/Icons.jsx';
import { DESKTOP } from '../config.js';

const CAPS = [
  ['t', 'camera', 'Multi-view Photos', 'Front, right, left and back photos of the child. An EfficientNet-B2 network scores every view and the features are averaged.'],
  ['g', 'grid', 'Four Classes', 'The model predicts Healthy, Underweight, Stunted or Stunted and Underweight, with a probability for each class.'],
  ['pu', 'sliders', 'Optional Clinical Inputs', 'The model can also take 13 anthropometric measurements. Leave them out and it runs on images only, with a clear warning.'],
  ['pk', 'flag', 'Review & Report', 'See each view scored alone, the class probabilities and the flags. Download JSON or a Word report. Always marked: requires clinical review.'],
];
const STEPS = [
  ['Upload', 'Add one to four photos and, optionally, enter the clinical measurements.'],
  ['Score & Combine', 'Each photo is resized to 288 px and scored. Features from all views are averaged, then fused with the clinical inputs.'],
  ['Review & Report', 'You see the screening result, class probabilities, per-view consistency and flags, then download the report.'],
];

export default function Home({ go }) {
  return (
    <>
      <section className="hero">
        <div>
          <span className="tag">Prototype</span>
          <h1>Balsuraksha</h1>
          <p className="hero-sub">AI that helps spot signs of poor growth in children</p>
          <p>Good nutrition in the early years shapes how a child grows, learns and stays healthy. From one to four photos of a child, plus measurements if available, Balsuraksha uses AI to estimate whether the child may be underweight (weighs too little for their age), stunted (too short for their age), both, or healthy. It shows how likely each result is and flags cases for a clinician to review.</p>
          <div className="btns">
            <button className="btn p" onClick={() => go('analyze')}><Icon name="rocket" size={16} />Launch Interactive Service</button>
            <button className="btn" onClick={() => go('guide')}><Icon name="book" size={16} />Read User Guide</button>
            {!DESKTOP && <a className="btn" href="https://github.com/TANUH-AI/TANUH-DPI/tree/main/malnutrition" target="_blank" rel="noopener noreferrer"><Icon name="github" size={16} />Github</a>}
          </div>
        </div>
        <div className="demo" aria-hidden="true">
          <div className="dots"><i /><i /><i /><span>4 views · front right left back</span></div>
          <div><span className="k">screening</span> [analysis pipeline]</div>
          <div className="ln">▸ views: <b>4</b> of 4</div>
          <div className="ln">▸ model: EfficientNet-B2 + clinical</div>
          <div className="ln">▸ result: "Underweight" · conf 0.78</div>
          <div className="ln">▸ views agree: yes · flag: refer</div>
          <span className="pill2">✔ REQUIRES CLINICAL REVIEW</span>
        </div>
      </section>

      <h2 className="sec">Key Capabilities</h2>
      <div className="caps">{CAPS.map(([c, i, t, d]) => (
        <div className="cap-card" key={t}><div className={`ib ${c}`}><Icon name={i} /></div><h3>{t}</h3><p>{d}</p></div>))}</div>

      <section className="how">
        <h2>How It Works</h2>
        <p>Three steps running on the server, in memory</p>
        <div className="steps">{STEPS.map(([t, d], i) => (
          <div className="step" key={t}><div className="n">{String(i + 1).padStart(2, '0')}</div><h3>{t}</h3><p>{d}</p></div>))}</div>
      </section>

      <div className="priv"><Icon name="shield" size={30} />
        <div><h3>Processed in Memory, Nothing Written to Disk</h3>
          <p>Photos, clinical values and results live in server memory only (the most recent analyses, expiring after a while) and are cleared on restart. File names are not stored. No external API calls are made during analysis. Do not upload identifiable images of children to a server that lacks the required approvals and consent.</p></div></div>

      <h2 className="sec-lim"><Icon name="alert" size={22} />Service Limitations</h2>
      <div className="lims">
        <div className="lim-card"><div className="ib o"><Icon name="image" /></div><h3>Image Format & Size</h3>
          <p>One to four photos of one child, <b>JPG, PNG, BMP or WebP</b>, up to <b>25 MB</b> each and 50 megapixels.</p></div>
        <div className="lim-card"><div className="ib o"><Icon name="clock" /></div><h3>Processing Time</h3>
          <p>A <b>few seconds</b> per child on CPU. The first request after a restart is slower while the models warm up.</p></div>
        <div className="lim-card"><div className="ib o"><Icon name="file" /></div><h3>Model Reliability</h3>
          <p>The model leans on its clinical inputs: from photos alone it is <b>weak</b>. It has not been validated on other populations or by clinicians.</p></div>
      </div>

      <div className="help"><div><h3>Not a diagnostic device</h3>
        <p>Automated tools can make mistakes. A flag means "refer for assessment", and "not flagged" does not rule out malnutrition. All results need review by a qualified clinician using standard anthropometric assessment.</p></div></div>
    </>
  );
}
