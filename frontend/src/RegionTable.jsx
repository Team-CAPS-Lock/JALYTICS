import { LEVELS, pct, val, paint } from './lib.js';

// Worst-first list of regions for the current metric; clicking a row drills or selects
export default function RegionTable({ rows, path, metric, limits, search, onRegion }) {
  const label = metric === 'safe' ? 'Safe' : metric === 'poor' ? 'Poor' : metric === 'chloride' ? 'Chloride' : limits[metric]?.label;
  const q = search.toLowerCase();
  return (
    <table>
      <thead><tr><th>{LEVELS[path.length]}</th><th>{label}</th><th>Samples</th></tr></thead>
      <tbody>
        {rows.filter(r => r.name.toLowerCase().includes(q)).map(r => (
          <tr key={r.name} onClick={() => onRegion(r.name)}>
            <td><i style={{ background: paint(r, metric) }} />{r.name}</td>
            <td>{pct(val(r, metric))}</td><td>{r.samples.toLocaleString('en-IN')}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
