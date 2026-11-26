import { color } from './lib.js';

// KPI tiles and colour legend
export default function Kpis({ rows, agg, metric }) {
  const total = rows.reduce((s, r) => s + r.samples, 0);
  const safe = rows.reduce((s, r) => s + (r.safe_pct ?? 0) * r.samples, 0);
  const share = k => total ? (rows.reduce((s, r) => s + r[k] * r.samples, 0) / total).toFixed(1) : '–';
  const w = agg.filter(a => a.ex != null).sort((a, b) => b.ex - a.ex)[0];
  const ranges = metric === 'safe' ? ['≥ 80%', '60–80%', '40–60%', '< 40%'] : ['< 7%', '7–13%', '13–20%', '> 20%'];
  return (
    <>
      <div className="kpis">
        <div><b>{rows.length}</b>Regions</div>
        <div><b>{total.toLocaleString('en-IN')}</b>Samples tested</div>
        <div><b>{total ? (safe / total).toFixed(1) + '%' : '–'}</b>Within limits (model)
          <small>Good {share('good_pct')}% · Moderate {share('moderate_pct')}% · Poor {share('poor_pct')}%</small></div>
        <div><b>{w ? `${w.l.label} ${w.ex}%` : '–'}</b>Worst parameter</div>
        <div><b>{rows.reduce((s, r) => s + r.anomalies, 0).toLocaleString('en-IN')}</b>Unusual samples</div>
      </div>
      <div className="legend">
        {ranges.map((t, i) => <span key={t}><i style={{ background: color([90, 70, 50, 10][i]) }} />{t}</span>)}
        <span><i style={{ background: '#cfd8dc' }} />No data</span>
      </div>
    </>
  );
}
