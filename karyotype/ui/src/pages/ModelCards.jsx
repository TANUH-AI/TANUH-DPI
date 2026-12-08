import React from 'react';
import Icon from '../components/Icons.jsx';
// Generated from the model cards and evaluation reports of the KaryoAI research project. Do not edit by hand.
import DATA from '../content/model_cards.json';

const jump = id => e => { e.preventDefault(); const el = document.getElementById('mc-' + id); if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' }); };

function KV({ rows }) {
  return <table className="mcp-kv"><tbody>{rows.map(([k, v]) => <tr key={k}><th scope="row">{k}</th><td>{v}</td></tr>)}</tbody></table>;
}
const List = ({ items, kind }) => <ul className={`mcp-list ${kind}`}>{items.map(t => <li key={t}>{t}</li>)}</ul>;
const Bold = ({ rows }) => <ul className="mcp-lim">{rows.map(([k, v]) => <li key={k}><b>{k}.</b> {v}</li>)}</ul>;

function Diagram({ steps }) {
  return (
    <div className="mcp-diag" role="img" aria-label={steps.join(' then ')}>
      {steps.map((s, i) => <React.Fragment key={s}>{i > 0 && <span className="mcp-to" aria-hidden="true" />}
        <div className={`mcp-node ${i === 0 || i === steps.length - 1 ? 'io' : ''}`}>{s}</div></React.Fragment>)}
    </div>
  );
}

function Card({ c }) {
  return (
    <article className="mcp-card" id={'mc-' + c.slug}>
      <header className="mcp-ch">
        <div className="mcp-kick"><span>Step {c.step} · {c.stage}</span><span className={`mcp-chip ${c.tone}`}>{c.status}</span></div>
        <h2>{c.name}</h2>
        <p className="mcp-tagline">{c.tagline}</p>
      </header>
      <h3>Model overview</h3><KV rows={c.overview} />
      <h3>Intended use</h3>
      <div className="mcp-use">
        <div><h4>Primary use cases</h4><List items={c.use_cases} kind="yes" /></div>
        <div><h4>Target users</h4><List items={c.target_users} kind="dot" /></div>
        <div><h4>Out of scope</h4><List items={c.out_of_scope} kind="no" /></div>
      </div>
      <h3>Architecture</h3><KV rows={c.architecture} /><Diagram steps={c.diagram} />
      <h3>Training details</h3><KV rows={c.training} />
      <h3>Benchmark performance</h3>
      <table className="mcp-perf"><thead><tr><th>Metric</th><th>Score</th><th>Measured on</th></tr></thead>
        <tbody>{c.benchmarks.map(b => <tr key={b.metric}><td data-l="Metric">{b.metric}</td>
          <td className="score" data-l="Score">{b.value}{b.ci && <span className="ci"> {b.ci}</span>}</td>
          <td className="on" data-l="Measured on">{b.measured_on}</td></tr>)}</tbody></table>
      <h3>Key features</h3><List items={c.features} kind="dot" />
      <h3>Limitations</h3><Bold rows={c.limits} />
    </article>
  );
}

export default function ModelCards() {
  const n = DATA.notice;
  return (
    <section className="pane on mcp">
      <h1 className="svc-h"><Icon name="card" size={24} />Model Cards</h1>
      <p className="svc-sub">The AI models inside KaryoAI: what each one is for, how it was built and how it did on test images it never saw in training. Every number says what it was compared with.</p>

      <section className="mcp-notice" aria-labelledby="mcp-notice-h">
        <div className="mcp-nhead"><h2 id="mcp-notice-h">{n.title}</h2><span className="mcp-chip warn">Research prototype</span></div>
        <p className="mcp-nsum">{n.summary}</p>
        <div className="mcp-ncols">
          <div><h3 className="ok">Intended use</h3><List items={n.intended} kind="yes" /></div>
          <div><h3 className="bad">Not intended for</h3><List items={n.not_intended} kind="no" /></div>
        </div>
        <p className="mcp-nfoot">{n.review}</p>
      </section>

      <section className="mcp-sec" aria-labelledby="mcp-flow-h">
        <h2 id="mcp-flow-h">How the models fit together</h2>
        <p className="mcp-sub">An image passes through four steps. Each step names the model the tool uses; click one to jump to its card.</p>
        <nav className="mcp-flow" aria-label="Pipeline steps">
          {DATA.flow.map((f, i) => <React.Fragment key={f.step}>{i > 0 && <span className="mcp-arr" aria-hidden="true">›</span>}
            <a className="mcp-step" href="#/models" onClick={f.slug ? jump(f.slug) : e => e.preventDefault()}>
              <small>{f.step} · {f.stage}</small><b>{f.name}</b>{f.note && <i>{f.note}</i>}
              {f.fallback && <span className="fb">Fallback: {f.fallback}</span>}</a></React.Fragment>)}
        </nav>
      </section>

      {DATA.cards.map(c => <Card key={c.slug} c={c} />)}

      <section className="mcp-ethics" aria-labelledby="mcp-eth-h">
        <h2 id="mcp-eth-h">Ethical considerations</h2>
        <Bold rows={n.ethics} />
      </section>
      <p className="mcp-foot">Research prototype, not a validated diagnostic device, with no regulatory clearance. Automatic results require expert review by a qualified cytogeneticist. Last updated {DATA.updated}.</p>
    </section>
  );
}
