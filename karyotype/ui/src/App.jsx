import React, { useCallback, useEffect, useState } from 'react';
import { getStatus, netMessage } from './api.js';
import { API_BASE, DESKTOP, LOGO } from './config.js';
import { HostContext } from './host.js';
import { MODE_LABEL, STAGES, STAGE_LABEL } from './constants.js';
import Icon from './components/Icons.jsx';
import Analyze from './pages/Analyze.jsx';
import ApiDocs from './pages/ApiDocs.jsx';
import About from './pages/About.jsx';
import Guide from './pages/Guide.jsx';
import Home from './pages/Home.jsx';
import ModelCards from './pages/ModelCards.jsx';
import RunLocally from './pages/RunLocally.jsx';

const ROUTES = ['home', 'analyze', 'guide', 'local', 'api', 'about', 'models'].filter(r => !DESKTOP || !['local', 'api'].includes(r));
const readRoute = () => { const h = window.location.hash.replace(/^#\/?/, ''); return ROUTES.includes(h) ? h : 'home'; };

function useStatus() {
  const [s, setS] = useState(null), [err, setErr] = useState('');
  const refresh = useCallback(() => getStatus().then(x => { setS(x); setErr(''); }).catch(e => { setErr(netMessage(e)); }), []);
  useEffect(() => { refresh(); }, [refresh]);
  return { s, err, refresh };
}

// embedded: shown inside the platform page (no footer, route kept in state, so the page's own address and hash stay untouched).
// Otherwise the app is a page of its own and the route is the URL hash.
export default function App({ embedded = false, host = null, ctl = null, openDocs = null }) {
  const [route, setRoute] = useState(() => (embedded ? ((ctl && ROUTES.includes(ctl.initial) && ctl.initial) || 'home') : readRoute()));
  const { s, err, refresh } = useStatus();
  useEffect(() => {
    if (embedded) return undefined;
    const f = () => setRoute(readRoute()); window.addEventListener('hashchange', f); return () => window.removeEventListener('hashchange', f);
  }, [embedded]);
  // Inside the platform page the user guide is the platform's documentation page, as for the other services.
  const go = r => { if (r === 'guide' && openDocs) { openDocs(); return; } if (embedded) setRoute(r); else window.location.hash = '/' + r; window.scrollTo(0, 0); };
  useEffect(() => { if (ctl) { ctl.go = r => { if (ROUTES.includes(r)) go(r); }; } });

  const st = (s && s.stages) || {}, info = (s && s.pipeline) || {};
  const vals = Object.values(st);
  let pill = 'AI ON', cls = '';
  if (err) { pill = 'SERVER UNREACHABLE'; cls = 'err-m'; }
  else if (!s) { pill = 'CHECKING...'; cls = 'demo-m'; }
  else if (info.fake) { pill = 'FAKE PIPELINE'; cls = 'demo-m'; }
  else if (!info.available) { pill = 'PIPELINE UNAVAILABLE'; cls = 'err-m'; }
  else if (vals.some(v => v && v.state === 'error')) { pill = 'MODEL ERROR'; cls = 'err-m'; }
  else if (vals.some(v => v && v.mode === 'demo')) { pill = 'DEMO MODE'; cls = 'demo-m'; }
  const names = STAGES.concat(Object.keys(st).filter(k => !STAGES.includes(k))).filter(k => st[k]);
  const pillTip = err || names.map(k => `${STAGE_LABEL[k] || k}: ${st[k].mode || '?'} (${st[k].state || '?'})${st[k].model ? ' - ' + st[k].model : ''}`).join('\n');
  const isService = ['analyze', 'guide', 'local', 'api'].includes(route);

  return (
    <HostContext.Provider value={host}>
      <main className="wrap page">
        {route !== 'home' && (
          <div className="backbar">
            <a className="back-home" href="#/home" onClick={e => { e.preventDefault(); go('home'); }}><Icon name="back" size={16} />Back to Home</a>
          </div>
        )}
        {isService && (
          <div className="svc-tabs" role="tablist">
            <button role="tab" className={`tab ${route === 'analyze' ? 'on' : ''}`} onClick={() => go('analyze')}><Icon name="dna" size={16} />KaryoAI</button>
            {!DESKTOP && <button role="tab" className={`tab ${route === 'api' ? 'on' : ''}`} onClick={() => go('api')}><Icon name="code" size={16} />API Access</button>}
            {!DESKTOP && <button role="tab" className={`tab ${route === 'local' ? 'on' : ''}`} onClick={() => go('local')}><Icon name="save" size={16} />Run Locally</button>}
            <span className={`pill ${cls}`} title={pillTip}>{pill}</span>
          </div>
        )}
        {route === 'analyze' && <>
          <details className="stagesd" id="stagebar"><summary>Pipeline stages and models</summary><div className="stagebar" aria-label="Pipeline stages and their mode">{names.map(k => {
            const v = st[k] || {}, state = v.state && !['ready', 'loaded'].includes(v.state) ? ' · ' + v.state : '';
            return <span key={k} className={`chip mode-${v.mode} state-${v.state}`} title={[v.model, v.message].filter(Boolean).join(' - ')}>
              <b>{STAGE_LABEL[k] || k}:</b> {MODE_LABEL[v.mode] || v.mode || '?'}{state}</span>;
          })}</div></details>
          {info.fake && <div className="banner bad"><b>FAKE PIPELINE.</b> This server runs the test fixture. No model runs and every value shown is made up.</div>}
          {err && <div className="banner bad">{err}</div>}
          {s && !info.fake && !info.available && <div className="banner bad">The analysis pipeline is not available on this server{info.error ? ': ' + info.error : ''}. Analyses will fail with HTTP 503 until it loads.</div>}
        </>}
        {route === 'home' && <Home go={go} />}
        {route === 'analyze' && <Analyze stageNames={names} refreshStatus={refresh} go={go} />}
        {route === 'models' && <ModelCards />}
        {route === 'guide' && <Guide go={go} />}
        {route === 'local' && <RunLocally go={go} />}
        {route === 'api' && <ApiDocs />}
        {route === 'about' && <About go={go} />}
      </main>

      {!embedded && <footer className="site-footer"><div className="fin">
        <div><img src={LOGO} alt="TANUH" />
          <p>AI-assisted karyotyping prototype built for the TANUH Digital Public Infrastructure. Not a diagnostic device: every finding is a candidate that needs review by a qualified cytogeneticist.</p></div>
        <div><h4>Services</h4><ul><li><a href="#/analyze" onClick={e => { e.preventDefault(); go('analyze'); }}>Karyotype Analysis</a></li>
          {!DESKTOP && <li><a href="#/api" onClick={e => { e.preventDefault(); go('api'); }}>API Access</a></li>}</ul></div>
        <div><h4>Resources</h4><ul><li><a href="#/guide" onClick={e => { e.preventDefault(); go('guide'); }}>User Guide</a></li>
          <li><a href="#/models" onClick={e => { e.preventDefault(); go('models'); }}>Model Cards</a></li>
          {!DESKTOP && <li><a href={API_BASE + '/docs'} target="_blank" rel="noreferrer">Interactive API docs</a></li>}</ul></div>
        <div><h4>Organisation</h4><ul><li><a href="#/about" onClick={e => { e.preventDefault(); go('about'); }}>About this service</a></li></ul></div>
        <div className="legal">Prototype. Uploads are deleted after analysis; working data is kept for about an hour.</div>
      </div></footer>}
    </HostContext.Provider>
  );
}
