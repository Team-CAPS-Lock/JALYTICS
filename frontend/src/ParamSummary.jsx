import { pct } from './lib.js';

export default function ParamSummary({ agg }) {
  return (
    <details open>
      <summary>Parameter summary (BIS IS 10500)</summary>
      <table>
        <thead><tr><th>Parameter</th><th>Limit</th><th>Mean</th><th>Exceed</th></tr></thead>
        <tbody>{agg.map(a => (
          <tr key={a.l.label}><td>{a.l.label}</td><td>{a.range} {a.l.unit}</td><td>{a.mean ?? '–'}</td><td>{pct(a.ex)}</td></tr>
        ))}</tbody>
      </table>
    </details>
  );
}
