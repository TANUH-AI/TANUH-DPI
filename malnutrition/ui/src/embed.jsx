import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import styleCss from './style.css?inline';
import layoutCss from './layout.css?inline';
import malCss from './mal.css?inline';

// Mounts the app into `host` inside a shadow root, so its styles cannot touch the platform page and the page's styles
// cannot touch the app. Returns { go(route), unmount() }.
//   opts.embedded (default true): shown inside the platform page (no footer, route kept in state, not in the URL hash)
//   opts.route: page to open first
//   opts.openDocs: called instead of showing the in-app user guide
export function mount(host, opts = {}) {
  const embedded = opts.embedded !== false;
  const shadow = host.shadowRoot || host.attachShadow({ mode: 'open' });
  shadow.innerHTML = '';
  const style = document.createElement('style');
  style.textContent = styleCss + '\n' + layoutCss + '\n' + malCss;
  const el = document.createElement('div');
  el.id = 'root';
  shadow.append(style, el);
  const ctl = { initial: opts.route || null, go: null };
  const root = createRoot(el);
  root.render(<App embedded={embedded} host={host} ctl={ctl} openDocs={opts.openDocs || null} />);
  return { go: r => { if (ctl.go) ctl.go(r); else ctl.initial = r; }, unmount: () => root.unmount() };
}
