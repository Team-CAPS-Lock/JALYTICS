// Thin wrappers around the FastAPI backend
export const GEO = {
  state:    { url: '/geo/states.geojson',    name: 'ST_NM' },
  district: { url: '/geo/districts.geojson', name: 'DISTRICT', parent: 'ST_NM' },
  mandal:   { url: '/geo/mandals.geojson',   name: 'MANDAL',   parent: 'DISTRICT' },
};

export const getJson = url => fetch(url).then(r => r.json());

const geoCache = {};
export const loadGeo = level => (geoCache[level] ??= getJson(GEO[level].url));

// Open an SSE stream; returns a function that closes it
export function stream(level, query, onRow, onDone, onError) {
  const es = new EventSource(`/api/stream/${level}?${query}`);
  es.onmessage = e => onRow(JSON.parse(e.data));
  es.addEventListener('done', () => { es.close(); onDone(); });
  es.onerror = () => { es.close(); onError(); };
  return () => es.close();
}

export async function postSamples(samples) {
  const res = await fetch('/api/samples', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(samples),
  });
  return { ok: res.ok, body: await res.json() };
}
