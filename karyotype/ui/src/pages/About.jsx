import React from 'react';
import { DESKTOP } from '../config.js';
import Icon from '../components/Icons.jsx';

export default function About({ go }) {
  return (
    <section className="pane on">
      <h1 className="svc-h"><Icon name="globe" size={24} />About this service</h1>
      <p className="svc-sub">AI-assisted chromosome karyotyping, built for TANUH DPI as a prototype.</p>
      <div className="guide">
        <div className="card"><h3>What it does</h3><p>Detection, instance masks, 24-class classification, centromere and morphology estimates, putative homologue pairing, karyogram layout and candidate abnormalities, with manual correction and a Word (DOCX) report.{!DESKTOP && <> The same pipeline is available as a JSON API (<a href="#/api" onClick={e => { e.preventDefault(); go('api'); }}>API Access</a>).</>}</p></div>
        <div className="card"><h3>Models</h3><p>A YOLOv8x detector and a ConvNeXt-S classifier trained on public 24-class metaphase datasets, and a YOLO-seg mask model trained on SAM2 pseudo-masks. Performance on laboratory images has not been measured against expert labels.</p></div>
        <div className="card"><h3>Intended use and limits</h3><p>Not a diagnostic device and not validated for clinical use. Centromere positions, morphology classes, pairs and structural findings are estimates. Always review results with a qualified cytogeneticist.</p></div>
      </div>
    </section>
  );
}
