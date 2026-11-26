import { useState } from 'react';
import { postSamples } from './api.js';

const FEATURES = ['ph', 'Conductivity', 'Sodium', 'Bicarbonate', 'Hardness', 'Solids', 'Sulfate', 'Chloride']; // keep in sync with main.py

function parseCSV(text) {
  const [head, ...lines] = text.trim().split(/\r?\n/).map(l => l.split(',').map(s => s.trim()));
  return lines.filter(l => l.some(Boolean)).map(l => Object.fromEntries(head.map((h, i) => [h, l[i]])));
}

// Add one sample (form) or many (CSV) for the selected mandal
export default function AddSamples({ selected, onAdded }) {
  const [msg, setMsg] = useState({ text: '', err: false });
  const say = (text, err) => setMsg({ text, err });

  // Location comes from the row if it has one, otherwise from the selected mandal
  const toSample = row => ({
    state: row.state || selected?.state,
    district: row.district || selected?.district,
    mandal: row.mandal || selected?.mandal,
    ...Object.fromEntries(FEATURES.map(f => [f, row[f] || null])),
  });

  async function submit(samples) {
    if (!samples.length) return say('No rows found in the file.', true);
    if (samples.some(s => !s.state || !s.district || !s.mandal)) {
      return say('Click a mandal on the map first, or include state, district and mandal columns in the CSV.', true);
    }
    const { ok, body } = await postSamples(samples);
    if (!ok) {
      const d = Array.isArray(body.detail) ? body.detail[0] : null;
      return say(d ? `Row ${d.loc[1] + 1}, ${d.loc.at(-1)}: ${d.msg}` : body.detail || 'Upload failed', true);
    }
    say(`Added ${body.added} sample${body.added > 1 ? 's' : ''} to the independent database.`);
    onAdded();
  }

  async function onSubmit(e) {
    e.preventDefault();
    const form = e.target;
    if (!selected) return say('Click a mandal on the map first.', true);
    await submit([toSample(Object.fromEntries(new FormData(form)))]);
    form.reset();
  }

  async function onFile(e) {
    const input = e.target, file = input.files[0];
    if (file) await submit(parseCSV(await file.text()).map(toSample));
    input.value = '';
  }

  return (
    <section id="add">
      <h2>Add independent test results</h2>
      <p id="sel" className={selected ? 'on' : ''}>
        {selected ? `Adding to: ${selected.mandal}, ${selected.district}, ${selected.state}`
          : 'Open a district and click a mandal to add tests for it.'}
      </p>
      <form onSubmit={onSubmit}>
        <div id="fields">
          {FEATURES.map(f => (
            <label key={f}>{f.replace('_', ' ')}
              <input name={f} type="number" step="any" min="0" max={f === 'ph' ? 14 : undefined} /></label>
          ))}
        </div>
        <button>Add sample</button>
      </form>
      <p className="hint">Or upload many samples as a CSV (<a href="/independent_template.csv" download>template</a>).
        Rows without state, district and mandal go to the selected mandal.</p>
      <input type="file" accept=".csv" onChange={onFile} />
      <p id="msg" className={msg.err ? 'err' : ''}>{msg.text}</p>
    </section>
  );
}
