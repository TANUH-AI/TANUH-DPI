export const num = v => typeof v === 'number' && isFinite(v);
export const pct = (v, d = 1) => (num(v) ? (v * 100).toFixed(d) + '%' : '–');
export const humanize = k => k.replace(/_/g, ' ').replace(/^./, m => m.toUpperCase());
export const confClass = p => (p >= 0.9 ? 'hi' : p >= 0.7 ? 'mid' : 'lo');
