// Jalytics: draws the map, streams results for each region from the API, and fills the story column.
// Tabs and mode switching live in index.html / style.css (body class "scarcity", radio-button tabs).

// ---------- Settings ----------
const LEVELS = ['state', 'district', 'mandal'];
// Readings a person can enter for an independent sample (same list as FEATURES in main.py)
const FEATURES = ['ph', 'Conductivity', 'Sodium', 'Bicarbonate', 'Carbonate', 'Alkalinity', 'Iron', 'Hardness', 'Solids', 'Sulfate', 'Chloride'];

// For each level: the boundary file (bump ?v= when a map file changes, so browsers fetch the new one),
// the property holding the region's name, and the one holding its parent's name
const GEO = {
  state:    { url: '/geo/states.geojson?v=2026-12-02',    name: 'ST_NM' },
  district: { url: '/geo/districts.geojson?v=2026-12-02', name: 'DISTRICT', parent: 'ST_NM' },
  mandal:   { url: '/geo/mandals.geojson?v=2026-12-02',   name: 'MANDAL',   parent: 'DISTRICT' },
};

const GREY = '#cfd8dc';   // colour for "no data"

// ---------- What the page remembers ----------
const map = L.map('map', { zoomSnap: 0.25 });
const geoFiles = {};       // boundary files already downloaded
let path = [];             // regions opened so far, e.g. [{ level: 'state', name: 'Punjab' }]
let stats = {};            // results per region (key = lowercase name)
let shapes = {};           // map shape per region (key = lowercase name)
let limits = {};           // BIS limits from /api/limits
let metric = 'safe';       // what the map is coloured by ('scarcity' switches the whole page to scarcity mode)
let selectedMandal = null; // where new independent samples go
let editingId = null;      // id of the independent sample being edited (null: the form adds new samples)
let recentRows = [];       // latest independent samples, from /api/independent
let layer = null;          // boundaries currently on the map
let source = null;         // current stream from the API
let streetMap = null;      // OpenStreetMap background (optional)
let scarcityList = [];     // scarcity risk per district, from /api/scarcity
let mandalScarcity = [];   // scarcity risk per mandal of the open district, from /api/scarcity/mandals

// ---------- Small helpers ----------
function byId(id) {
  return document.getElementById(id);
}
function key(name) {
  return String(name || '').trim().toLowerCase();
}
function escapeHtml(text) {
  return String(text).replace(/[&<>"]/g, c => '&#' + c.charCodeAt(0) + ';');
}
function percent(value) { return value == null ? '–' : value + '%'; }
function number(value) {
  return value.toLocaleString('en-IN');
}
// Role chosen in the header menu; every change sent to the API carries it, and the server decides what it may do
function role() { return byId('role').value; }

// Green to red for a score from 0 to 100, where higher is better
function colorFor(score) {
  if (score == null) return GREY;
  if (score >= 80) return '#1a9850';
  if (score >= 60) return '#a6d96a';
  if (score >= 40) return '#fdae61';
  return '#d73027';
}

// The number shown for a region with the chosen metric
function valueOf(region) {
  if (metric === 'safe') return region.safe_pct;
  if (metric === 'poor') return region.poor_pct;
  if (metric === 'scarcity') return region.scarcity_risk;
  return region.exceed[metric];          // % of samples above this BIS limit
}

// Scarcity risk colours: green below 25%, light green 25-50%, orange 50-75%, red 75% or more
function scarcityColor(risk) {
  if (risk == null) return GREY;
  if (risk < 25) return '#1a9850';
  if (risk < 50) return '#a6d96a';
  if (risk < 75) return '#fdae61';
  return '#d73027';
}

// "Within limits" is good when high. Scarcity risk is a chance from 0 to 100%: bad when high.
// Every other metric is a share of bad samples: 0% is green, and the colour steps down at 7%, 13% and 20%.
function regionColor(region) {
  const value = valueOf(region);
  if (value == null) return GREY;
  if (metric === 'safe') return colorFor(value);
  if (metric === 'scarcity') return scarcityColor(value);
  return colorFor(100 - 3 * value);
}

function metricName() {
  const names = { safe: 'Within limits', poor: 'Poor', scarcity: 'Scarcity' };
  return names[metric] || limits[metric].label;
}

// Text shown when hovering over a region: short, the details are in the story column
function tooltip(region) {
  let html = `<b>${escapeHtml(region.name)}</b>`;
  html += `<br>Within limits: <b>${percent(region.safe_pct)}</b> · Poor ${percent(region.poor_pct)}`;
  if (region.scarcity_risk != null) html += `<br>Scarcity score: <b>${region.scarcity_risk}</b> / 100`;
  html += `<br>${number(region.samples)} samples`;
  if (region.independent > 0) html += ` (${region.independent} independent)`;
  if (region.anomalies > 0) html += ` · ${region.anomalies} unusual`;
  // The two BIS limits this region breaks most often
  const broken = Object.keys(limits)
    .filter(p => region.exceed[p] > 0)
    .sort((a, b) => region.exceed[b] - region.exceed[a]).slice(0, 2);
  if (broken.length > 0) html += '<br>Most exceeded: ' + broken.map(p => `${limits[p].label} ${region.exceed[p]}%`).join(', ');
  if (region.neighbours) html += '<br><em>Estimated from</em> ' + region.neighbours.map(n => `${escapeHtml(n.name)} (${n.km} km)`).join(', ');
  return html;
}

// ---------- Map ----------
async function loadGeo(level) {
  return geoFiles[level] ??= await (await fetch(GEO[level].url)).json();
}

// The current view as URL parameters: the opened regions, the independent tests switch and the year
function viewQuery() {
  const query = new URLSearchParams();
  for (const p of path) query.set(p.level, p.name);
  query.set('independent', byId('independent').checked);
  if (byId('year').value) query.set('year', byId('year').value);
  return query;
}

// Draw the current level and stream its results
async function show() {
  const level = LEVELS[path.length], cfg = GEO[level], parent = path[path.length - 1];
  if (source) source.close();
  stats = {};
  shapes = {};
  // Only show the children of the region that was opened
  let features = (await loadGeo(level)).features;
  if (parent) features = features.filter(f => key(f.properties[cfg.parent]) === key(parent.name));
  // Mandals: also check the state, because some district names exist in two states (e.g. Aurangabad)
  if (level === 'mandal') features = features.filter(f => key(f.properties.ST_NM) === key(path[0].name));
  if (layer) layer.remove();
  layer = L.geoJSON(features, {
    style: { color: '#fff', weight: 1, fillColor: GREY, fillOpacity: 0.9 },
    onEachFeature: (feature, shape) => {
      const name = feature.properties[cfg.name];
      shapes[key(name)] = shape;
      shape.regionName = name;
      shape.bindTooltip(escapeHtml(name), { sticky: true });
      shape.on('click', () => openRegion(name));
    },
  }).addTo(map);
  if (features.length > 0) map.fitBounds(layer.getBounds());
  if (level === 'mandal') mandalScarcity = await (await fetch('/api/scarcity/mandals?' + new URLSearchParams({ state: path[0].name, district: path[1].name }))).json();
  if (metric === 'scarcity') colorScarcity();
  render();
  startStream(level);
}

// Results arrive one region at a time (Server-Sent Events); colour each region as it comes in
function startStream(level) {
  source = new EventSource(`/api/stream/${level}?${viewQuery()}`);
  byId('status').textContent = 'Predicting…';
  source.onmessage = event => {
    const region = JSON.parse(event.data);
    stats[key(region.name)] = region;
    const shape = shapes[key(region.name)];
    if (shape) shape.setStyle({ fillColor: regionColor(region) }).setTooltipContent(tooltip(region));
    render();
  };
  source.addEventListener('done', () => {
    source.close(); byId('predict').disabled = false;
    byId('status').textContent = `Predicted ${new Date().toLocaleTimeString('en-IN', { timeStyle: 'short' })}`;
  });
  source.onerror = () => { source.close(); byId('status').textContent = 'Connection lost'; byId('predict').disabled = false; };
}

// Estimate the grey regions of this view from their nearest regions with samples (only when the button is clicked)
byId('estimate').onclick = async () => {
  const level = LEVELS[path.length];
  const rows = await (await fetch(`/api/estimate/${level}?${viewQuery()}`)).json();
  for (const region of rows) {
    stats[key(region.name)] = region;
    shapes[key(region.name)]?.setStyle({ fillColor: regionColor(region), color: '#37474f', dashArray: '4 3' }).setTooltipContent(tooltip(region));
  }
  byId('status').textContent = rows.length ? `Estimated ${rows.length} empty ${level}${rows.length > 1 ? 's' : ''} from neighbours` : 'No empty region close enough to estimate';
  render();
};

// Clicking a state or district opens it; clicking a mandal selects it for new samples
function openRegion(name) {
  if (path.length < 2) {
    path.push({ level: LEVELS[path.length], name });
    show();
  } else {
    selectedMandal = { state: path[0].name, district: path[1].name, mandal: name };
    byId('sel').textContent = `Adding to ${name}, ${path[1].name}`;
    byId('sel').className = 'on';
    byId('t-add').checked = true; byId('p-add').scrollIntoView({ block: 'nearest' });   // open the "Add test results" tab
  }
}

function recolor() {
  for (const region of Object.values(stats)) shapes[key(region.name)]?.setStyle({ fillColor: regionColor(region) });
  if (metric === 'scarcity') colorScarcity();
}

// Scarcity predictions cover every district, also those without water samples, so the map is coloured from them
function scarcityFor(name) {
  let list = [];
  if (path.length === 0) list = scarcityList.filter(d => key(d.state) === key(name));
  if (path.length === 1) list = scarcityList.filter(d => key(d.state) === key(path[0].name) && key(d.district) === key(name));
  if (path.length === 2) list = mandalScarcity.filter(d => key(d.mandal) === key(name));
  if (list.length === 0) return null;
  let total = 0, monsoon = 0;
  for (const d of list) { total += d.risk_pct; monsoon += d.monsoon_vs_normal_pct; }
  return { risk: Number((total / list.length).toFixed(1)), monsoon: Math.round(monsoon / list.length), first: list[0] };
}

function colorScarcity() {
  for (const [name, shape] of Object.entries(shapes)) {
    const s = scarcityFor(name);
    if (!s) continue;
    shape.setStyle({ fillColor: scarcityColor(s.risk) });
    if (!stats[name]) {   // no water samples here: show the scarcity numbers in the tooltip
      let html = `<b>${escapeHtml(shape.regionName)}</b><br>Scarcity score: <b>${s.risk}</b> / 100`;
      html += `<br>Monsoon 2026: ${s.monsoon > 0 ? '+' : ''}${s.monsoon}% vs normal`;
      if (path.length === 1 && s.first.stage_of_extraction != null) html += `<br>Groundwater use: ${s.first.stage_of_extraction}%`;
      shape.setTooltipContent(html);
    }
  }
}

// ---------- Mode: water quality or scarcity ----------
// One place that changes what the page shows. CSS reads the body class "scarcity" to swap the hero and the tab style.
function setMetric(value) {
  metric = value;
  byId('metric').value = value;
  document.body.classList.toggle('scarcity', value === 'scarcity');
  document.body.dataset.metric = value === 'safe' || value === 'scarcity' ? value : 'other';   // picks the legend
  recolor();          // no need to fetch again
  render();
}

// ---------- Story column ----------
// Regions sorted worst first; regions with no value go last
function sortedRegions() {
  const regions = Object.values(stats);
  regions.sort((a, b) => {
    const x = valueOf(a);
    const y = valueOf(b);
    if (x == null) return 1;
    if (y == null) return -1;
    return metric === 'safe' ? x - y : y - x;
  });
  return regions;
}

function render() {
  const regions = sortedRegions();
  renderCrumbs();
  renderHero(regions);
  renderTable(regions);
  renderParameters(regions);
  renderScarcity();
}

// The place name is the section title: "India" or "India / Telangana / Warangal"
function renderCrumbs() {
  const names = ['India'].concat(path.map(p => p.name));
  byId('crumbs').innerHTML = names.map((n, i) => `<a data-i="${i}">${escapeHtml(n)}</a>`).join('<span>/</span>');
}

// The hero of quality mode: share of samples within BIS limits, and the Good / Moderate / Poor split as a big bar
function renderHero(regions) {
  let samples = 0, safe = 0, unusual = 0;
  const split = { good: 0, moderate: 0, poor: 0 };
  for (const r of regions) {
    samples += r.samples;
    safe += r.safe_pct * r.samples;
    split.good += r.good_pct * r.samples;
    split.moderate += r.moderate_pct * r.samples;
    split.poor += r.poor_pct * r.samples;
    unusual += r.anomalies;
  }
  const share = total => samples ? (total / samples).toFixed(1) : '–';
  byId('k-safe').innerHTML = samples ? `<b>${share(safe)}%</b> of samples are within BIS limits` : '<b>–</b> waiting for results';
  byId('k-in').textContent = samples ? share(safe) + '%' : '–'; byId('k-out').textContent = samples ? share(split.poor) + '%' : '–';
  byId('k-in').closest('.quality').style.setProperty('--poor', samples ? share(split.poor) + '%' : '0%');   // bracket over the bar
  for (const name of Object.keys(split)) {
    byId('b-' + name).style.width = samples ? share(split[name]) + '%' : '0%';
    byId('b-' + name + '-t').textContent = samples ? share(split[name]) + '%' : '';
    byId('k-' + name).textContent = samples ? share(split[name]) + '%' : '–';
  }
  byId('k-regions').textContent = regions.length; byId('k-samples').textContent = number(samples);
  byId('k-unusual').textContent = number(unusual);
}

function renderTable(regions) {
  const search = byId('search').value.toLowerCase();
  byId('th-level').textContent = LEVELS[path.length];
  byId('th-metric').textContent = metricName();
  byId('fig-title').textContent = `${metricName()} by ${LEVELS[path.length]}`;   // caption under the map
  byId('rows').innerHTML = regions
    .filter(r => r.name.toLowerCase().includes(search))
    .map(r => `<tr data-name="${escapeHtml(r.name)}">
      <td><i style="background:${regionColor(r)}"></i>${escapeHtml(r.name)}${r.estimated ? ' <small>(est.)</small>' : ''}</td>
      <td>${metric === 'scarcity' ? (valueOf(r) ?? '–') : percent(valueOf(r))}</td><td>${number(r.samples)}</td></tr>`)
    .join('');
}

// Mean reading and % above the BIS limit for each parameter, over everything on the map
function renderParameters(regions) {
  let rows = '';
  let worst = null;
  for (const [p, limit] of Object.entries(limits)) {
    let tested = 0, sum = 0, over = 0;
    for (const r of regions) {
      const n = r.tested[p];
      if (n > 0) {
        tested += n;
        sum += r.mean[p] * n;
        over += r.exceed[p] * n;
      }
    }
    const mean = tested ? Number((sum / tested).toPrecision(3)) : '–';
    const exceed = tested ? Number((over / tested).toFixed(1)) : null;
    const range = limit.min != null ? `${limit.min}–${limit.max}` : `≤ ${limit.max}`;
    rows += `<tr><td>${limit.label}</td><td>${range} ${limit.unit}</td><td>${mean}</td><td>${percent(exceed)}</td></tr>`;
    if (exceed != null && (!worst || exceed > worst.exceed)) worst = { label: limit.label, exceed };
  }
  byId('params').innerHTML = rows;
  byId('k-worst').textContent = worst ? `${worst.label} ${worst.exceed}%` : '–';
}

// Water scarcity outlook: districts in the current view (India, a state, or one district)
function renderScarcity() {
  let list = scarcityList;
  if (path.length > 0) list = list.filter(d => key(d.state) === key(path[0].name));
  if (path.length > 1) list = list.filter(d => key(d.district) === key(path[1].name));
  const district = list[0];                     // used for the reasons below when a district is open
  if (path.length > 1 && mandalScarcity.length > 0) list = mandalScarcity;   // inside a district: its mandals
  if (list.length === 0) {
    byId('s-avg').textContent = byId('s-high').textContent = byId('s-why').textContent = '–';
    byId('s-top').innerHTML = '<li>No prediction for this area</li>';
    return;
  }
  let total = 0, high = 0;
  for (const d of list) { total += d.risk_pct; if (d.risk_pct >= 75) high += 1; }
  const average = total / list.length;
  byId('s-avg').textContent = average.toFixed(1);   // a score out of 100
  byId('s-marker').style.left = average + '%'; byId('s-marker').dataset.v = average.toFixed(0);      // position on the 0-100 scale under the headline
  byId('s-high').textContent = `${high} of ${list.length}`;
  byId('s-high-label').textContent = (path.length > 1 ? 'mandals' : 'districts') + ' severe (≥ 75)';
  // The list from the API is already sorted, highest risk first
  byId('s-title').textContent = path.length > 1 ? 'Mandals most at risk' : 'Districts most at risk';
  if (district) byId('s-season').textContent = district.season.replace('-', '–');
  const d0 = path.length > 1 && district ? district : list[0];
  // Why the top district scores high, in a few numbers
  let why = `${d0.district}: monsoon ${d0.monsoon_vs_normal_pct}%`;
  if (d0.reservoir_vs_normal_pct != null) why += ` · reservoirs ${d0.reservoir_vs_normal_pct}%`;
  if (d0.stage_of_extraction != null) why += ` · groundwater use ${d0.stage_of_extraction}%`;
  byId('s-why').textContent = why;
  let html = '';
  for (const d of list.slice(0, 5)) {   // top 5
    const where = path.length > 1 ? d.mandal : (path.length > 0 ? d.district : `${d.district}, ${d.state}`);
    html += `<li><span>${escapeHtml(where)}</span>
      <span class="bar"><i style="width:${d.risk_pct}%;background:${scarcityColor(d.risk_pct)}"></i></span>
      <b>${d.risk_pct}</b></li>`;
  }
  byId('s-top').innerHTML = html;
}

// ---------- Controls ----------
// The two tabs above the hero: water quality (back to "Within limits") or scarcity
byId('modes').onclick = event => {
  const mode = event.target.dataset.mode;
  if (mode === 'scarcity') setMetric('scarcity');
  if (mode === 'quality' && metric === 'scarcity') setMetric('safe');
};

byId('metric').onchange = () => setMetric(byId('metric').value);
byId('year').onchange = show;
byId('independent').onchange = show;
byId('search').oninput = render;

// Predict again: fetch the scarcity outlook and re-run the models for the current view (path, year, independent kept)
byId('predict').onclick = () => {
  byId('predict').disabled = true;
  loadScarcity();
  show();
};

byId('basemap').onchange = () => {
  if (!streetMap) {
    streetMap = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap' });
  }
  if (byId('basemap').checked) streetMap.addTo(map);
  else streetMap.remove();
  byId('map').classList.toggle('streets', byId('basemap').checked);
};

// Download the table on screen as a CSV file
byId('download').onclick = () => {
  const params = Object.keys(limits);
  const lines = [['region', 'safe_pct', 'good_pct', 'moderate_pct', 'poor_pct', 'scarcity_score', 'anomalies', 'samples']
    .concat(params.map(p => p + '_exceed_pct'))];
  for (const r of Object.values(stats)) {
    lines.push([`"${r.name}"`, r.safe_pct, r.good_pct, r.moderate_pct, r.poor_pct,
      r.scarcity_risk ?? '', r.anomalies, r.samples].concat(params.map(p => r.exceed[p] ?? '')));
  }
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/csv' }));
  const place = path.map(p => p.name).join('_') || 'India';
  link.download = `water-quality_${place}_${byId('year').value || 'all'}.csv`;
  link.click();
};

// Breadcrumbs: go back up to India, a state, or a district
byId('crumbs').onclick = event => {
  const i = event.target.dataset.i;
  if (i != null && Number(i) < path.length) {
    path = path.slice(0, Number(i));
    show();
  }
};

// Table rows work like clicking the region on the map
byId('rows').onclick = event => {
  const row = event.target.closest('tr');
  if (row) openRegion(row.dataset.name);
};

async function loadScarcity() {
  scarcityList = await (await fetch('/api/scarcity')).json();
  renderScarcity();
  if (metric === 'scarcity') colorScarcity();
}

async function loadLists() {
  limits = await (await fetch('/api/limits')).json();
  for (const [p, limit] of Object.entries(limits)) {
    byId('metric').innerHTML += `<option value="${p}">${limit.label} over limit</option>`;
  }
  const years = await (await fetch('/api/years')).json();
  for (const year of years) byId('year').innerHTML += `<option>${year}</option>`;
  renderModels(await (await fetch('/api/model')).json());
  render();
}

// ---------- Models and evaluation ----------
// One table: the four evaluation metrics as rows, the four regions as columns. Each row is [label, API key, fallback key].
function metricTable(items, keys) {
  const head = items.map(m => `<th title="${escapeHtml(m.note)}">${m.title}</th>`).join('');
  const rows = keys.map(([label, key, alt]) => `<tr><th>${label}</th>${items.map(m => `<td>${m.metrics[key] ?? m.metrics[alt] ?? '–'}</td>`).join('')}</tr>`).join('');
  return `<table><tr><th>Metric</th>${head}</tr>${rows}</table>`;
}

function renderModels(models) {
  const { classes, regions } = models.quality;
  const quality = Object.entries(regions).map(([id, m]) => ({ title: id, note: m.trained_on, metrics: m.metrics || { Accuracy: m.test_accuracy, 'F1 (macro)': m.macro_f1, 'Recall (macro)': m.poor_recall } }));
  const scarcity = models.scarcity.results.map(r => ({ title: r.region, note: 'scarcity model', metrics: r.metrics || { Accuracy: r['model accuracy'], Recall: r['model recall'], 'ROC AUC': r['model AUC'] } }));
  byId('model-inputs').innerHTML = `Random Forest per region, own inputs → ${classes.join(' / ')}<br>` + Object.entries(regions).map(([id, m]) => `<b>${id}</b> (${m.model_inputs.length}): ${m.model_inputs.map(f => f === 'ph' ? 'pH' : f).join(', ')}`).join('<br>');
  byId('model-quality').innerHTML = metricTable(quality, [['Accuracy', 'Accuracy'], ['Precision', 'Precision (macro)'], ['Recall', 'Recall (macro)'], ['F1', 'F1 (macro)']]);
  byId('model-scarcity').innerHTML = metricTable(scarcity, [['Accuracy', 'Accuracy'], ['Precision', 'Precision'], ['Recall', 'Recall'], ['F1', 'F1']]);
}

// ---------- Independent samples ----------
function say(text, isError) {
  byId('msg').textContent = text;
  byId('msg').className = isError ? 'err' : '';
}

// A row from the form or a CSV file. Location comes from the row, or else from the selected mandal.
function toSample(row) {
  const sample = {
    state: row.state || selectedMandal?.state,
    district: row.district || selectedMandal?.district,
    mandal: row.mandal || selectedMandal?.mandal,
  };
  for (const f of FEATURES) sample[f] = row[f] || null;   // the API checks the numbers
  return sample;
}

// Simple CSV reader: first line is the header, values are separated by commas
function parseCSV(text) {
  const lines = text.trim().split(/\r?\n/).map(line => line.split(',').map(v => v.trim()));
  const header = lines.shift();
  return lines
    .filter(values => values.some(v => v !== ''))
    .map(values => Object.fromEntries(header.map((h, i) => [h, values[i]])));
}

async function submit(samples) {
  if (samples.length === 0) return say('No rows found in the file.', true);
  if (samples.some(s => !s.state || !s.district || !s.mandal)) {
    return say('Click a mandal on the map first, or include state, district and mandal columns in the CSV.', true);
  }
  // A new sample is a POST; while editing, the form's one sample replaces the old one with a PUT
  const response = await fetch(`/api/samples${editingId ? '/' + editingId : ''}?role=${role()}`, {
    method: editingId ? 'PUT' : 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(editingId ? samples[0] : samples),
  });
  const body = await response.json();
  if (!response.ok) {
    // FastAPI sends a list of problems; show the first one (a CSV upload also names the row)
    const problem = Array.isArray(body.detail) ? body.detail[0] : null;
    const row = problem && typeof problem.loc[1] === 'number' ? `Row ${problem.loc[1] + 1}, ` : '';
    if (problem) return say(`${row}${problem.loc[problem.loc.length - 1]}: ${problem.msg}`, true);
    return say(body.detail || 'Upload failed', true);
  }
  say(editingId ? `Saved changes to test ${editingId}.` : `Added ${body.added} sample${body.added > 1 ? 's' : ''} to the independent database.`);
  if (editingId) byId('sel').textContent = `Adding to ${selectedMandal.mandal}, ${selectedMandal.district}`;
  editingId = null; byId('save').textContent = 'Add sample';
  loadRecent();
  // Show the new sample: independent tests on, all years (it is dated this year), quality colours instead of scarcity
  byId('independent').checked = true;
  byId('year').value = '';
  if (metric === 'scarcity') setMetric('safe');
  show();
  return true;   // saved: the form may be cleared
}

async function loadRecent() {
  const rows = recentRows = await (await fetch('/api/independent?limit=20')).json();
  const mg = [['Na', 'Sodium'], ['HCO₃', 'Bicarbonate'], ['Hardness', 'Hardness'], ['TDS', 'Solids'], ['SO₄', 'Sulfate'], ['Cl', 'Chloride']];
  const has = v => v != null && v !== '';
  byId('recent').innerHTML = rows.map(r => {
    const rest = mg.filter(f => has(r[f[1]])).map(f => `${f[0]} ${r[f[1]]}`).join(' · ');
    const parts = [has(r.ph) && `pH ${r.ph}`, has(r.Conductivity) && `EC ${r.Conductivity} µS/cm`, rest && `${rest} mg/L`].filter(Boolean);
    const place = [r.mandal, r.district, r.state].filter(Boolean).map(escapeHtml).join(', ');
    return `<li><b>${escapeHtml(r.created_at.slice(0, 10))}</b> ${place} <button data-id="${r.id}" data-act="edit">Edit</button><button data-id="${r.id}" data-act="delete">Delete</button><br><span>${parts.join(' · ')}</span></li>`;
  }).join('');
}

// Edit puts a recent test into the form; Delete removes it (a trigger keeps a copy). The server checks the role.
byId('recent').onclick = async event => {
  const row = recentRows.find(r => r.id === Number(event.target.dataset.id)), id = row?.id;
  if (!row) return;
  if (event.target.dataset.act === 'edit') {
    editingId = id;
    selectedMandal = { state: row.state, district: row.district, mandal: row.mandal };
    for (const f of FEATURES) byId('one').elements[f].value = row[f] ?? '';
    byId('sel').textContent = `Editing test ${id}: ${row.mandal}, ${row.district}`;
    byId('save').textContent = 'Save changes';
    return;
  }
  if (!confirm(`Delete test ${id} (${row.mandal}, ${row.district})?`)) return;
  const response = await fetch(`/api/samples/${id}?role=${role()}`, { method: 'DELETE' });
  const body = await response.json();
  say(response.ok ? `Deleted test ${id}; the database trigger kept a copy in samples_deleted.` : body.detail, !response.ok);
  if (response.ok) { loadRecent(); show(); }
};

byId('one').onsubmit = async event => {
  event.preventDefault();
  if (!selectedMandal) return say('Click a mandal on the map first.', true);
  const row = Object.fromEntries(new FormData(event.target));
  if (await submit([toSample(row)])) event.target.reset();   // keep what was typed when the save failed
};

byId('csv').onchange = async event => {
  const file = event.target.files[0];
  if (file) {
    const rows = parseCSV(await file.text());
    await submit(rows.map(toSample));
  }
  event.target.value = '';
};

// ---------- Start ----------
loadLists();
loadScarcity();
loadRecent();
show();
