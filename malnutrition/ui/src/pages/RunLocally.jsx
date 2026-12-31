import React, { useEffect, useState } from 'react';
import Icon from '../components/Icons.jsx';

// Built by .github/workflows/build-karyo-bal-desktop.yml and served from /downloads/ like the other services' files.
const FILES = [
  ['Windows', 'Balsuraksha-windows-x86_64.zip', 'Zip with the app (.exe)', 'Windows 10 / 11, 64-bit'],
  ['Linux', 'Balsuraksha-linux-x86_64.zip', 'Zip with an AppImage', 'Ubuntu 22.04+, Fedora 36+'],
  ['Arch Linux', 'Balsuraksha-linux-x86_64.zip', 'Zip with an AppImage (same file as Linux)', 'Current Arch, 64-bit'],
  ['macOS', 'Balsuraksha-macos-arm64.zip', 'Zip with the app (.app)', 'macOS 14+, Apple Silicon only'],
];
const STEPS = [
  ['Download and unzip', 'Unzip the whole archive into a folder of your own, for example Documents. Do not start the app from inside the zip.'],
  ['Start the app', <>Windows: open <code>Balsuraksha.exe</code>. Linux and Arch: <code>chmod +x Balsuraksha-x86_64.AppImage</code>, then open it (if it does not start, install <code>fuse3</code> or add <code>--appimage-extract-and-run</code>). Mac: move <code>Balsuraksha.app</code> to Applications and open it.</>],
  ['Screen and save', 'Add one to four photos and, if you have them, the measurements. Then save the report.'],
];

export default function RunLocally({ go }) {
  const [ready, setReady] = useState(null);       // file names on the server; null while unknown
  useEffect(() => {
    let live = true;
    fetch('/downloads', { cache: 'no-store' }).then(r => (r.ok ? r.json() : null))
      .then(j => { if (live && j && Array.isArray(j.downloads)) setReady(Object.fromEntries(j.downloads.map(d => [d.filename, d.size_mb]))); })
      .catch(() => {});
    return () => { live = false; };
  }, []);
  return (
    <section className="pane on">
      <h1 className="svc-h"><Icon name="save" size={24} />Run Locally (Desktop App)</h1>
      <p className="svc-sub">Balsuraksha as an app for your computer. The analysis runs on the TANUH server, so any ordinary computer is enough. An internet connection is needed.</p>
      <div className="caps">{FILES.map(([os, file, what, needs]) => {
        const missing = ready && !(file in ready);
        return (
          <div className="cap-card" key={os}><div className="ib t"><Icon name="save" /></div><h3>{os}</h3>
            <p>{what}{ready && ready[file] ? `, ${Math.round(ready[file])} MB` : ''}<br />{needs}</p>
            <p style={{ marginTop: 14 }}>{missing ? <b>Not available yet</b>
              : <a className="btn p" href={'/downloads/' + file} download>Download</a>}</p></div>);
      })}</div>

      <section className="how">
        <h2>Setup</h2>
        <p>The same three steps on every system</p>
        <div className="steps">{STEPS.map(([t, d], i) => (
          <div className="step" key={t}><div className="n">{String(i + 1).padStart(2, '0')}</div><h3>{t}</h3><p>{d}</p></div>))}</div>
      </section>

      <div className="nbox" style={{ marginTop: 30 }}>
        <div><Icon name="cpu" size={15} /><span><b>Needs:</b> an internet connection. No Python and no graphics card.</span></div>
        <div><Icon name="alert" size={15} /><span><b>First start:</b> Windows and macOS may warn that the app is from an unknown developer, because this prototype is not signed yet. Windows: More info, then Run anyway. macOS: System Settings, Privacy &amp; Security, then Open Anyway.</span></div>
        <div><Icon name="lock" size={15} /><span><b>Privacy:</b> the photos and clinical values are sent to the TANUH server for analysis, exactly as on this website. Upload only de-identified images. Save the report: results are kept for a short time only.</span></div>
      </div>
      <p><button className="btn" onClick={() => go('guide')}><Icon name="book" size={16} />More Details in User Guide</button></p>
    </section>
  );
}
