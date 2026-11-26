# Jalytics: app context

A drinking-water quality dashboard for the Ministry of Jal Shakti. It shows groundwater samples from the
Central Ground Water Board (CGWB) on a map of India. You can drill down from state to district to mandal.
For each region the map shows the BIS IS 10500 limits being exceeded and a machine-learning grade:
Good / Moderate / Poor.

Live site: https://jalytics.teentechindia.com (hosted on a home server through a Cloudflare tunnel).

## Design rules
- Keep it simple and easy to reproduce. The backend is one FastAPI file (`main.py`, about 190 lines).
  The frontend is a small React app (`frontend/`, Vite + react-leaflet, about 400 lines in 10 files).
  `npm run build` writes `frontend/dist`, which is committed and served by FastAPI, so the server needs no Node.
- Prefer plain HTML (`<select>`, `<details>`, `window.print()`) over JS.
- The official data (`samples.csv`) is read-only. Public submissions go to MySQL (`DATABASE_URL`, table `samples`).

## Data flow
```
static/north_india_groundwater_quality.csv  ─┐
static/south_india_clean.csv (notebook out) ─┼─ offline cleaning ─> samples.csv ─┐
datasets/*.csv (optional, more CGWB files)  ─┘                                    │
                                                                                  ├─ main.py ── SSE ──> React app (frontend/dist)
                                          MySQL (independent samples) ────────────┘
samples.csv ── offline training ─> model.pkl, anomaly.pkl, model_info.json ─────────┤
static/southmodel.pkl (from TheFinalOne.ipynb) ───────────────────────────────────┘
geo/{states,districts,mandals}.geojson ── served at /geo
```

- **samples.csv**: 70,952 rows, 13 states (8 in the North, 5 in the South), 2000–2024. It has columns state,
  district, mandal, year, station, and the readings ph, Hardness, Solids (TDS), Sulfate, Conductivity, Fluoride,
  Nitrate, Arsenic, Iron, Uranium, Chloride, Sodium, Bicarbonate, Calcium and Magnesium. The source files have
  no Fluoride or Nitrate readings, so those always show "no data".
- **Cleaning** in `offline cleaning` follows `TheFinalOne.ipynb`: impossible values are set to NaN, duplicates
  are dropped, and South India wells outside 8–20°N / 74–85°E are dropped. `ALIASES` maps data district
  names to the 2011 district map.

## Models
| File | Used for | Trained on | Scores (test split, grouped by station) |
|---|---|---|---|
| `static/southmodel.pkl` | AP, Telangana, Karnataka, Kerala, TN, Puducherry | South India, 26,325 rows (notebook) | accuracy 0.879, macro F1 0.867, Poor recall 0.904 |
| `model.pkl` | the rest of India | North India, 18,885 rows (`offline training`) | accuracy 0.828, macro F1 0.829, Poor recall 0.935 |
| `anomaly.pkl` | "unusual samples" flag | all of India | Isolation Forest, contamination 0.05 |
| `api/model.pkl` (team, Priyanshu) | chloride class per region (`chloride_above_pct`) | North India notebook, chloride ≤250 / ≤1000 / >1000 | Logistic Regression, accuracy 0.940, macro F1 0.873 |

- Both Random Forests take **pH, EC, Sodium and Bicarbonate** and predict a class.
  - **Good**: hardness ≤200, Ca ≤75, Mg ≤30, SO4 ≤200 and Cl ≤250 (BIS acceptable).
  - **Poor**: any of hardness >600, Ca >200, Mg >100, SO4 >400 or Cl >1000 (above BIS permissible).
  - **Moderate**: everything in between.
- `main.py` picks the model by state (the `SOUTH` set), so the UI has no model selector.
- The South model expects the full CGWB column names, so `predict()` renames columns to each model's
  `feature_names_in_`.
- Missing readings are filled with medians before scoring.

## API (main.py)
| Endpoint | Returns |
|---|---|
| `GET /api/stream/{state\|district\|mandal}?state=&district=&year=&independent=` | Server-Sent Events, one row per region: `samples`, `good_pct`, `moderate_pct`, `poor_pct`, `safe_pct` (= 100 − poor), `anomalies`, plus `exceed`, `mean` and `tested` per parameter. Ends with a `done` event. |
| `GET /api/limits` | BIS IS 10500:2012 permissible limits (`LIMITS` in main.py) |
| `GET /api/years` | the years present in samples.csv |
| `GET /api/model` | `{north: info, south: info}` |
| `GET /api/independent?limit=20` | latest public submissions |
| `POST /api/samples` | JSON list (1–10,000) of `{state, district, mandal, ph, Conductivity, Sodium, Bicarbonate, Hardness, Solids, Sulfate, Chloride}`. Readings are optional and must be ≥0; pH must be 0–14. |

## Frontend features (frontend/src)
- **Map views:** within limits, Predicted Poor, or % exceeding each BIS limit.
- **Filters:** year, the "include independent tests" toggle, an optional OSM basemap, and region search.
- **Summary cards (KPIs):** regions, samples, within-limits % with the class split, worst parameter, and unusual samples.
- **Tooltips:** class split and the top 3 exceeded parameters.
- **Side panels:** parameter summary against BIS limits, About the model, and recent submissions.
- **Output:** CSV download and a print report.
- **Data entry:** a form and a CSV upload (`frontend/public/independent_template.csv`).

## Map boundaries (geo/)
- `states.geojson` and `districts.geojson` come from datameet/maps (states, 2011 census districts). Telangana's
  10 districts were moved from Andhra Pradesh by hand.
- `mandals.geojson` comes from geohacker/india taluks, which are older and coarser than today's mandals.
- These are not Survey of India-approved. Swap in official boundaries for government use.

## Run locally
```bash
pip install -r requirements.txt
export DATABASE_URL=mysql+pymysql://jalytics:PASSWORD@127.0.0.1:3306/jalytics   # MySQL is required
uvicorn main:app --reload            # http://localhost:8000
cd frontend && npm install && npm run dev    # UI dev server on :5173 (npm run build to ship)
# to rebuild the data and models:
python offline cleaning && python offline training
```

## Hosting (home server, Mac mini)
- Code is in `~/server/apps/jalytics` (a git clone of this repo) with a `.venv` made by uv (Python 3.11).
- MySQL (Homebrew, `brew services`) on `127.0.0.1:3306`, database `jalytics`. `app.env` (chmod 600, not in git) holds `DATABASE_URL`.
- launchd `com.jalytics.app` runs `run.sh` (loads app.env, starts uvicorn on `127.0.0.1:8400`). Logs are in `~/server/apps/jalytics/logs/`.
- Public URL: Cloudflare tunnel public hostname `jalytics.teentechindia.com` → `http://localhost:8400`.
- To update: `cd ~/server/apps/jalytics && git pull && launchctl kickstart -k gui/$(id -u)/com.jalytics.app`

## Other folders
- `api/` is a teammate's earlier standalone `/predict` API (9 features, its own model.pkl). The
  dashboard doesn't use it.
- East India: no data yet. Drop CGWB CSVs into `datasets/`, run `python offline cleaning`; non-South states are scored by `model.pkl`.
- The notebooks (`TheFinalOne.ipynb` and the North India one) stay out of git (the `.gitignore` excludes
  `*.ipynb`).
