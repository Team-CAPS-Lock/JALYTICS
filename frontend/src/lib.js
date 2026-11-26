// Pure helpers shared by components
export const LEVELS = ['state', 'district', 'mandal'];
export const norm = s => String(s ?? '').trim().toLowerCase();
export const esc = s => String(s).replace(/[&<>"]/g, c => `&#${c.charCodeAt(0)};`);
export const pct = v => v == null ? '–' : v + '%';
export const color = p => p == null ? '#cfd8dc' : p >= 80 ? '#1a9850' : p >= 60 ? '#a6d96a' : p >= 40 ? '#fdae61' : '#d73027';

export const exceed = (d, p) => d.exceed?.[p] ?? null;
// Value for the current metric ('safe', 'poor', 'chloride' or a limit key)
export const val = (d, metric) => metric === 'safe' ? d.safe_pct : metric === 'poor' ? d.poor_pct
  : metric === 'chloride' ? d.chloride_above_pct : exceed(d, metric);
// Exceedance and poor: 0% = green, 33%+ = red
export const paint = (d, metric) => metric === 'safe' ? color(d.safe_pct)
  : color(val(d, metric) == null ? null : 100 - 3 * val(d, metric));

const worst = (d, limits) => Object.keys(limits).map(p => [p, exceed(d, p)]).filter(x => x[1] > 0)
  .sort((a, b) => b[1] - a[1]).slice(0, 3);

export const tip = (d, limits) => `<b>${esc(d.name)}</b><br>Within limits (model): ${pct(d.safe_pct)}
  <br>Good ${d.good_pct}% · Moderate ${d.moderate_pct}% · Poor ${d.poor_pct}%
  ${d.chloride_above_pct != null ? `<br>Chloride above permissible (team model): ${d.chloride_above_pct}%` : ''}
  ${d.anomalies ? `<br>Unusual samples: ${d.anomalies}` : ''}
  <br>Samples: ${d.samples}${d.independent ? ` (${d.independent} independent)` : ''}
  <br>pH ${d.ph ?? '–'} · TDS ${d.tds ?? '–'} mg/L · EC ${d.conductivity ?? '–'} µS/cm
  ${worst(d, limits).map(([p, v]) => `<br>${limits[p].label}: ${v}% exceed`).join('')}`;

// Parameter summary: sample-weighted over all rows, using each row's tested counts
export const paramSummary = (rows, limits) => Object.entries(limits).map(([p, l]) => {
  let n = 0, m = 0, e = 0;
  rows.forEach(r => {
    const t = r.tested?.[p];
    if (t && r.mean?.[p] != null) { n += t; m += r.mean[p] * t; e += (exceed(r, p) ?? 0) * t; }
  });
  return { l, range: l.min != null ? `${l.min}–${l.max}` : `≤ ${l.max}`,
    mean: n ? +(m / n).toPrecision(3) : null, ex: n ? +(e / n).toFixed(1) : null };
});
