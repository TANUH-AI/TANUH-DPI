import React, { useCallback, useEffect, useState } from 'react';
import { getStatus, netMessage } from './api.js';
import { EMBEDDED } from './config.js';
import { MODE_LABEL, STAGES, STAGE_LABEL } from './constants.js';
import Icon from './components/Icons.jsx';
import Analyze from './pages/Analyze.jsx';
import ApiDocs from './pages/ApiDocs.jsx';
import About from './pages/About.jsx';
import Guide from './pages/Guide.jsx';
import Home from './pages/Home.jsx';
import ModelCards from './pages/ModelCards.jsx';

const ROUTES = ['home', 'analyze', 'guide', 'api', 'about', 'models'];
const readRoute = () => { const h = window.location.hash.replace(/^#\/?/, ''); return ROUTES.includes(h) ? h : 'home'; };

function useStatus() {
  const [s, setS] = useState(null), [err, setErr] = useState('');
  const refresh = useCallback(() => getStatus().then(x => { setS(x); setErr(''); }).catch(e => { setErr(netMessage(e)); }), []);
  useEffect(() => { refresh(); }, [refresh]);
  return { s, err, refresh };
}

export default function App() {
  const [route, setRoute] = useState(readRoute);
  const { s, err, refresh } = useStatus();
  useEffect(() => { const f = () => setRoute(readRoute()); window.addEventListener('hashchange', f); return () => window.removeEventListener('hashchange', f); }, []);
  const go = r => { window.location.hash = '/' + r; window.scrollTo(0, 0); };

  const st = (s && s.stages) || {}, info = (s && s.pipeline) || {};
  const vals = Object.values(st);
  let pill = 'AI ON', cls = '';
  if (err) { pill = 'SERVER UNREACHABLE'; cls = 'err-m'; }
  else if (!s) { pill = 'CHECKING...'; cls = 'demo-m'; }
  else if (info.fake) { pill = 'FAKE PIPELINE'; cls = 'demo-m'; }
  else if (!info.available) { pill = 'MODELS UNAVAILABLE'; cls = 'err-m'; }
  else if (vals.some(v => v && v.state === 'error')) { pill = 'MODEL ERROR'; cls = 'err-m'; }
  else if (vals.some(v => v && v.mode === 'demo')) { pill = 'DEMO MODE'; cls = 'demo-m'; }
  const names = STAGES.concat(Object.keys(st).filter(k => !STAGES.includes(k))).filter(k => st[k]);
  const pillTip = err || names.map(k => `${STAGE_LABEL[k] || k}: ${st[k].mode || '?'} (${st[k].state || '?'})${st[k].model ? ' - ' + st[k].model : ''}`).join('\n');
  const isService = ['analyze', 'guide', 'api'].includes(route);

  return (
    <>
      <main className="wrap page">
        {route !== 'home' && (
          <div className="backbar">
            <a className="back-home" href="#/home" onClick={e => { e.preventDefault(); go('home'); }}><Icon name="back" size={16} />Back to Home</a>
          </div>
        )}
        {isService && (
          <div className="svc-tabs" role="tablist">
            <button role="tab" className={`tab ${route === 'analyze' ? 'on' : ''}`} onClick={() => go('analyze')}><Icon name="child" size={16} />Balasuraksha</button>
            <button role="tab" className={`tab ${route === 'guide' ? 'on' : ''}`} onClick={() => go('guide')}><Icon name="book" size={16} />User Guide</button>
            <button role="tab" className={`tab ${route === 'api' ? 'on' : ''}`} onClick={() => go('api')}><Icon name="code" size={16} />API Access</button>
            <span className={`pill ${cls}`} title={pillTip}>{pill}</span>
          </div>
        )}
        {route === 'analyze' && <>
          <details className="stagesd" id="stagebar"><summary>Models</summary><div className="stagebar" aria-label="Models and their mode">{names.map(k => {
            const v = st[k] || {}, state = v.state && !['ready', 'loaded'].includes(v.state) ? ' · ' + v.state : '';
            return <span key={k} className={`chip mode-${v.mode} state-${v.state}`} title={[v.model, v.message].filter(Boolean).join(' - ')}>
              <b>{STAGE_LABEL[k] || k}:</b> {MODE_LABEL[v.mode] || v.mode || '?'}{state}</span>;
          })}</div></details>
          {err && <div className="banner bad">{err}</div>}
          {s && !info.fake && !info.available && <div className="banner bad">The models are not available on this server{info.error ? ': ' + info.error : ''}. Analyses will fail with HTTP 503 until they load.</div>}
        </>}
        {route === 'home' && <Home go={go} />}
        {route === 'analyze' && <Analyze stageNames={names} status={s} refreshStatus={refresh} go={go} />}
        {route === 'models' && <ModelCards />}
        {route === 'guide' && <Guide go={go} />}
        {route === 'api' && <ApiDocs />}
        {route === 'about' && <About go={go} />}
      </main>

      {!EMBEDDED && <footer className="site-footer"><div className="fin">
        <div><img src="tanuh_logo.png" alt="TANUH" />
          <p>Balasuraksha is an AI-assisted child malnutrition screening research prototype built for the TANUH Digital Public Infrastructure. Not a diagnostic device: every result is a screening flag that needs review by a qualified clinician.</p></div>
        <div><h4>Services</h4><ul><li><a href="#/analyze" onClick={e => { e.preventDefault(); go('analyze'); }}>Balasuraksha</a></li>
          <li><a href="#/api" onClick={e => { e.preventDefault(); go('api'); }}>API Access</a></li></ul></div>
        <div><h4>Resources</h4><ul><li><a href="#/guide" onClick={e => { e.preventDefault(); go('guide'); }}>User Guide</a></li>
          <li><a href="#/models" onClick={e => { e.preventDefault(); go('models'); }}>Model Cards</a></li></ul></div>
        <div><h4>Organisation</h4><ul><li><a href="#/about" onClick={e => { e.preventDefault(); go('about'); }}>About Balasuraksha</a></li></ul></div>
        <div className="legal">Research prototype. Images are processed in server memory only.</div>
      </div></footer>}
    </>
  );
}
