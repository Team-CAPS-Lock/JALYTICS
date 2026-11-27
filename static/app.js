const LEVELS = ['state', 'district', 'mandal'];
const FEATURES = ['ph', 'Conductivity', 'Sodium', 'Bicarbonate', 'Hardness', 'Solids', 'Sulfate', 'Chloride']; // keep in sync with main.py

// Boundary files in /geo and the property names holding each region's name and its parent's name.
const GEO = {
  state:    { url: '/geo/states.geojson',    name: 'ST_NM' },
  district: { url: '/geo/districts.geojson', name: 'DISTRICT', parent: 'ST_NM' },
  mandal:   { url: '/geo/mandals.geojson',   name: 'MANDAL',   parent: 'DISTRICT' },
};

const $ = id => document.getElementById(id);
const norm = s => String(s ?? '').trim().toLowerCase();
const esc = s => String(s).replace(/[&<>"]/g, c => `&#${c.charCodeAt(0)};`);
const color = p => p == null ? '#cfd8dc' : p >= 80 ? '#1a9850' : p >= 60 ? '#a6d96a' : p >= 40 ? '#fdae61' : '#d73027';
const pct = v => v == null ? '–' : v + '%';

let limits = {};        // BIS limits from /api/limits (stays empty if the API lacks it)
let metric = 'safe';    // 'safe', 'poor' or a parameter key such as 'Fluoride'
const exceed = (d, p) => d.exceed?.[p] ?? null;
// Value shown for the current metric, and its colour (exceedance and poor: 0% = green, 33%+ = red)
const val = d => metric === 'safe' ? d.safe_pct : metric === 'poor' ? d.poor_pct
  : metric === 'chloride' ? d.chloride_above_pct : exceed(d, metric);
const paint = d => metric === 'safe' ? color(d.safe_pct) : color(val(d) == null ? null : 100 - 3 * val(d));
const worst = d => Object.keys(limits).map(p => [p, exceed(d, p)]).filter(x => x[1] > 0)
  .sort((a, b) => b[1] - a[1]).slice(0, 3);
const tip = d => `<b>${esc(d.name)}</b><br>Within limits (model): ${pct(d.safe_pct)}
  <br>Good ${d.good_pct}% · Moderate ${d.moderate_pct}% · Poor ${d.poor_pct}%
  ${d.chloride_above_pct != null ? `<br>Chloride above permissible (team model): ${d.chloride_above_pct}%` : ''}
  ${d.anomalies ? `<br>Unusual samples: ${d.anomalies}` : ''}
  <br>Samples: ${d.samples}${d.independent ? ` (${d.independent} independent)` : ''}
  <br>pH ${d.ph ?? '–'} · TDS ${d.tds ?? '–'} mg/L · EC ${d.conductivity ?? '–'} µS/cm
  ${worst(d).map(([p, v]) => `<br>${limits[p].label}: ${v}% exceed`).join('')}`;

const map = L.map('map', { zoomSnap: 0.25 });
const geoCache = {};
let path = [];          // drill-down trail: [{level, name}]
let independent = false;
let selected = null;    // mandal chosen for independent samples
let layer, source, stats, shapes, tiles;

async function show() {
  const level = LEVELS[path.length], cfg = GEO[level], parent = path.at(-1);
  source?.close();
  stats = {}; shapes = {};

  // Draw boundaries for this level (only children of the selected parent)
  const geo = await (geoCache[level] ??= fetch(cfg.url).then(r => r.json()));
  const features = parent
    ? geo.features.filter(f => norm(f.properties[cfg.parent]) === norm(parent.name))
    : geo.features;
  layer?.remove();
  layer = L.geoJSON(features, {
    style: { color: '#fff', weight: 1, fillColor: color(), fillOpacity: 0.85 },
    onEachFeature: (f, l) => {
      const name = f.properties[cfg.name];
      shapes[norm(name)] = l;
      l.bindTooltip(esc(name), { sticky: true });
      l.on('click', () => level === 'mandal' ? select(name) : drill(name));
    },
  }).addTo(map);
  if (features.length) map.fitBounds(layer.getBounds());
  render();

  // Stream model results from FastAPI and colour each region as it arrives
  const query = new URLSearchParams([...path.map(p => [p.level, p.name]), ['independent', independent]]);
  if ($('year').value) query.set('year', $('year').value);  source = new EventSource(`/api/stream/${level}?${query}`);
  $('status').textContent = 'Streaming model results…';
  source.onmessage = e => {
    const d = JSON.parse(e.data);
    stats[norm(d.name)] = d;
    shapes[norm(d.name)]?.setStyle({ fillColor: paint(d) }).setTooltipContent(tip(d));
    render();
  };
  source.addEventListener('done', () => {
    source.close();
    $('status').textContent = `${independent ? 'Official + independent' : 'Official data only'} · updated ${new Date().toLocaleTimeString('en-IN')}`;
  });
  source.onerror = () => { source.close(); $('status').textContent = 'Connection lost'; };
}

function drill(name) {
  path.push({ level: LEVELS[path.length], name });
  show();
}

function select(mandal) {
  selected = { state: path[0].name, district: path[1].name, mandal };
  $('sel').textContent = `Adding to: ${mandal}, ${selected.district}, ${selected.state}`;
  $('sel').className = 'on';
}

function render() {
  // Worst first for the current metric, nulls last (safe: low is bad; exceedance: high is bad)
  const sign = metric === 'safe' ? 1 : -1;
  const rows = Object.values(stats).sort((a, b) => (val(a) == null) - (val(b) == null) || sign * (val(a) - val(b)));
  const total = rows.reduce((s, r) => s + r.samples, 0);
  const safe = rows.reduce((s, r) => s + (r.safe_pct ?? 0) * r.samples, 0);
  const share = k => total ? (rows.reduce((s, r) => s + r[k] * r.samples, 0) / total).toFixed(1) : '–';
  const q = $('search').value.toLowerCase();

  $('crumbs').innerHTML = ['India', ...path.map(p => p.name)]
    .map((n, i) => `<a data-i="${i}">${esc(n)}</a>`).join(' › ');
  $('k-regions').textContent = rows.length;
  $('k-samples').textContent = total.toLocaleString('en-IN');
  $('k-safe').textContent = total ? (safe / total).toFixed(1) + '%' : '–';
  $('k-split').textContent = `Good ${share('good_pct')}% · Moderate ${share('moderate_pct')}% · Poor ${share('poor_pct')}%`;
  $('k-unusual').textContent = rows.reduce((s, r) => s + r.anomalies, 0).toLocaleString('en-IN');
  $('th-level').textContent = LEVELS[path.length];
  $('th-metric').textContent = metric === 'safe' ? 'Safe' : metric === 'poor' ? 'Poor' : metric === 'chloride' ? 'Chloride' : limits[metric].label;
  $('legend').innerHTML = (metric === 'safe' ? ['≥ 80%', '60–80%', '40–60%', '< 40%'] : ['< 7%', '7–13%', '13–20%', '> 20%'])
    .map((t, i) => `<span><i style="background:${color([90, 70, 50, 10][i])}"></i>${t}</span>`).join('')
    + '<span><i style="background:#cfd8dc"></i>No data</span>';
  $('rows').innerHTML = rows.filter(r => r.name.toLowerCase().includes(q)).map(r => `<tr data-name="${esc(r.name)}">
    <td><i style="background:${paint(r)}"></i>${esc(r.name)}</td>
    <td>${pct(val(r))}</td><td>${r.samples.toLocaleString('en-IN')}</td></tr>`).join('');

  // Parameter summary: sample-weighted over all rows, using each row's tested counts
  const agg = Object.entries(limits).map(([p, l]) => {
    let n = 0, m = 0, e = 0;
    rows.forEach(r => {
      const t = r.tested?.[p];
      if (t && r.mean?.[p] != null) { n += t; m += r.mean[p] * t; e += (exceed(r, p) ?? 0) * t; }
    });
    return { l, range: l.min != null ? `${l.min}–${l.max}` : `≤ ${l.max}`,
      mean: n ? +(m / n).toPrecision(3) : null, ex: n ? +(e / n).toFixed(1) : null };
  });
  $('params').innerHTML = agg.map(a =>
    `<tr><td>${a.l.label}</td><td>${a.range} ${a.l.unit}</td><td>${a.mean ?? '–'}</td><td>${pct(a.ex)}</td></tr>`).join('');
  const w = agg.filter(a => a.ex != null).sort((a, b) => b.ex - a.ex)[0];
  $('k-worst').textContent = w ? `${w.l.label} ${w.ex}%` : '–';
}

// ---- Controls: metric, year, basemap, search, CSV, print ----
$('metric').onchange = e => {   // recolour from stats already received, no re-streaming
  metric = e.target.value;
  Object.values(stats).forEach(d => shapes[norm(d.name)]?.setStyle({ fillColor: paint(d) }));
  render();
};
$('year').onchange = show;
$('search').oninput = render;
$('print').onclick = () => window.print();
$('basemap').onchange = e => {
  tiles ??= L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap' });
  e.target.checked ? tiles.addTo(map) : tiles.remove();
};
$('download').onclick = () => {
  const keys = Object.keys(limits);
  const lines = [['region', 'safe_pct', 'good_pct', 'moderate_pct', 'poor_pct', 'chloride_above_pct', 'anomalies', 'samples', ...keys.map(p => `${p}_exceed_pct`)],
    ...Object.values(stats).map(d => [`"${d.name}"`, d.safe_pct ?? '', d.good_pct, d.moderate_pct, d.poor_pct, d.chloride_above_pct ?? '', d.anomalies,
      d.samples, ...keys.map(p => exceed(d, p) ?? '')])];
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/csv' }));
  a.download = `water-quality_${path.map(p => p.name).join('_') || 'India'}_${$('year').value || 'all'}.csv`;
  a.click();
};

// Fill the dropdowns; both APIs are optional so the page still works without them
fetch('/api/limits').then(r => r.json()).then(l => {
  limits = l;
  $('metric').innerHTML += Object.entries(l).map(([p, x]) => `<option value="${p}">Exceeding ${x.label} limit</option>`).join('');
  render();
}).catch(() => {});
fetch('/api/model').then(r => r.json()).then(ms => {   // "About the model": one list per regional model
  $('model-info').innerHTML = Object.values(ms).map(m => `<li><b>${esc(m.name)}:</b> ${esc(m.method)}.
    ${esc(m.trained_on)} · accuracy ${m.test_accuracy} · macro F1 ${m.macro_f1}</li>`).join('');
}).catch(() => {});
fetch('/api/years').then(r => r.json()).then(ys => {
  $('year').innerHTML += ys.map(y => `<option>${y}</option>`).join('');
}).catch(() => {});

// ---- Independent samples ----
const say = (text, err) => { $('msg').textContent = text; $('msg').className = err ? 'err' : ''; };

// Location comes from the row if it has one, otherwise from the selected mandal. Readings are validated by the API.
const toSample = row => ({
  state: row.state || selected?.state,
  district: row.district || selected?.district,
  mandal: row.mandal || selected?.mandal,
  ...Object.fromEntries(FEATURES.map(f => [f, row[f] || null])),
});

function parseCSV(text) {
  const [head, ...lines] = text.trim().split(/\r?\n/).map(l => l.split(',').map(s => s.trim()));
  return lines.filter(l => l.some(Boolean)).map(l => Object.fromEntries(head.map((h, i) => [h, l[i]])));
}

async function recent() {   // last 20 independent submissions
  try {
    const rows = await (await fetch('/api/independent?limit=20')).json();
    $('recent').innerHTML = rows.map(r => `<tr><td>${esc((r.created_at ?? '').slice(0, 10))}</td>
      <td>${esc(r.mandal)}, ${esc(r.district)}</td><td>${r.ph ?? '–'}</td><td>${r.Solids ?? '–'}</td></tr>`).join('');
  } catch { $('recent').innerHTML = ''; }
}

async function submit(samples) {
  if (!samples.length) return say('No rows found in the file.', true);
  if (samples.some(s => !s.state || !s.district || !s.mandal)) {
    return say('Click a mandal on the map first, or include state, district and mandal columns in the CSV.', true);
  }
  const res = await fetch('/api/samples', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(samples),
  });
  const body = await res.json();
  if (!res.ok) {
    const d = Array.isArray(body.detail) ? body.detail[0] : null;
    return say(d ? `Row ${d.loc[1] + 1}, ${d.loc.at(-1)}: ${d.msg}` : body.detail || 'Upload failed', true);
  }
  say(`Added ${body.added} sample${body.added > 1 ? 's' : ''} to the independent database.`);
  recent();
  if (independent) show();
}

$('fields').innerHTML = FEATURES.map(f =>
  `<label>${f.replace('_', ' ')}<input name="${f}" type="number" step="any" min="0"${f === 'ph' ? ' max="14"' : ''}></label>`).join('');

$('one').onsubmit = async e => {
  e.preventDefault();
  if (!selected) return say('Click a mandal on the map first.', true);
  await submit([toSample(Object.fromEntries(new FormData(e.target)))]);
  e.target.reset();
};

$('csv').onchange = async e => {
  const file = e.target.files[0];
  if (file) await submit(parseCSV(await file.text()).map(toSample));
  e.target.value = '';
};

$('independent').onchange = e => { independent = e.target.checked; show(); };

// ---- Navigation ----
$('crumbs').onclick = e => {
  const i = e.target.dataset.i;
  if (i != null && +i < path.length) { path = path.slice(0, +i); show(); }
};
$('rows').onclick = e => {
  const row = e.target.closest('tr');
  if (row) path.length < 2 ? drill(row.dataset.name) : select(row.dataset.name);
};

recent();
show();
