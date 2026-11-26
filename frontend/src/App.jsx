import { useEffect, useMemo, useState } from 'react';
import { getJson, stream } from './api.js';
import { LEVELS, norm, val, exceed, paramSummary } from './lib.js';
import MapView from './MapView.jsx';
import Kpis from './Kpis.jsx';
import RegionTable from './RegionTable.jsx';
import ParamSummary from './ParamSummary.jsx';
import AddSamples from './AddSamples.jsx';
import RecentList from './RecentList.jsx';

export default function App() {
  const [limits, setLimits] = useState({});     // BIS limits from /api/limits
  const [years, setYears] = useState([]);
  const [models, setModels] = useState([]);
  const [path, setPath] = useState([]);         // drill-down trail: [{level, name}]
  const [metric, setMetric] = useState('safe');
  const [year, setYear] = useState('');
  const [independent, setIndependent] = useState(false);
  const [basemap, setBasemap] = useState(false);
  const [search, setSearch] = useState('');
  const [stats, setStats] = useState({});       // normalised name -> row
  const [status, setStatus] = useState('Connecting…');
  const [selected, setSelected] = useState(null); // mandal chosen for independent samples
  const [reload, setReload] = useState(0);      // bump to re-stream
  const [recentV, setRecentV] = useState(0);

  // Optional lookups; the page still works if one fails
  useEffect(() => {
    getJson('/api/limits').then(setLimits).catch(() => {});
    getJson('/api/years').then(setYears).catch(() => {});
    getJson('/api/model').then(m => setModels(Object.values(m))).catch(() => {});
  }, []);

  // Stream model results and fill `stats` as rows arrive; closed on change/unmount
  useEffect(() => {
    const query = new URLSearchParams([...path.map(p => [p.level, p.name]), ['independent', independent]]);
    if (year) query.set('year', year);
    setStats({});
    setStatus('Streaming model results…');
    return stream(LEVELS[path.length], query,
      d => setStats(s => ({ ...s, [norm(d.name)]: d })),
      () => setStatus(`${independent ? 'Official + independent' : 'Official data only'} · updated ${new Date().toLocaleTimeString('en-IN')}`),
      () => setStatus('Connection lost'));
  }, [path, independent, year, reload]);

  // Worst first for the current metric, nulls last (safe: low is bad; exceedance: high is bad)
  const rows = useMemo(() => {
    const sign = metric === 'safe' ? 1 : -1;
    return Object.values(stats).sort((a, b) => (val(a, metric) == null) - (val(b, metric) == null) || sign * (val(a, metric) - val(b, metric)));
  }, [stats, metric]);
  const agg = useMemo(() => paramSummary(rows, limits), [rows, limits]);

  // Map click or table row: drill down, or pick a mandal at the last level
  function onRegion(name) {
    if (path.length < 2) setPath([...path, { level: LEVELS[path.length], name }]);
    else setSelected({ state: path[0].name, district: path[1].name, mandal: name });
  }

  function download() {
    const keys = Object.keys(limits);
    const lines = [['region', 'safe_pct', 'good_pct', 'moderate_pct', 'poor_pct', 'chloride_above_pct', 'anomalies', 'samples', ...keys.map(p => `${p}_exceed_pct`)],
      ...Object.values(stats).map(d => [`"${d.name}"`, d.safe_pct ?? '', d.good_pct, d.moderate_pct, d.poor_pct, d.chloride_above_pct ?? '', d.anomalies,
        d.samples, ...keys.map(p => exceed(d, p) ?? '')])];
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/csv' }));
    a.download = `water-quality_${path.map(p => p.name).join('_') || 'India'}_${year || 'all'}.csv`;
    a.click();
  }

  const crumbs = ['India', ...path.map(p => p.name)];
  return (
    <>
      <header>
        <div>
          <small>Government of India · Ministry of Jal Shakti</small>
          <h1>Drinking Water Quality Dashboard</h1>
        </div>
        <span id="status">{status}</span>
      </header>
      <main>
        <MapView path={path} stats={stats} metric={metric} limits={limits} basemap={basemap} onRegion={onRegion} />
        <aside>
          <nav id="crumbs">
            {crumbs.map((n, i) => (
              <span key={i}>{i > 0 && ' › '}
                <a onClick={() => i < path.length && setPath(path.slice(0, i))}>{n}</a></span>
            ))}
          </nav>
          <div className="controls">
            <select value={metric} onChange={e => setMetric(e.target.value)}>
              <option value="safe">Within permissible limits (model)</option>
              <option value="poor">Predicted Poor quality (model)</option>
              <option value="chloride">Chloride above permissible (team model)</option>
              {Object.entries(limits).map(([p, x]) => <option key={p} value={p}>Exceeding {x.label} limit</option>)}
            </select>
            <select value={year} onChange={e => setYear(e.target.value)}>
              <option value="">All years</option>
              {years.map(y => <option key={y}>{y}</option>)}
            </select>
          </div>
          <label className="toggle"><input type="checkbox" checked={independent} onChange={e => setIndependent(e.target.checked)} /> Include independent tests</label>
          <label className="toggle"><input type="checkbox" checked={basemap} onChange={e => setBasemap(e.target.checked)} /> Show street basemap</label>
          <Kpis rows={rows} agg={agg} metric={metric} />
          <div className="controls">
            <input type="search" placeholder="Search region…" value={search} onChange={e => setSearch(e.target.value)} />
            <button onClick={download}>Download CSV</button>
            <button onClick={() => window.print()}>Print report</button>
          </div>
          <RegionTable rows={rows} path={path} metric={metric} limits={limits} search={search} onRegion={onRegion} />
          <ParamSummary agg={agg} />
          <details>
            <summary>About the model</summary>
            <ul id="model-info">{models.map(m => (
              <li key={m.name}><b>{m.name}:</b> {m.method}. {m.trained_on} · accuracy {m.test_accuracy} · macro F1 {m.macro_f1}</li>
            ))}</ul>
          </details>
          <RecentList version={recentV} />
          <AddSamples selected={selected} onAdded={() => { setRecentV(v => v + 1); if (independent) setReload(r => r + 1); }} />
          <p className="note">Data: CGWB groundwater samples · Limits: BIS IS 10500:2012 · Predictions are indicative</p>
        </aside>
      </main>
    </>
  );
}
