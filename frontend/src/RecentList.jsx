import { useEffect, useState } from 'react';
import { getJson } from './api.js';

// Last 20 independent submissions; refetches when `version` changes
export default function RecentList({ version }) {
  const [rows, setRows] = useState([]);
  useEffect(() => { getJson('/api/independent?limit=20').then(setRows).catch(() => setRows([])); }, [version]);
  return (
    <details>
      <summary>Recent independent submissions</summary>
      <table>
        <thead><tr><th>Date</th><th>Location</th><th>pH</th><th>TDS</th></tr></thead>
        <tbody>{rows.map((r, i) => (
          <tr key={i}><td>{(r.created_at ?? '').slice(0, 10)}</td><td>{r.mandal}, {r.district}</td>
            <td>{r.ph ?? '–'}</td><td>{r.Solids ?? '–'}</td></tr>
        ))}</tbody>
      </table>
    </details>
  );
}
