import React, { useEffect, useState } from 'react';
import { CLASSES } from '../constants.js';
import { fx, label } from '../utils.js';
import { Chip, LinkIds } from './common.jsx';

export default function PairsTab({ R, sel, onPick, correct, ids }) {
  const pairs = R.pairs || [], amb = pairs.filter(p => p.status === 'ambiguous').length;
  const active = R.chromosomes.filter(c => !c.deleted);
  const list = active.slice().sort((x, y) => CLASSES.indexOf(label(x)) - CLASSES.indexOf(label(y)) || x.id - y.id);
  const [a, setA] = useState(''), [b, setB] = useState('');
  useEffect(() => {
    const want = sel != null && list.some(c => c.id === sel) ? sel : (list.some(c => String(c.id) === a) ? +a : (list[0] || {}).id);
    if (want != null && String(want) !== a) setA(String(want));
  }, [sel, R]); // eslint-disable-line react-hooks/exhaustive-deps
  const ca = R.chromosomes.find(c => String(c.id) === a);
  const same = ca ? active.filter(c => c.id !== ca.id && label(c) === label(ca)) : [];
  useEffect(() => { setB(same.length ? String(same[0].id) : ''); }, [a, R]); // eslint-disable-line react-hooks/exhaustive-deps
  const left = active.filter(c => !(c.pair || {}).pair_id);
  const tag = c => (c.pair || {}).pair_id || (c.pair || {}).role || '';
  return (
    <section className="card">
      <div className="ch"><h2>Homologue pairs</h2><span className="sub">{pairs.length} pairs, {amb} ambiguous</span></div>
      <div className="pform">
        <span>Pair</span><select value={a} onChange={e => setA(e.target.value)} aria-label="First chromosome">
          {list.map(c => <option key={c.id} value={c.id}>#{c.id} · class {label(c)} · {tag(c)}</option>)}</select>
        <span>with</span><select value={b} onChange={e => setB(e.target.value)} aria-label="Second chromosome (same class)">
          {same.length ? same.map(c => <option key={c.id} value={c.id}>#{c.id} · {tag(c)}</option>) : <option value="">no other chromosome of this class</option>}</select>
        <button className="mini" disabled={!same.length} onClick={() => a && b && correct([{ op: 'pair', ids: [+a, +b] }])}>Pair</button>
        <span className="muted">same class only</span>
      </div>
      <div className="tw"><table className="t"><thead><tr><th>Pair</th><th>Class</th><th>Members</th><th className="num">Score</th><th>Status</th><th>Reasons</th></tr></thead>
        <tbody>{pairs.length ? pairs.map(p => (
          <tr key={p.pair_id}><td><b>{p.pair_id}</b></td><td>{p.class}</td>
            <td>{(p.members || []).map(id => <React.Fragment key={id}><Chip id={id} sel={sel} onPick={onPick} extra={p.status === 'ambiguous' ? 'amb' : ''} />
              <button className="mini" onClick={() => correct([{ op: 'unpair', id }])} title={`Remove #${id} from this pair`}>unpair</button>{' '}</React.Fragment>)}</td>
            <td className="num" title={Object.entries(p.components || {}).map(([k, v]) => `${k} ${fx(v, 2)}`).join(', ')}>{fx(p.score, 2)}</td>
            <td><span className={`badge ${p.status === 'confident' ? 'ok' : 'warn'}`}>{p.status}</span></td>
            <td className="reasons">{(p.reasons || []).map((r, i) => <React.Fragment key={i}>{i ? '; ' : ''}<LinkIds text={r} ids={ids} sel={sel} onPick={onPick} /></React.Fragment>)}</td></tr>))
          : <tr><td colSpan="6" className="empty">No pairs.</td></tr>}</tbody></table></div>
      {left.length > 0 && <div className="leftover"><b>Not paired:</b> {left.map(c => <React.Fragment key={c.id}>
        <Chip id={c.id} sel={sel} onPick={onPick} extra={(c.pair || {}).role === 'extra' ? 'extra' : 'unp'} />
        <small className="muted">{label(c)}{(c.pair || {}).role === 'extra' ? ' extra' : ''}</small>{' '}</React.Fragment>)}</div>}
    </section>
  );
}
