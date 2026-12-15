import React from 'react';
import Icon from '../components/Icons.jsx';

export default function Guide({ go }) {
  return (
    <section className="pane on">
      <h1 className="svc-h"><Icon name="book" size={24} />User Guide</h1>
      <p className="svc-sub">How to analyse a metaphase image and review the result.</p>
      <div className="guide">
        <div className="card"><h3>1. Upload</h3><p>Open <a href="#/analyze" onClick={e => { e.preventDefault(); go('analyze'); }}>Karyotype Analysis</a>, drop a metaphase image (JPG, PNG, BMP, TIFF, up to 25 MB) and press <b>Analyze image</b>. Keep the tab open: it takes about 10 s to a minute.</p></div>
        <div className="card"><h3>2. Read the summary</h3><p>The top bar shows objects detected, counted vs expected (46), the candidate karyotype, ambiguous pairs and how many chromosomes you verified. The <b>Findings</b> tab lists numerical and sex-chromosome candidates with their evidence. A candidate is never a diagnosis.</p></div>
        <div className="card"><h3>3. Inspect chromosomes</h3><p>Click a box in the image, a table row, an id chip or a chromosome in the karyogram. The inspector shows class and top-3, length, centromere estimate, mask quality, pair and band profile. Switch the image between <b>boxes</b>, <b>masks</b> and <b>classes</b>.</p></div>
        <div className="card"><h3>4. Correct</h3><ul>
          <li><b>Relabel</b>: change the class (the pipeline recomputes pairs, karyogram and candidates).</li>
          <li><b>Exclude / Restore</b>: remove debris or non-chromosomes from counts.</li>
          <li><b>Pair / Unpair</b>: fix homologue pairs (same class only).</li>
          <li><b>Mark verified</b>: record that a human checked a chromosome.</li></ul></div>
        <div className="card"><h3>5. Download</h3><p><b>Report (Word, .docx)</b>, <b>JSON</b> (without images) and <b>karyogram PNG</b>. Corrections are listed in the log and in the files.</p></div>
        <div className="card"><h3>What the labels mean</h3><ul>
          <li><b>Centromere: estimated / uncertain / unmeasurable</b>: geometric estimate from the mask width; not validated against expert annotation.</li>
          <li><b>Pair: confident / ambiguous</b>: putative homologues; true homology cannot be shown from one image.</li>
          <li><b>Confidence of findings</b> is capped at <i>medium</i> for automatic output.</li>
          <li>Masks are AI-generated; a box-threshold mask is not instance segmentation.</li></ul></div>
      </div>
    </section>
  );
}
