import React from 'react';
import { DESKTOP } from '../config.js';
import Icon from '../components/Icons.jsx';

export default function About({ go }) {
  return (
    <section className="pane on">
      <h1 className="svc-h"><Icon name="globe" size={24} />About Balsuraksha</h1>
      <p className="svc-sub">Balsuraksha is AI-assisted child malnutrition screening, built for TANUH DPI as a prototype.</p>
      <div className="guide">
        <div className="card"><h3>What it does</h3><p>Scores multi-view photos of a child with an EfficientNet-B2 model and returns a screening result with class probabilities, a per-view consistency check and flags, plus a Word (DOCX) report.{!DESKTOP && <> The same service is available as a JSON API (<a href="#/api" onClick={e => { e.preventDefault(); go('api'); }}>API Access</a>).</>}</p></div>
        <div className="card"><h3>Model</h3><p>An EfficientNet-B2 image model fused with 13 optional clinical inputs, trained on the AnthroVision dataset (IIT Jodhpur) to predict four classes. See the <a href="#/models" onClick={e => { e.preventDefault(); go('models'); }}>Model Cards</a>.</p></div>
        <div className="card"><h3>Intended use and limits</h3><p>Not a diagnostic device and not validated for clinical use. Results can be wrong, particularly for poor photos or children unlike the training data. Always assess a child with standard anthropometry and clinical judgement.</p></div>
      </div>
    </section>
  );
}
