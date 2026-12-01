# Jalytics: project context

Everything about the project in one place: the dashboard, the ML work, the API, hosting, the decisions made so far, and
the next idea (water scarcity prediction). Written for team members, and mentors picking up the work.

Last updated: 1 December 2026 (scarcity model added).

---

## 1. What Jalytics is

Jalytics is a drinking-water quality dashboard for the **Government of India, Ministry of Jal Shakti**.

It uses groundwater samples from the Central Ground Water Board (CGWB) and shows them on a map of India. You can drill
down from state to district to mandal. For every region it shows:

- **Predicted water quality**: the share of samples a machine-learning model rates **Good / Moderate / Poor** against
  BIS IS 10500 drinking-water limits
- **Limit breaches**: the share of samples above each of 12 BIS limits (pH, TDS, hardness, sulphate, calcium,
  magnesium, chloride, fluoride, nitrate, arsenic, iron, uranium)
- **Unusual samples**: samples that look very different from the rest, flagged by an anomaly detector
- **Water scarcity score (0–100)** for the coming dry season (Nov–May), for every district and mandal in India:
  IMD rainfall, CWC reservoirs, an ML dry-season outlook and CGWB groundwater (section 9)

Anyone can also submit their own test results ("independent tests"). These are stored separately and never mixed into
the official data unless the viewer turns them on.

### Current status

| Part | Status |
|---|---|
| Dashboard (web UI) | Live. Vanilla JS + Leaflet |
| API (FastAPI) | Live on the home server |
| Database (MySQL) | Live on the home server |
| Data on the map | North (8 states) + South (5) + West & Central (6) = 19 states, 141,104 samples |
| ML models | Water quality: North, South, West + Central and East + North-East Random Forests, team chloride model, anomaly detector. Scarcity: 3 regional Random Forests |
| Public URL | https://jalytics.teentechindia.com (live) |
| East India data | Not found yet |
| Water scarcity prediction | Version 4 live (section 9): combined score, every district and mandal in India, checked against 2026 drought declarations |

---

## 2. Where everything lives

| What | Where |
|---|---|
| GitHub repo | https://github.com/theusscoder/JALYTICS (`main` branch) |
| Local project folder | `C:\Users\HP\Downloads\water-dashboard` (not a git clone, files are copied into the repo) |
| West & Central India notebook + data | `C:\Users\HP\Desktop\SDC I\` |
| Home server | Mac mini, `~/server/apps/jalytics` (a git clone of the repo) |
| Architecture diagram | `docs/architecture.svg` (and `.png`) in the repo |
| Short app context (older, dashboard only) | `CONTEXT.md` in the repo |

### Repo layout

```
JALYTICS/
├── main.py              # FastAPI app: API + serves the web page
├── offline cleaning     # raw CGWB CSVs -> samples.csv (cleaning, district name fixes, uranium units)
├── offline training       # samples.csv -> model.pkl, anomaly.pkl, model_info.json
├── samples.csv          # cleaned official data the dashboard reads (read-only)
├── model.pkl            # Random Forest, North India
├── westmodel.pkl        # Random Forest, West + Central India (from West_Central_India_Random_Forest.ipynb)
├── eastmodel.pkl        # Random Forest, East + North-East India (from East_India_Random_Forest.ipynb)
├── offline scarcity preparation     # all 641 districts: centre, area, population, CGWB groundwater, NASA POWER weather -> data/
├── offline rain preparation          # IMD gridded rainfall (data/imd/*.grd, fetch_imd.sh) -> rain per district and mandal
├── offline map preparation     # geoBoundaries ADM3 (6,813 sub-districts) -> geo/mandals.geojson
├── Scarcity_Model.ipynb # trains the 4 regional scarcity models -> scarcity/
├── data/                # census, districts, weather (NASA), groundwater (CGWB), imd_rain_*.csv, reservoirs_2026.csv
├── datasets/            # West + Central CGWB state files + East and North East India.csv (the data.csv file)
├── scarcity/            # scarcity_<region>.pkl, scarcity_predictions.csv, scarcity_info.json
├── anomaly.pkl          # Isolation Forest, all India
├── model_info.json      # scores of model.pkl
├── requirements.txt     # scikit-learn pinned to 1.9.1 (the .pkl files need it)
├── api/                 # teammate Priyanshu's first API + his model (chloride class)
├── geo/                 # map boundaries: states, districts, mandals (GeoJSON)
├── static/              # web page (index.html, app.js, style.css) + data files
│   ├── north_india_groundwater_quality.csv
│   ├── south_india_clean.csv
│   ├── southmodel.pkl   # Random Forest from TheFinalOne.ipynb (South India)
│   └── independent_template.csv
└── docs/architecture.svg
```

---

## 3. How the pieces fit

```
 DATA (CGWB CSVs)            BUILD (offline, Python)              SERVER (FastAPI)                 BROWSER
 ─────────────────           ───────────────────────              ────────────────                 ───────
 North India CSV  ─┐
 South India CSV  ─┼─► offline cleaning ─► samples.csv ─────────► main.py ── HTTP / SSE ───────► index.html + app.js
 datasets/*.csv   ─┘                          │                    │  scores each region            (Leaflet map)
                                              ▼                    │  with the right model
                                       offline training ─► model.pkl ┤
 TheFinalOne.ipynb ─────────────────────────► southmodel.pkl ──────┤
 Priyanshu's notebook ──────────────────────► api/model.pkl ───────┤
                                                                   ▼
 geo/*.geojson ─────────────────────────────────────────────────► /geo        MySQL (independent tests)
```

Simple rules the project follows:
- The **official data is read-only**. Public submissions go only to MySQL.
- **Models are trained offline** (notebooks / `offline training`) and saved as `.pkl` files. The server only loads them.
- **No model or region picker in the UI.** All data loads together, and the server picks the right model for each state.

---

## 4. Data

### Source

CGWB groundwater quality data, one file per region or state, all in the same format: about 46 columns, one row per
well per sampling date. Each row has location columns (State, District, Tehsil, Block, Station, Latitude, Longitude),
the date, and chemical readings (pH, EC, TDS, calcium, magnesium, sodium, bicarbonate, chloride, sulphate, fluoride,
nitrate, iron, arsenic, uranium and more).

| Region | File(s) | Raw samples | In the dashboard? |
|---|---|---|---|
| North India: Punjab, Haryana, UP, J&K, HP, Delhi, Uttarakhand, Chandigarh | `static/north_india_groundwater_quality.csv` | 25,757 | Yes |
| South India: AP, Telangana, Karnataka, Kerala, Tamil Nadu | `static/south_india_clean.csv` (already cleaned in `TheFinalOne.ipynb`) | 45,349 | Yes |
| West: Gujarat, Maharashtra, Rajasthan, Dadra & Nagar Haveli | `datasets/*.csv` | 40,575 | Yes |
| Central: Madhya Pradesh, Chhattisgarh | `datasets/*.csv` | 29,580 | Yes |
| East India | None found (searched the repo, all team repos and this laptop) | – | No |

### Cleaning (`offline cleaning`, same rules as `TheFinalOne.ipynb`)

- Text readings ("BDL" etc.) become missing values
- Impossible values are removed: pH 0 or below 2.5, negative readings, a reading of exactly 0 for Ca, Mg, Na, hardness
  or bicarbonate, and chloride or sulphate above 5000 while EC is below 5000
- Duplicate rows (same well, same date) are removed
- South India only: wells with coordinates outside the region are dropped, plus two corrupted stations
- District names are mapped to the 2011 district map (`ALIASES`, e.g. Gurugram → Gurgaon). 402 of 419 districts match.
  The others were created after 2011 (or are Daman / Diu) and show grey.
- Uranium is converted from µg/L to mg/L for the South and West/Central files (see below)
- Wells with "-" as tehsil and block are kept for their district, under the mandal "Not recorded"

Result: `samples.csv` has **141,104 rows, 19 states, 2000–2024**.

### Known data problems

- **No Fluoride or Nitrate readings** in any source file. They always show "no data". These matter a lot for Jal
  Shakti, so a source with them would be the most valuable addition.
- **Uranium units differ between files (fixed, but confirm with CGWB).** The North file is in mg/L. The South and
  West/Central files are in µg/L: Maharashtra's *median* would otherwise be 0.8 mg/L (27× the limit) and Karnataka's
  maximum 2,429 mg/L. `offline cleaning` divides those by 1000. After the fix, 2.6% of samples are above the 0.03 mg/L
  limit, mostly in Punjab and Haryana (known hotspots).
- **TDS is sparse** (about 1,200 readings).
- **Map boundaries** are public community data (datameet 2011 districts; mandals from geoBoundaries ADM3, 6,813 sub-districts from the Local Government Directory, 2018), **not
  Survey of India approved**. Mandal names in the samples are matched to the map for 74% of mandals (85% of samples).

---

## 5. ML part

### The label (same in every model except the chloride one)

The labels follow the BIS IS 10500 limits:

| Reading (mg/L) | Acceptable | Permissible |
|---|---|---|
| Total hardness | 200 | 600 |
| Calcium | 75 | 200 |
| Magnesium | 30 | 100 |
| Sulphate | 200 | 400 |
| Chloride | 250 | 1000 |

- **Good**: every reading is within the acceptable limit
- **Poor**: at least one reading is above the permissible limit
- **Moderate**: everything else

The models only get **4 cheap field readings: pH, EC (conductivity), sodium and bicarbonate**. They learn to predict
the label, which is built from the other 5 readings. Train and test are **split by well**, so a well is never in both
and the score shows how the model does on wells it has never seen.

### Models

| Model file | Region | Made in | Algorithm | Test results |
|---|---|---|---|---|
| `static/southmodel.pkl` | South India | `TheFinalOne.ipynb` | Random Forest, 300 trees | accuracy 0.879, macro F1 0.867, Poor recall 0.904 |
| `model.pkl` | North India | `offline training` (same method) | Random Forest, 300 trees | accuracy 0.828, macro F1 0.829, Poor recall 0.935 |
| `westmodel.pkl` | West + Central India (6 states) | `Desktop\SDC I\West_Central_India_Random_Forest.ipynb` | Random Forest, 300 trees | accuracy 0.897, macro F1 0.89, Poor recall 0.92 (saved compressed, 21 MB) |
| `eastmodel.pkl` | East + North-East India (9 states) | `East_India_Random_Forest.ipynb` (project root) | Random Forest, 300 trees | accuracy 0.889, macro F1 0.84, Poor recall 0.89 (14,859 rows, 4,444 wells; saved compressed, 6 MB) |
| `scarcity/scarcity_<region>.pkl` | North, South, West + Central, East | `Scarcity_Model.ipynb` | Random Forest, 300 trees each | see section 9 |
| `api/model.pkl` (Priyanshu) | North India | `North_India_Groundwater_Simplified_ML_Deployment.ipynb` | Logistic Regression, 9 inputs | accuracy 0.940, macro F1 0.873. Predicts **chloride class only** (≤250 / ≤1000 / >1000 mg/L) |
| `anomaly.pkl` | All India | `offline training` | Isolation Forest | flags about 4–5% of samples as unusual |

- "Poor recall" is the most important number for drinking water: the share of truly unsafe samples the model catches.
- For every model, **EC is the most important input** (about 0.6), then sodium.
- Priyanshu's model was first thought to contain East India data. It doesn't: its stored training statistics match the
  North India data exactly.

### Notebooks

| Notebook | Where | What |
|---|---|---|
| `TheFinalOne.ipynb` | `static/` (not in git) | South India: cleaning, labels, 7 models compared, Random Forest chosen, anomaly detection |
| `North_India_Groundwater_Simplified_ML_Deployment.ipynb` | `static/` (not in git) | North India: chloride-class Logistic Regression (Priyanshu's model) |
| `West_Central_India_Random_Forest.ipynb` | `Desktop\SDC I\` | West + Central India Random Forest, written in **basic Python only** (plain loops and `if`s), runs in VS Code with Anaconda |
| `Scarcity_Model.ipynb` | repo root | The 4 regional scarcity models (section 9), same basic style |

### LSTM: considered, not recommended for this task

- An LSTM is for **sequences**. Our model rates **one sample at a time** from 4 numbers, so there is no sequence.
- On table-style data like this, Random Forest and gradient boosting usually beat neural networks. They are also faster
  and easier to explain to a ministry ("300 decision trees voting on BIS limits").
- An LSTM *could* make sense for **forecasting**, e.g. "will this well turn Poor next year?". But wells are measured
  only about once a year (median 8 readings per well). 2,099 wells have 15 or more yearly readings, enough to try it.
- Suggested order: first a Random Forest forecaster that uses each well's recent history, then try an LSTM only if
  it clearly beats that. See also section 9, where the time-series data is richer.

### Retraining

```bash
python offline cleaning     # rebuild samples.csv from all source CSVs
python offline training       # retrain model.pkl + anomaly.pkl, write model_info.json
python offline scarcity preparation     # district population + weather (downloads are cached in data/weather/)
# then run Scarcity_Model.ipynb top to bottom (writes scarcity/)
```

---

## 6. API part (`main.py`, FastAPI, about 255 lines)

### How scoring works

For each region the server takes that region's samples and does the following:
1. Picks the model by region (`region()` in `main.py`): **`southmodel.pkl`** for AP, Telangana, Karnataka, Kerala,
   TN and Puducherry; **`westmodel.pkl`** for Gujarat, Maharashtra, Rajasthan, Dadra & Nagar Haveli, Goa, Daman & Diu,
   MP and Chhattisgarh; **`eastmodel.pkl`** for Odisha, West Bengal, Bihar, Jharkhand and the North-East;
   **`model.pkl`** for the rest. Each model is given the column names it was trained with.
2. Fills missing readings with medians, then predicts Good / Moderate / Poor for every sample
3. Runs the anomaly detector and the team chloride model, and looks up the scarcity risk
   (district: its own prediction; state: the average of its districts; mandal: none)
4. Works out, for each BIS parameter, the mean reading and the % of samples above the limit
5. Sends one JSON row for that region to the browser straight away (Server-Sent Events), so the map fills in region by
   region

### Endpoints

| Endpoint | Returns |
|---|---|
| `GET /api/stream/{state\|district\|mandal}?state=&district=&year=&independent=` | A stream: one row per region, then a `done` event |
| `GET /api/limits` | BIS IS 10500 limits (`LIMITS` in `main.py`) |
| `GET /api/years` | Years present in the data |
| `GET /api/model` | Name, method, training data and scores of each model (quality, chloride and scarcity) |
| `GET /api/scarcity` | Scarcity risk next year for every district, highest first (feeds the "Water scarcity outlook" panel) |
| `GET /api/independent?limit=20` | Latest public submissions |
| `POST /api/samples` | Adds public test results: a JSON list (1–10,000) of `{state, district, mandal, ph, Conductivity, Sodium, Bicarbonate, Hardness, Solids, Sulfate, Chloride}`. Readings are optional, must be ≥ 0, and pH must be 0–14 |
| `GET /geo/*.geojson`, `GET /` | Map boundaries and the web page |

Example row from the live stream (trimmed):

```json
{"name": "Telangana", "samples": 5072, "independent": 0,
 "good_pct": 15.0, "moderate_pct": 63.3, "poor_pct": 21.7, "safe_pct": 78.3,
 "chloride_above_pct": 2.4, "scarcity_risk": 28.1, "anomalies": 53, "ph": 7.7, "tds": 887, "conductivity": 1448,
 "exceed": {"ph": 3.5, "Hardness": 16.7, "...": "..."},
 "mean":   {"ph": 7.7, "...": "..."},
 "tested": {"ph": 5069, "...": "..."}}
```

`safe_pct` = 100 − `poor_pct` (within permissible limits).

### Database

- **MySQL only** (the team decided against SQLite). The code uses SQLAlchemy and PyMySQL, and the connection comes
  from the `DATABASE_URL` environment variable. The app refuses to start without it.
- One table, `samples`: id, state, district, mandal, the 8 readings and created_at. It is created automatically on first
  start.
- Example: `DATABASE_URL=mysql+pymysql://jalytics:PASSWORD@127.0.0.1:3306/jalytics?charset=utf8mb4`

### Earlier API (`api/`)

Priyanshu's first standalone `POST /predict` API: 9 inputs, returns the chloride class. It is kept for reference;
the dashboard uses his model directly.

---

## 7. Dashboard (web UI)

**Stack:** plain HTML + **vanilla JavaScript** + Leaflet (from a CDN). No framework and no build step. The team tried
React and went back to vanilla on purpose, to keep the code easy to read.

Files: `static/index.html`, `static/app.js`, `static/style.css`.

### Features

- **Map:** India map, drill-down state → district → mandal, breadcrumbs, and colours that fill in live as results stream
  in
- **Map views:**
  - Within permissible limits (model)
  - Predicted Poor (model)
  - Chloride above permissible (team model)
  - Water scarcity risk, coming dry season (model): every district in India; green < 25%, red ≥ 75%
  - % exceeding each of the 12 BIS limits
- **Filters:** year (2000–2024), include independent tests, street map background (OpenStreetMap), region search
- **Water scarcity outlook panel** (always visible): average risk, districts at high risk (≥ 60%), top 5 most at risk
  for the current view, and a button to colour the map by scarcity
- **KPI cards:** regions, samples, within-limits % with the Good / Moderate / Poor split, worst parameter, unusual
  samples
- **Region table:** sorted worst-first. Clicking a row works like clicking the map.
- **Tooltips:** class split, chloride, scarcity risk, unusual samples, pH / TDS / EC, and the top 3 broken limits
- **Panels:** parameter summary (BIS limit, mean, % exceeding), About the models, recent independent submissions
- **Output:** CSV download of the table, print report
- **Data entry:** add-test form for a selected mandal, and a CSV upload with a template
- **Footer:** disclaimer naming the data (CGWB), the limits (BIS IS 10500:2012), and that predictions are indicative

`app.js` is written in a **simple style**: plain named functions, `if` statements instead of nested shortcuts,
and English comments. It was tested end to end with a browser script (drill-down, every view, search, year filter,
CSV, breadcrumbs, tooltips).

---

## 8. Hosting and operations

### Home server (Mac mini, 8 GB)

| Piece | Details |
|---|---|
| App | `~/server/apps/jalytics`, Python 3.11 venv (`.venv`, made with uv) |
| App service | launchd `com.jalytics.app` runs `run.sh`, which loads `app.env` (chmod 600, holds `DATABASE_URL`) and starts uvicorn on port 8400, loopback only |
| MySQL | Homebrew MySQL, `brew services`, `127.0.0.1:3306`, database `jalytics`, small memory settings. Root password in `~/.jalytics-mysql-root` (chmod 600) |
| Public access | launchd `com.jalytics.tunnel`: a Cloudflare **quick tunnel** (`*.trycloudflare.com`). The link changes whenever it restarts, and Cloudflare deletes these tunnels after a while. |
| Temporary workaround | Since 29 Nov 2026, macOS has had a bug that runs out of local network ports after about 49 days of uptime. Until the next reboot, the app listens on `::1`, and `com.jalytics.dbrelay` (`dbrelay-temp.py`) relays MySQL. **After a reboot, restore `run.sh.bak-20261129`, remove `com.jalytics.dbrelay`, and restart the app.** |

**Caching:** the site is behind Cloudflare, which caches `.js` and `.css`. `index.html` links them as
`app.js?v=...` and `style.css?v=...`: **bump the `?v=` value whenever you change either file**, or visitors get the
old copy. The server also sends `Cache-Control: no-cache` for the page, JS and CSS.

**Update the live site:**
```bash
cd ~/server/apps/jalytics && git pull && launchctl kickstart -k gui/$(id -u)/com.jalytics.app
```

**Get the current temporary link:**
```bash
grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' ~/server/apps/jalytics/logs/tunnel.log | tail -1
```
If the link is dead (log says "Tunnel not found"), run `launchctl kickstart -k gui/$(id -u)/com.jalytics.tunnel` to get
a new one.

**Permanent domain (pending, owner action):** in Cloudflare Zero Trust → Networks → Tunnels → the `sutra` tunnel
(teentechindia account, already running on the Mac) → Public Hostname → add `jalytics.teentechindia.com` →
`HTTP localhost:8400`. After that the quick tunnel can be removed.

### Running on a laptop

```bash
pip install -r requirements.txt
export DATABASE_URL=mysql+pymysql://jalytics:PASSWORD@127.0.0.1:3307/jalytics   # needs a MySQL
uvicorn main:app --reload        # http://localhost:8000
```
On the main dev laptop, a private MySQL lives in `C:\Users\HP\dev\mysql-jalytics` (port 3307, not a Windows service,
start it by hand). The project `.env` holds its URL. It is optional and only needed to test locally.

---

## 9. Water scarcity score (version 4, checked against 2026 reality)

> Status: **live on the home server** (not pushed to GitHub). Covers every district (587) and every mandal / tehsil
> (6,347) in India for the dry season **Nov 2026 – May 2027**.

### How we got here (what went wrong in earlier versions)

| Version | Idea | Why it was not good enough |
|---|---|---|
| 1 | Forecast *unsafe* water from quality data | It measured water quality, not water running out. It could not see a failed monsoon (e.g. Telangana 2026). |
| 2 | Random Forest forecasting a "drought dry season" from NASA POWER rainfall and soil moisture | NASA's reanalysis rainfall was badly wrong for 2026 in several states: Punjab +10% vs −37% real, Haryana +11% vs −21%, Rajasthan −7% vs −23%. |
| 3 | Same model with **IMD** gauge-based rainfall | Rainfall now matched reality, but the target was still NASA's *modelled* soil moisture. Forecasts could contradict the rain: Fatehgarh Sahib −71% rain → low risk; The Dangs +58% rain → high risk. It also ignored reservoirs. |
| **4** | **Combined score from measured indicators + the forecast**, like the Government's *Manual for Drought Management* | Matches the 2026 drought declarations (AUC 0.91, below) |

### The score (0–100)

| Indicator | Weight | 0 = no stress | 1 = severe | Source |
|---|---|---|---|---|
| Monsoon rain vs normal | 40% | normal or above | −60% or worse | IMD 0.25° gridded rainfall, per district / mandal (`offline rain preparation`) |
| Reservoir storage vs normal | 30% | normal or above | −60% or worse | CWC bulletin, 8 Oct 2026, by state (`data/reservoirs_2026.csv`) |
| Dry-season drought outlook | 20% | 0% | 100% | Random Forest per region (`Scarcity_Model.ipynb`, steps 1–6) |
| Groundwater stress | 10% | stage of extraction ≤ 60% | ≥ 100% (over-exploited) | CGWB 2025 |

- If a state has no reservoir figure, the other weights are scaled up to 100%.
- Bands: below 25 low, 25–50 moderate, 50–75 high, 75+ severe.
- **Mandals** use their own IMD monsoon rainfall; the other indicators come from their district or state.

### Rainfall check (2026 monsoon, % from normal, by state)

| State | Reported (IMD via news) | IMD grid (ours) | NASA (old) |
|---|---|---|---|
| Punjab | −37 | −37 | +10 |
| Haryana | −21 | −17 | +11 |
| Rajasthan | −23 | −21 | −7 |
| Telangana | −24 | −22 | −25 |
| Andhra Pradesh | −33 | −24 | −13 |
| Karnataka | −34 | −31 | −38 |
| Maharashtra | −23 | −21 | −20 |
| Tamil Nadu | −24 | −31 | −29 |
| Gujarat | −12 | −7 | −20 |
| Bihar | −32 | −19 | −8 |
| Odisha | +22 | +25 | +21 |
| Uttar Pradesh | +7 | +14 | +27 |
| Meghalaya | −60 | −22 | −4 |

Mean error: **IMD 6.9 points, NASA 15.6**. Correlation with reported: **IMD 0.89, NASA 0.57**. The Northeast is still
under-counted: our "normal" is 2000–2025 (IMD uses 1971–2020), and the real-time grid has few gauges there.

### Check against what happened in 2026 (state averages)

| State | Score | Monsoon (IMD grid) | Reservoirs vs normal | Officially declared drought |
|---|---|---|---|---|
| Tamil Nadu | 61.9 | −32% | −51% | not declared (north-east monsoon also −15%) |
| Telangana | 60.0 | −24% | −49% | **yes** |
| Andhra Pradesh | 58.5 | −28% | −56% | **yes** (21 of 28 districts) |
| Karnataka | 57.1 | −35% | −28% | **yes** (217 of 240 taluks) |
| Maharashtra | 55.9 | −29% | – | **yes** (265 of 358 talukas) |
| Punjab | 51.7 | −40% | −25% | no (canals + over-exploited groundwater) |
| Rajasthan | 51.3 | −23% | −35% | **yes** (14 districts) |
| Gujarat | 31.9 | −13% | normal (Sardar Sarovar full) | **yes**, but only 4 districts. Our high ones: Jamnagar, Banaskantha, Porbandar |
| Bihar | 23.3 | −19% | near normal | no |
| Madhya Pradesh | 16.3 | −3% | normal | no |
| Uttar Pradesh | 6.5 | +15% | +21% | no |
| Odisha | 5.3 | +25% | +14% | no (wettest monsoon in 20 years) |

- The score separates the drought-declared states from the others with **AUC 0.91**. No state with a normal or surplus
  monsoon scores above **20**.
- Highest districts: Solapur (86), Thanjavur (84), Jalor (84), Ahmadnagar (83), Chikkaballapura (80).
- **Andhra Pradesh is not in surplus in 2026.** The July "+21% reservoirs" figure came before a failed August and
  September; by October its reservoirs were −56% and 21 of 28 districts had declared drought. Inside AP, the north
  coast and the Godavari delta score low (Srikakulam 27, Vizianagaram 33, East Godavari 35), while Rayalaseema scores as
  high as Telangana (YSR 70, Prakasam 67, Kurnool 64).

### The forecast model inside the score (steps 1–6 of the notebook)

- **Model:** one Random Forest per region (North, South, West + Central, East)
- **Target:** whether the coming dry season (Nov–May) will be among the district's driest 20% for soil moisture
- **Training:** monsoon years 2000–2015; tested on 2016–2025
- **Inputs:**
  - IMD monsoon and October rain vs normal
  - NASA soil moisture (October and last summer) and heat
  - normal rainfall
  - CGWB groundwater
  - population density
- **Results:** recall 0.72–0.88, AUC 0.88–0.97

### Sources

- **Rainfall:** IMD gridded rainfall (imdpune.gov.in; 2000–2025 archive, June–October 2026 real-time)
- **Soil moisture and heat:** NASA POWER (GWETROOT, T2M_MAX)
- **Groundwater:** CGWB Dynamic Ground Water Resources 2022–2025 (Esri India Living Atlas)
- **Reservoirs:** CWC bulletin of 8 October 2026 (via FarMart research report). States without a figure are left out of the 30%.
- **Population:** Census 2011
- **Drought declarations:** Down To Earth (8 Oct and 23 Nov 2026)
- **State monsoon figures:** FarMart, Asianet, SANDRP

### Limits and next steps

1. **Reservoirs:** add the latest CWC weekly bulletin, for all states (the PDFs are at rsms.cwc.gov.in, but no
   listing was found)
2. **Groundwater levels:** CGWB / India-WRIS wells; they would show this year's fall (Telangana's 3 m drop), which
   the stage of extraction does not
3. **Northeast rainfall normals:** use IMD's 1971–2020 normals instead of our 2000–2025 average
4. **Update every October:** run `fetch_imd.sh`, `offline rain preparation`, `offline scarcity preparation`, update `data/reservoirs_2026.csv`,
   then re-run the notebook

---

## 10. Decisions and preferences so far

- **Keep the code simple and easy to reproduce.** Basic syntax in notebooks; plain functions in JS and Python.
- **Vanilla JS, not React**, for the dashboard (tried React, reverted).
- **MySQL only** for the database, no SQLite.
- **No model or region selector**: all data loads together, and the right model is picked per state.
- **Architecture diagram stays plain and simple** (light, no glossy graphics, no tunnel or infra details).
- The teammate's model and earlier API (`api/`) are kept and credited, not overwritten.

## 11. Open tasks

1. Set up `jalytics.teentechindia.com` (Cloudflare setting, owner action)
2. Find **East India** data (and any source with fluoride / nitrate)
3. Scarcity: add groundwater-level / extraction data and a real availability target (section 9)
4. Confirm the uranium units with CGWB
5. After the next Mac reboot, remove the temporary port-bug workaround (section 8)
6. Replace the map boundaries with Survey of India-approved ones before any official use
