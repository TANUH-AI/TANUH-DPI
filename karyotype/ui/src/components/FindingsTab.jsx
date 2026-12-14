import React from 'react';
import { CLASSES, FINDING_KIND } from '../constants.js';
import { fx, splitKaryotype } from '../utils.js';
import { Chip, LinkIds } from './common.jsx';

export default function FindingsTab({ R, sel, onPick, correct, ids }) {
  const ab = R.abnormality || {}, f = ab.findings || [], sg = R.review_suggestions || [];
  const confK = { high: 'bad', medium: 'warn', low: 'info' };
  const [kMain, kRest] = splitKaryotype(ab.karyotype_candidate);
  const link = t => <LinkIds text={t} ids={ids} sel={sel} onPick={onPick} />;
  return (
    <>
      <section className="card">
        <div className="ch"><h2>Karyotyping report and findings</h2><span className="badge cand">candidate — requires expert review</span></div>
        <div className="abn-head"><div><div className="lbl">Candidate karyotype</div>
          <div className="kstr">{kMain}</div>{kRest && <div className="krest">{kRest}</div>}
          <span className="badge cand">candidate — requires expert review</span></div>
          <div className="muted" style={{ fontSize: 13 }}>Counted {ab.total_count} of {ab.expected_total || 46} expected · sex chromosomes: {ab.sex_chromosomes || '–'}</div></div>
        {f.length ? <ol className="findings">{f.map((x, i) => (
          <li key={i}>
            <span className="badge">{FINDING_KIND[x.type] || x.type}</span>{' '}
            <span className={`badge ${confK[x.confidence] || ''}`} title="How strongly the automatic evidence supports this candidate">confidence: {x.confidence || '?'}</span>{' '}
            <span className="badge cand">candidate — requires expert review</span>
            <div className="d">{x.description}</div>
            {(x.observed != null || x.expected != null) && <div className="muted" style={{ fontSize: 13 }}>observed {x.observed == null ? '–' : x.observed} · expected {x.expected == null ? '–' : x.expected}{x.class ? ' · class ' + x.class : ''}</div>}
            {(x.evidence || []).length > 0 && <ul>{x.evidence.map((v, j) => <li key={j}>{link(v)}</li>)}</ul>}
          </li>))}</ol>
          : <p className="muted">No count-based candidates. This does not exclude an abnormality: structural changes are not reliably detected.</p>}
        {(ab.notes || []).length > 0 && <ul className="plain notes">{ab.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
        <p className="disc">{ab.disclaimer || 'Research prototype. Not a validated diagnostic device. All findings are candidates and require review by a qualified cytogeneticist.'}</p>
      </section>
      {sg.length > 0 && (
        <section className="card">
          <div className="ch"><h2>Review suggestions</h2><span className="sub">never applied automatically; each needs your decision</span></div>
          <div className="tw"><table className="t"><thead><tr><th>#</th><th>Suggestion</th><th>Model probabilities</th><th>Reason</th><th /></tr></thead><tbody>
            {sg.map((x, i) => {
              const c = R.chromosomes.find(k => k.id === x.id), can = x.type === 'relabel' && c && !c.deleted && CLASSES.includes(String(x.to));
              return (<tr key={i}><td><Chip id={x.id} sel={sel} onPick={onPick} /></td>
                <td>{x.type} {x.from} → <b>{x.to}</b></td>
                <td className="num">{x.from}: {fx(x.p_from, 2)} · {x.to}: {fx(x.p_to, 2)}</td>
                <td className="reasons">{x.reason || ''}</td>
                <td>{can && <button className="mini" onClick={() => correct([{ op: 'relabel', id: x.id, value: String(x.to) }])}>Apply relabel</button>}</td></tr>);
            })}</tbody></table></div>
        </section>
      )}
      <div className="flags">{(R.flags || []).map((t, i) => <div key={i} className={`flag ${/^fake/i.test(t) ? 'fake' : ''}`} role="note">{link(t)}</div>)}</div>
    </>
  );
}
