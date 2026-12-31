import React from 'react';
import Icon from '../components/Icons.jsx';
import { DESKTOP } from '../config.js';

const CAPS = [
  ['t', 'scan', 'Chromosome Detection', 'A trained YOLOv8 detector draws one box per chromosome on the metaphase spread, with instance masks for each.'],
  ['g', 'grid', '24-class Classification', 'A ConvNeXt-S network assigns each chromosome to 1–22, X or Y, with its confidence and top-3 alternatives.'],
  ['pu', 'link', 'Pairing & Karyogram', 'Putative homologue pairs from class, length, centromere and banding, laid out p arm up in standard order.'],
  ['pk', 'flag', 'Candidate Abnormalities', 'Count-based numerical and sex-chromosome candidates with their evidence. Always marked: requires expert review.'],
];
const STEPS = [
  ['Upload & Detect', 'Your metaphase image is normalised, every chromosome is detected and a mask is built for each one.'],
  ['Classify & Measure', 'Each chromosome is classified into one of 24 classes; length, centreline and centromere are estimated from the mask.'],
  ['Pair, Review & Report', 'Pairs, karyogram and candidate abnormalities are computed. You correct labels and pairs, then download the Word report (DOCX) or JSON.'],
];

export default function Home({ go }) {
  return (
    <>
      <section className="hero">
        <div>
          <span className="tag">Prototype</span>
          <h1>KaryoAI</h1>
          <p className="hero-sub">AI that helps experts read your chromosomes</p>
          <p>Chromosomes carry the genetic instructions that shape how your body grows and works. From a microscope image of a cell, KaryoAI uses AI to find the chromosomes and arrange them into a draft chromosome map. It also lists possible missing, extra or altered chromosomes that may affect health, for clinicians to check.</p>
          <div className="btns">
            <button className="btn p" onClick={() => go('analyze')}><Icon name="rocket" size={16} />Launch Interactive Service</button>
            <button className="btn" onClick={() => go('guide')}><Icon name="book" size={16} />Read User Guide</button>
            {!DESKTOP && <a className="btn" href="https://github.com/TANUH-AI/TANUH-DPI/tree/main/karyotype" target="_blank" rel="noopener noreferrer"><Icon name="github" size={16} />Github</a>}
          </div>
        </div>
        <div className="demo" aria-hidden="true">
          <div className="dots"><i /><i /><i /><span>metaphase_spread.jpg</span></div>
          <div><span className="k">karyotype</span> [analysis pipeline]</div>
          <div className="ln">▸ detection: <b>46</b> objects</div>
          <div className="ln">▸ class: "7" · conf 0.93 · pair P7</div>
          <div className="ln">▸ pairs: 22 + X, Y · 1 ambiguous</div>
          <div className="ln">▸ candidate: <span className="k">46,XY</span></div>
          <span className="pill2">✔ REQUIRES EXPERT REVIEW</span>
        </div>
      </section>

      <h2 className="sec">Key Capabilities</h2>
      <div className="caps">{CAPS.map(([c, i, t, d]) => (
        <div className="cap-card" key={t}><div className={`ib ${c}`}><Icon name={i} /></div><h3>{t}</h3><p>{d}</p></div>))}</div>

      <section className="how">
        <h2>How It Works</h2>
        <p>Three steps running on the server</p>
        <div className="steps">{STEPS.map(([t, d], i) => (
          <div className="step" key={t}><div className="n">{String(i + 1).padStart(2, '0')}</div><h3>{t}</h3><p>{d}</p></div>))}</div>
      </section>

      <div className="priv"><Icon name="shield" size={30} />
        <div><h3>Short-lived Data</h3>
          <p>The uploaded file is deleted as soon as it has been analysed. The grayscale image, result and corrections are kept in temporary storage for about an hour after your last change, then removed. The image is not sent to any external AI service. Do not upload identifiable patient images to a server that lacks the required approvals.</p></div></div>

      <h2 className="sec-lim"><Icon name="alert" size={22} />Service Limitations</h2>
      <div className="lims">
        <div className="lim-card"><div className="ib o"><Icon name="image" /></div><h3>Image Format & Size</h3>
          <p>One metaphase cell per image, <b>JPG, PNG, BMP or TIFF</b>, up to <b>25 MB</b>.</p></div>
        <div className="lim-card"><div className="ib o"><Icon name="clock" /></div><h3>Processing Time</h3>
          <p>About <b>10 s</b> per image on CPU, up to a minute on a small server. The first request loads the models and takes longer.</p></div>
        <div className="lim-card"><div className="ib o"><Icon name="file" /></div><h3>Image Quality Dependency</h3>
          <p>Overlapping or crossing chromosomes and poor spreads reduce accuracy. Centromere, pairing and structural findings are <b>estimates, not validated</b>.</p></div>
      </div>

      <div className="help"><div><h3>Not a diagnostic device</h3>
        <p>Automated tools can make mistakes. Use the manual corrections to fix labels, pairs and debris. Corrections are logged and included in the Word report and JSON. All findings need review by a qualified cytogeneticist.</p></div></div>
    </>
  );
}
