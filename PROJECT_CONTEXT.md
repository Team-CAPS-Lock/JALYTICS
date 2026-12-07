# Jalytics: project context

Everything about the project in one place: the dashboard, the ML work, the API, hosting, the decisions made so far, and
the water scarcity score. Written for team members, and mentors picking up the work.

Last updated: 5 December 2026 (project reorganised, all data in MySQL, live predictions, new UI, /data explorer).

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
| Dashboard (web UI) | Live. Vanilla JS + Leaflet + Pico CSS (side panel) |
| API (FastAPI) | Live on the home server |
| Database (MySQL) | Live on the home server. Holds all the data the server uses (section 6) |
| Data on the map | 171,513 official samples, 28 states / union territories (North, South, West + Central and East + North-East), 2000-2025 |
| ML models | Water quality: 4 regional Random Forests (one per teammate, kept original) + anomaly detector. Scarcity: 4 regional Random Forests, predicted live on every request |
| Public URL | https://jalytics.teentechindia.com (live) |
| Data explorer | https://jalytics.teentechindia.com/data (every data file: preview, search, download) |
| Water scarcity prediction | Version 4 live (section 9): combined score, every district and mandal in India, checked against 2026 drought declarations |

---

## 2. Where everything lives

| What | Where |
|---|---|
| GitHub repo | https://github.com/theusscoder/JALYTICS (`main` branch) |
| Local project folder | `C:\Users\HP\Downloads\water-dashboard` (not a git clone, files are copied into the repo) |
| Home server | Mac mini, `~/server/apps/jalytics` (files are copied there over SSH, see section 8) |
| Data files (public) | https://jalytics.teentechindia.com/data |
| Diagrams | `docs/`: architecture (SVG + PNG), ER diagram, database schema, repository structure (PNG) |

### Repo layout

The offline build steps (cleaning the raw CGWB files into `data/samples.csv`, building the mandal map, preparing the scarcity inputs, retraining the North model, computing the evaluation metrics) are kept by the team outside this repository. The repository contains everything needed to run the app: `main.py`, `load_db.py`, `models/`, `data/`, `geo/`, `static/` and `notebooks/`.

```
JALYTICS/
├── main.py                 # FastAPI app: API, live predictions, serves the web page and /data
├── load_db.py              # builds MySQL from dbms.sql and fills it (run after setting up MySQL and after data changes)
├── dbms.sql                # 11 tables in third normal form, stored procedure update_sample, trigger samples_before_delete
├── requirements.txt        # scikit-learn pinned to 1.9.1 (the .pkl files need it)
├── models/
│   ├── north_model.pkl, south_model.pkl, west_model.pkl, east_model.pkl   # regional water-quality models, own inputs each
│   ├── quality_models.json # describes each quality model: states, inputs, feature importance, scores
│   ├── anomaly.pkl         # Isolation Forest, all India
│   ├── scarcity_north/south/west/east.pkl   # the four scarcity Random Forests
│   └── scarcity_info.json  # scarcity model description (loaded into MySQL)
├── notebooks/
│   ├── North_India_Model.ipynb           # North India: last section trains models/north_model.pkl
│   ├── West_Central_India_Random_Forest.ipynb   # West + Central India: trains models/west_model.pkl
│   ├── Scarcity_Model.ipynb              # trains the 4 scarcity models and saves their inputs
│   ├── East_India_Random_Forest.ipynb    # East + North-East: last section trains models/east_model.pkl
│   └── South_India_TheFinalOne.ipynb     # South India: last section trains models/south_model.pkl
├── data/
│   ├── samples.csv                       # cleaned official samples (loaded into MySQL)
│   ├── scarcity_features_district.csv, scarcity_features_mandal.csv   # scarcity model inputs (loaded into MySQL)
│   ├── scarcity_predictions.csv, scarcity_mandal_predictions.csv      # scarcity scores saved by the notebook
│   ├── census_2011_districts.csv, districts.csv, groundwater.csv, reservoirs_2026.csv   # inputs
│   ├── weather.csv, imd_rain_district.csv, imd_rain_mandal.csv        # inputs (large, not in git, see below)
│   ├── geoBoundaries-IND-ADM3_simplified.geojson                      # sub-district boundaries (large, not in git)
│   ├── raw/                              # CGWB source CSVs, one per region (large, not in git)
│   ├── imd/, weather/                    # download caches (not in git, not shown in /data)
├── static/                 # index.html, app.js, style.css, independent_template.csv
├── geo/                    # map boundaries: states, districts, mandals (GeoJSON)
├── docs/                   # architecture.svg / .png, er_diagram.png, database_schema.png, repo_structure.png
└── _archive/               # old files, local only (gitignored)
```

**Large inputs are not in git.** `data/raw/`, `data/geoBoundaries-IND-ADM3_simplified.geojson`, `data/weather.csv`,
`data/imd_rain_district.csv` and `data/imd_rain_mandal.csv` are listed in `.gitignore`. Download them from
https://jalytics.teentechindia.com/data (see README for the original source of each).

---

## 3. How the pieces fit

```
 DATA (CGWB CSVs)             BUILD (offline, Python)           MySQL                  SERVER (FastAPI)               BROWSER
 ────────────────             ───────────────────────           ─────                  ────────────────               ───────
 data/raw/*.csv ─► offline cleaning ─► data/samples.csv ─┐
 scarcity inputs ◄─ notebooks/Scarcity_Model.ipynb ──────────────┼─► load_db.py ─► official_samples ─┐
 (data/scarcity_features_*.csv, models/scarcity_info.json)       │                 scarcity_* tables ┼─► main.py ── HTTP / SSE ─► index.html + app.js
 models/*.pkl (4 quality, 4 scarcity, anomaly) ──────────────────┼───────────────────────────────────┘   predicts live             (Leaflet map)
                                                                 └─ independent `samples` (written by the website)
 geo/*.geojson ──────────────────────────────────────────────────────────────────────────► /geo
```

Simple rules the project follows:
- The **official data is read-only**. Public submissions go only to the MySQL table `samples`.
- **Models are trained offline** (notebooks / the offline training step) and saved as `.pkl` files. The server only loads them.
- **All data the server uses comes from MySQL**, never from files (`load_db.py` fills it).
- **Predictions are made live**, on every request, for both water quality and scarcity.
- **No model or region picker in the UI.** All data loads together, and the server picks the right model for each state.

---

## 4. Data

### Source

CGWB groundwater quality data, one file per region or state (in `data/raw/`), all in the same format: about 46 columns, one row per
well per sampling date. Each row has location columns (State, District, Tehsil, Block, Station, Latitude, Longitude),
the date, and chemical readings (pH, EC, TDS, calcium, magnesium, sodium, bicarbonate, chloride, sulphate, fluoride,
nitrate, iron, arsenic, uranium and more).

| Region | File(s) in `data/raw/` | In the dashboard? |
|---|---|---|
| North India: Punjab, Haryana, UP, J&K, HP, Delhi, Uttarakhand, Chandigarh | `north_india_groundwater_quality.csv` | Yes |
| South India: AP, Telangana, Karnataka, Kerala, Tamil Nadu | `south_india_clean.csv` (already cleaned in `South_India_TheFinalOne.ipynb`) | Yes |
| West: Gujarat, Maharashtra, Rajasthan, Dadra & Nagar Haveli | `Gujarat.csv`, `Maharashtra.csv`, `Rajasthan.csv`, `Dadra And Nagar Haveli.csv` | Yes |
| Central: Madhya Pradesh, Chhattisgarh | `Madhya Pradesh.csv`, `Chhattisgarh.csv` | Yes |
| East + North-East: Odisha, West Bengal, Bihar, Jharkhand, Assam, Tripura, Meghalaya, Arunachal, Nagaland | `East and North East India.csv` | Yes |

`East and North East India.csv` used to contain every row about 7 times. The duplicates were removed on 5 December
2026 (190,555 -> 30,411 rows, 35 MB -> 5.5 MB). `data/samples.csv` is unchanged in content, because
the offline cleaning drops duplicates anyway.

### Cleaning (offline step, same rules as `South_India_TheFinalOne.ipynb`)

- Text readings ("BDL" etc.) become missing values
- Impossible values are removed: pH 0 or below 2.5, negative readings, a reading of exactly 0 for Ca, Mg, Na, hardness
  or bicarbonate, and chloride or sulphate above 5000 while EC is below 5000
- Duplicate rows (same well, same date) are removed
- South India only: wells with coordinates outside the region are dropped, plus two corrupted stations
- District names are mapped to the 2011 district map (`ALIASES`, e.g. Gurugram → Gurgaon). 402 of 419 districts match.
  The others were created after 2011 (or are Daman / Diu) and show grey.
- Uranium is converted from µg/L to mg/L for the South, West/Central and East files (see below)
- Wells with "-" as tehsil and block are kept for their district, under the mandal "Not recorded"

Result: `data/samples.csv` has **171,513 rows, 28 states / union territories, 2000-2025**.

### Known data problems

- **No Fluoride or Nitrate readings** in any source file. They always show "no data". These matter a lot for Jal
  Shakti, so a source with them would be the most valuable addition.
- **Uranium units differ between files (fixed, but confirm with CGWB).** The North file is in mg/L. The South, West/Central
  and East files are in µg/L: Maharashtra's *median* would otherwise be 0.8 mg/L (27× the limit) and Karnataka's
  maximum 2,429 mg/L. The offline cleaning divides those by 1000. After the fix, 2.6% of samples are above the 0.03 mg/L
  limit, mostly in Punjab and Haryana (known hotspots).
- **TDS is sparse** (about 1,200 readings).
- **Map boundaries** are public community data (datameet 2011 districts; mandals from geoBoundaries ADM3, 6,813 sub-districts from the Local Government Directory, 2018), **not
  Survey of India approved**. Mandal names in the samples are matched to the map for 74% of mandals (85% of samples).

---

## 5. ML part

### The label (same in every water-quality model)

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

### Water-quality models: one per region, each with its own inputs

Groundwater differs between regions, so each region's Random Forest has its own inputs, chosen from that region's data
in its own notebook (the last section of each regional notebook trains the model the dashboard uses):
- **Candidates:** every reading that is not part of the label (pH, EC, sodium, bicarbonate, carbonate, alkalinity,
  TDS, iron, silica, arsenic, uranium) and that at least 25% of the region's samples have.
- **Order:** forward selection on the training wells (3-fold cross-validation grouped by well, macro F1).
- **How many:** the largest number of inputs (4 to 6) whose 5-fold macro F1 is within one standard error of the
  region's best, so each region uses as many readings as it can support without losing accuracy.
- **Test:** 20% of the wells held out. Missing readings are handled by the Random Forest itself (no median filling).
Every model answers Good / Moderate / Poor. `models/quality_models.json` describes each one.

| Model file | Region | Made in | Algorithm | Accuracy / macro F1 / Poor recall |
|---|---|---|---|---|
| `models/north_model.pkl` | North India | `notebooks/North_India_Model.ipynb` | Random Forest, 300 trees; 6 inputs: Conductivity, Sodium, Bicarbonate, pH, Carbonate, Alkalinity | 0.832 / 0.831 / 0.917 |
| `models/south_model.pkl` | South India | `notebooks/South_India_TheFinalOne.ipynb` | Random Forest, 300 trees; 5 inputs: Conductivity, Sodium, pH, Bicarbonate, Carbonate | 0.88 / 0.87 / 0.884 |
| `models/west_model.pkl` | West + Central India | `notebooks/West_Central_India_Random_Forest.ipynb` | Random Forest, 300 trees; 5 inputs: Conductivity, Sodium, Bicarbonate, pH, Iron | 0.9 / 0.891 / 0.931 |
| `models/east_model.pkl` | East + North-East India | `notebooks/East_India_Random_Forest.ipynb` | Random Forest, 300 trees; 4 inputs: Conductivity, Sodium, Bicarbonate, pH | 0.892 / 0.847 / 0.906 |
| `models/scarcity_<region>.pkl` | North, South, West + Central, East | `notebooks/Scarcity_Model.ipynb` | Random Forest, 300 trees each | see section 9 |
| `models/anomaly.pkl` | All India | offline training | Isolation Forest | no accuracy (no anomaly labels); flags about 5% as unusual |

- "Poor recall" is the most important number for drinking water: the share of truly unsafe samples the model catches.
- For every model, **EC is the most important input** (0.53 to 0.62), then sodium (0.21 to 0.25); the extra regional inputs (carbonate, alkalinity, iron) add smaller amounts.
- The chloride-class model (Priyanshu's Logistic Regression, old `api/`) was **removed from the app**. The Chloride
  reading and its BIS limit are still shown (a limit breach, not a model).

### Full evaluation metrics (all 8 models)

The offline evaluation rebuilds **each author's own test set** (their own split and cleaning) and first checks that it reproduces the numbers they reported, then computes the full metrics. Results are stored in `models/quality_models.json` (per region: `metrics` and `confusion`) and `models/scarcity_info.json` (`results[].metrics`, `results[].confusion`) and shown in the Models section of the dashboard (`GET /api/model`). The models are not re-saved.

Scarcity metrics come from the notebook's **test-period model** (trained on monsoon years before 2016, tested on 2016-2025), not from the saved all-years `scarcity_*.pkl`, which have seen every year and cannot be tested honestly.

Water quality (Good / Moderate / Poor; P = precision, R = recall, ROC AUC one-vs-rest):

| Region | Test samples | Accuracy | Balanced acc. | Macro P | Macro R | Macro F1 | Poor P | Poor R | Poor F1 | Kappa | MCC | ROC AUC | Log loss |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| North | 3,720 | 0.828 | 0.857 | 0.811 | 0.857 | 0.829 | 0.777 | 0.935 | 0.849 | 0.720 | 0.725 | 0.956 | 0.395 |
| South | 5,491 | 0.879 | 0.889 | 0.852 | 0.889 | 0.867 | 0.732 | 0.904 | 0.809 | 0.802 | 0.804 | 0.972 | 0.308 |
| West + Central | 11,506 | 0.897 | 0.908 | 0.871 | 0.908 | 0.888 | 0.803 | 0.918 | 0.857 | 0.823 | 0.825 | 0.977 | 0.292 |
| East + North-East | 2,903 | 0.889 | 0.887 | 0.808 | 0.887 | 0.840 | 0.637 | 0.888 | 0.742 | 0.787 | 0.787 | 0.969 | 0.307 |

Water scarcity (drought season = positive class):

| Region | Test rows | Accuracy | Precision | Recall | Specificity | F1 | ROC AUC | PR AUC | Brier score |
|---|---|---|---|---|---|---|---|---|---|
| North | 1,490 | 0.864 | 0.480 | 0.764 | 0.878 | 0.590 | 0.920 | 0.561 | 0.091 |
| South | 970 | 0.832 | 0.647 | 0.724 | 0.868 | 0.683 | 0.885 | 0.730 | 0.120 |
| West + Central | 1,613 | 0.923 | 0.664 | 0.883 | 0.929 | 0.758 | 0.968 | 0.850 | 0.052 |
| East + North-East | 1,804 | 0.925 | 0.577 | 0.816 | 0.936 | 0.676 | 0.967 | 0.752 | 0.053 |

Observations:

- **Poor-class precision is the weak spot** (0.64-0.80): some Moderate samples are called Poor. **Poor recall is high** (0.89-0.94), so few unsafe samples are missed. For drinking water this is the safer way to be wrong.
- Scarcity **precision is low** (0.48-0.66) because drought seasons are rare (10-25% of the test rows), so a few false alarms outweigh the hits. ROC AUC and PR AUC are the fairer measures here.

### Anomaly detector (unusual samples)

- An **Isolation Forest** (300 trees, `contamination` 0.05), fitted once on **all of India** on `log1p` of 4 readings (pH, EC, sodium, bicarbonate). It isolates samples whose combination of readings is rare.
- `contamination` 0.05 means **about 5% of any sample set is always flagged**. The count is relative to the rest of the data, not a fault rate. The dashboard shows it as "unusual samples".
- **Unusual is not unsafe.** A flagged sample only looks different from the others, it can be perfectly good water. Check the reading, do not discard it.
- Missing readings are filled with the median before scoring. In `main.py` readings are clipped at 0 before `log1p` and passed under the column names the model was fitted with.
- There is **no accuracy figure** because there are no anomaly labels to test against.

### Notebooks

| Notebook | What |
|---|---|
| `notebooks/North_India_Model.ipynb` | North India: exploration, then (last section) chooses the region's inputs and trains `models/north_model.pkl` |
| `notebooks/West_Central_India_Random_Forest.ipynb` | West + Central India: chooses the region's inputs and trains `models/west_model.pkl` |
| `notebooks/South_India_TheFinalOne.ipynb` | South India: cleaning, labels, 7 models compared, anomaly detection, then (last section) chooses the region's inputs and trains `models/south_model.pkl` |
| `notebooks/East_India_Random_Forest.ipynb` | East + North-East India Random Forest, then (last section) chooses the region's inputs and trains `models/east_model.pkl` |
| `notebooks/Scarcity_Model.ipynb` | Trains the 4 regional scarcity models (section 9) and saves their inputs, basic Python style |

### LSTM: considered, not recommended for this task

- An LSTM is for **sequences**. Our model rates **one sample at a time** from 4 to 6 numbers, so there is no sequence.
- On table-style data like this, Random Forest and gradient boosting usually beat neural networks. They are also faster
  and easier to explain to a ministry ("300 decision trees voting on BIS limits").
- An LSTM *could* make sense for **forecasting**, e.g. "will this well turn Poor next year?". But wells are measured
  only about once a year (median 8 readings per well). 2,099 wells have 15 or more yearly readings, enough to try it.
- Suggested order: first a Random Forest forecaster that uses each well's recent history, then try an LSTM only if
  it clearly beats that. See also section 9, where the time-series data is richer.

### Retraining

The offline steps (cleaning `data/raw/*.csv` into `data/samples.csv`, retraining the North model and anomaly detector, recomputing the metrics of all 8 models, preparing district population and weather) are kept by the team outside this repository. Then:

```bash
python load_db.py                   # reload MySQL, then restart the server
```

---

## 6. API part (`main.py`, FastAPI, about 480 lines)

### How scoring works

For each region the server takes that region's samples and does the following:
1. Picks the model by region (`region()` in `main.py`, states listed in `models/quality_models.json`): South for AP,
   Telangana, Karnataka, Kerala, TN and Puducherry; West for Gujarat, Maharashtra, Rajasthan, Dadra & Nagar Haveli,
   Goa, Daman & Diu, MP and Chhattisgarh; East for Odisha, West Bengal, Bihar, Jharkhand and the North-East; North for
   the rest. Each model gets its own inputs (`model_inputs` in `models/quality_models.json`).
2. **Predicts live** Good / Moderate / Poor for every sample (missing readings stay missing; the Random Forest handles them)
3. Runs the anomaly detector and looks up the scarcity score (district: its own; state: the average of its districts;
   mandal: its own rain with the district's other indicators)
4. Works out, for each BIS parameter, the mean reading and the % of samples above the limit
5. Sends one JSON row for that region to the browser straight away (Server-Sent Events), so the map fills in region by
   region

**Scarcity is predicted live too.** On every request `main.py` reads the district / mandal inputs from MySQL, runs the
4 scarcity models (outlook = `predict_proba`) and computes the 0-100 score (40 / 30 / 20 / 10, section 9) with the same
formula as the notebook.

### Endpoints

| Endpoint | Returns |
|---|---|
| `GET /api/stream/{state\|district\|mandal}?state=&district=&year=&independent=` | A stream: one row per region, then a `done` event |
| `GET /api/limits` | BIS IS 10500 limits (`LIMITS` in `main.py`) |
| `GET /api/years` | Years present in the official data plus the years of independent samples (so 2026 appears once someone submits) |
| `GET /api/model` | Description and scores of the water-quality models and the scarcity model |
| `GET /api/scarcity` | Scarcity score for every district, highest first |
| `GET /api/scarcity/mandals?state=&district=` | Scarcity score for every mandal of one district |
| `GET /api/independent?limit=20` | Latest public submissions |
| `POST /api/samples?role=user\|admin` | Adds public test results: a JSON list (1-10,000) of `{state, district, mandal, ph, Conductivity, Sodium, Bicarbonate, Carbonate, Alkalinity, Iron, Hardness, Solids, Sulfate, Chloride}`. Readings are optional, must be >= 0, and pH must be 0-14 |
| `PUT /api/samples/{id}?role=admin` | Changes one public test through the stored procedure `update_sample` (`dbms.sql`) |
| `DELETE /api/samples/{id}?role=admin` | Deletes one public test; the trigger `samples_before_delete` first copies it to `samples_deleted` |
| `GET /api/estimate/{level}?state=&district=&year=&independent=` | Estimates for the regions of a view with no samples, from their 3 nearest regions with samples (button "Estimate empty areas") |
| `GET /data`, `GET /data/{file}` | Public data explorer (below) |
| `GET /geo/*.geojson`, `GET /` | Map boundaries and the web page |

Example row from the live stream (trimmed):

```json
{"name": "Telangana", "samples": 5072, "independent": 0,
 "good_pct": 15.0, "moderate_pct": 63.3, "poor_pct": 21.7, "safe_pct": 78.3,
 "scarcity_risk": 60.0, "anomalies": 53, "ph": 7.7, "tds": 887, "conductivity": 1448,
 "exceed": {"ph": 3.5, "Hardness": 16.7, "...": "..."},
 "mean":   {"ph": 7.7, "...": "..."},
 "tested": {"ph": 5069, "...": "..."}}
```

`safe_pct` = 100 - `poor_pct` (within permissible limits).

### Data explorer (`/data`)

Public at https://jalytics.teentechindia.com/data. It lists every data file under `data/` with its size, rows, columns
and a one-line description (`DATA_INFO` in `main.py`), and lets you preview, search and download each one. It is
read-only. The big download caches `data/imd/` and `data/weather/` are not shown.

### Database

- **MySQL only** (the team decided against SQLite). The code uses SQLAlchemy and PyMySQL, and the connection comes
  from the `DATABASE_URL` environment variable. The app refuses to start without it.
- **Third normal form**, 11 tables, all defined in `dbms.sql` (ER diagram `docs/er_diagram.png`, schema `docs/database_schema.png`). Run `python load_db.py` once after setting up MySQL, and again whenever `data/samples.csv`, the scarcity feature CSVs or `models/scarcity_info.json` change.

| Table | Rows | Holds | Primary key; foreign key |
|---|---|---|---|
| `states` | 34 | state names | `state_id` |
| `districts` | 629 | district names | `district_id`; `state_id` -> `states` |
| `mandals` | 7,615 | mandal names | `mandal_id`; `district_id` -> `districts` |
| `wells` | 23,815 | CGWB stations (name, latitude, longitude) | `well_id`; `mandal_id` -> `mandals` |
| `official_samples` | 171,513 | year and 18 readings of each CGWB sample (read-only) | `sample_id`; `well_id` -> `wells` |
| `samples` | grows | public tests: 11 readings, time added | `id`; `mandal_id` -> `mandals` |
| `samples_deleted` | grows | copy of every deleted public test (the trigger) | `archive_id`; `mandal_id` -> `mandals` |
| `scarcity_state` | 33 | scarcity region and reservoir storage vs normal | `state_id` (also FK) |
| `scarcity_district` | 587 | the 10 scarcity model inputs | `district_id` (also FK) |
| `scarcity_mandal` | 6,347 | monsoon rain vs normal | `mandal_id` (also FK) |
| `scarcity_info` | 1 | dry season + scarcity model description (JSON) | `info_id` |

**Third normal form.** Every fact is stored once, with the place it belongs to: place names only in `states`, `districts`, `mandals` (a sample points to its well, a well to its mandal); a state's scarcity region and reservoir figure once in `scarcity_state` (they used to be repeated on every district); the season once in `scarcity_info`. Names compare ignoring case (`utf8mb4_0900_as_ci`), and a name is unique within its parent, so "NALGONDA" and "Nalgonda" are one district. Foreign keys refuse a sample for an unknown well and the deletion of a place that still has data. `main.py` reads through joins and returns the same columns as before; every API answer was compared with the earlier layout and found equal.

`python load_db.py` builds the database from `dbms.sql` (tables, the procedure `update_sample` and the trigger `samples_before_delete`) and fills it: new place names are added (existing ones keep their ids), the data tables (wells, official samples, scarcity) are rebuilt, and the public tests are never touched. A database of the earlier layout is converted, keeping its public tests.

- **CRUD, roles, procedure and trigger.** Public tests have full CRUD: create `POST /api/samples`, read `GET /api/independent`, update `PUT /api/samples/{id}`, delete `DELETE /api/samples/{id}`. The header menu picks Regular user or Admin and every change carries `role=`; `RIGHTS` in `main.py`: a user may create, an admin may also update and delete (else HTTP 403). The role is chosen, not proven (no login). `dbms.sql` holds the stored procedure `update_sample` (checks values, raises errors with SIGNAL, updates) and the trigger `samples_before_delete` (BEFORE DELETE, copies the row into `samples_deleted`); `load_db.py` installs them with the tables. Creating the trigger needs `SET PERSIST log_bin_trust_function_creators = 1` once as root (binary logging is on).
- **phpMyAdmin** runs on the home server for the team: http://100.87.25.47:8090 (Tailscale only, launchd `com.jalytics.phpmyadmin`, `php -S` on the Tailscale address, MySQL over `/tmp/mysql.sock`; config `/opt/homebrew/etc/phpmyadmin.config.inc.php`).
- Example: `DATABASE_URL=mysql+pymysql://jalytics:PASSWORD@127.0.0.1:3306/jalytics?charset=utf8mb4`

---

## 7. Dashboard (web UI)

**Stack:** plain HTML + **vanilla JavaScript** + Leaflet and **Pico CSS** (both from a CDN; Pico's *conditional* build
only styles the side panel, never the map). No framework and no build step. The team tried React and went back to
vanilla on purpose, to keep the code easy to read.

Files: `static/index.html`, `static/app.js`, `static/style.css`.

### Features

- **Header:** "Predict again" button that re-runs all predictions for the current view
- **Map:** India map, drill-down state -> district -> mandal, breadcrumbs, colours that fill in live as results stream
  in, and a **legend** on the map
- **Map views** (selector in the side panel):
  - Within limits (model)
  - Predicted Poor (model)
  - Scarcity score, coming dry season (model): every district and mandal in India
  - % exceeding each of the 12 BIS limits (including Chloride)
- **Estimate empty areas** button: `GET /api/estimate/{level}` finds the regions of the current view that have no samples and estimates each from its 3 nearest regions that have samples (centre to centre, at most 300 km for states, 150 km for districts, 60 km for mandals). The neighbours' samples are scored with the model of the empty region's own state, and each neighbour counts in proportion to 1 / distance. Estimated regions get a dashed outline, "(est.)" in the table and a tooltip naming the neighbours and their distance; they add no samples to the totals.
- **Filters:** year (2000-2025), "Independent tests" switch, "Street map" switch (OpenStreetMap), region search
- **KPI cards:** within-limits % with a stacked **Good / Moderate / Poor bar**, samples and regions, worst parameter,
  unusual samples
- **Scarcity outlook card:** average score, regions at severe level (75+), the 5 most at risk for the current view, a
  "Show on map" button
- **Region table:** sorted worst-first, with CSV download and print. Clicking a row works like clicking the map.
- **Tooltips:** class split, scarcity score, unusual samples, pH / TDS / EC, and the top 3 broken limits
- **Collapsed sections** (one open at a time): Parameters (BIS limit, mean, % exceeding), Models, Recent independent
  tests, Add test results
- **Data entry:** add-test form for a selected mandal, and a CSV upload with a template
- **Independent samples:** after a successful add (or upload), the page switches on "Independent tests", resets the
  year and redraws, so new data shows at once, even for a state with no official data (for example Manipur)

`app.js` is kept at **569 lines on purpose** (team rule: the same amount of JS). It is written in a **simple style**: plain named functions, `if` statements instead of nested shortcuts,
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
| Public access | https://jalytics.teentechindia.com through the Cloudflare tunnel running on the Mac. The old quick tunnel (`com.jalytics.tunnel`, `*.trycloudflare.com`) is not used any more. |
| Temporary workaround | Since 29 Nov 2026, macOS has had a bug that runs out of local network ports after about 49 days of uptime. Until the next reboot, the app listens on `::1`, and `com.jalytics.dbrelay` (`dbrelay-temp.py`) relays MySQL. **After a reboot, restore `run.sh.bak-20261129`, remove `com.jalytics.dbrelay`, and restart the app.** |

**Caching:** the site is behind Cloudflare, which caches `.js` and `.css`. `index.html` links them as
`app.js?v=...` and `style.css?v=...`: **bump the `?v=` value whenever you change either file**, or visitors get the
old copy. The server also sends `Cache-Control: no-cache` for the page, JS and CSS.

**Update the live site (copy files over SSH).** The Mac cannot reach GitHub while the macOS port bug is active, so
the server is updated by copying the changed files from the laptop with `ssh macssh` (the Cloudflare route), then
reloading MySQL if data changed and restarting the app:
```bash
# on the server, in ~/server/apps/jalytics, after copying the files
set -a; . ./app.env; set +a; DATABASE_URL="${DATABASE_URL/@127.0.0.1:3306\//@[::1]:3307/}" .venv/bin/python load_db.py   # only if data or models/scarcity_info.json changed
launchctl kickstart -k gui/$(id -u)/com.jalytics.app
```
The `DATABASE_URL` rewrite is the dbrelay workaround (the relay listens on `[::1]:3307`). Remember to bump `?v=`.

**The server's git clone is behind and has local changes. Do not run `git pull` there until after a reboot.** After
the reboot: back it up first (`tar czf ~/jalytics-backup-$(date +%F).tgz --exclude=.venv --exclude=.git .`), then
`git fetch && git reset --hard origin/main` (history was reorganised, so a plain `git pull` would conflict). Keep
`app.env`, `run.sh` and `logs/` (they are not in git).

**Permanent domain:** done. `jalytics.teentechindia.com` points to `HTTP localhost:8400` through the `sutra` tunnel
(Cloudflare Zero Trust).

### Running on a laptop

```bash
pip install -r requirements.txt
export DATABASE_URL=mysql+pymysql://jalytics:PASSWORD@127.0.0.1:3307/jalytics   # needs a MySQL
python load_db.py                # first time, and after data changes
uvicorn main:app --reload        # http://localhost:8000
```
On the main dev laptop, a private MySQL lives in `C:\Users\HP\dev\mysql-jalytics` (port 3307, not a Windows service,
start it by hand). The project `.env` holds its URL. It is optional and only needed to test locally.

---

## 9. Water scarcity score (version 4, checked against 2026 reality)

> Status: **live on the home server and on GitHub**. Covers every district (587) and every mandal / tehsil
> (6,347) in India for the dry season **Nov 2026 – May 2027**.

### How we got here (what went wrong in earlier versions)

| Version | Idea | Why it was not good enough |
|---|---|---|
| 1 | Forecast *unsafe* water from quality data | It measured water quality, not water running out. It could not see a failed monsoon (e.g. Telangana 2026). |
| 2 | Random Forest forecasting a "drought dry season" from NASA POWER rainfall and soil moisture | NASA's reanalysis rainfall was badly wrong for 2026 in several states: Punjab +10% vs −37% real, Haryana +11% vs −21%, Rajasthan −7% vs −23%. |
| 3 | Same model with **IMD** gauge-based rainfall | Rainfall now matched reality, but the target was still NASA's *modelled* soil moisture. Forecasts could contradict the rain: Fatehgarh Sahib −71% rain → low risk; The Dangs +58% rain → high risk. It also ignored reservoirs. |
| **4** | **Combined score from measured indicators + the forecast**, like the Government's *Manual for Drought Management* | Matches the 2026 drought declarations (AUC 0.91, below) |

### The score (0–100)

The score is computed in `main.py` on every request (`scarcity_score()`), with the same formula as step 7 of the notebook. The outlook is `predict_proba` of the regional model.

| Indicator | Weight | 0 = no stress | 1 = severe | Source |
|---|---|---|---|---|
| Monsoon rain vs normal | 40% | normal or above | −60% or worse | IMD 0.25° gridded rainfall, per district / mandal (prepared offline) |
| Reservoir storage vs normal | 30% | normal or above | −60% or worse | CWC bulletin, 8 Oct 2026, by state (`data/reservoirs_2026.csv`) |
| Dry-season drought outlook | 20% | 0% | 100% | Random Forest per region (`notebooks/Scarcity_Model.ipynb`, steps 1–6) |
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
4. **Update every October:** run `data/imd/fetch_imd.sh`, the offline rain and scarcity data steps, update
   `data/reservoirs_2026.csv`, re-run the notebook, then `python load_db.py`

---

## 10. Decisions and preferences so far

- **Keep the code simple and easy to reproduce.** Basic syntax in notebooks; plain functions in JS and Python.
- **Vanilla JS, not React**, for the dashboard (tried React, reverted).
- **MySQL only** for the database, no SQLite.
- **No model or region selector**: all data loads together, and the right model is picked per state.
- **Architecture diagram stays plain and simple** (light, no glossy graphics, no tunnel or infra details).
- **Each region's water-quality model has its own inputs** (4 to 6), chosen from the region's data (the last section of each regional notebook).
- **All server data comes from MySQL** (`load_db.py`); predictions are made live.
- **`static/app.js` stays at 569 lines** (team rule: same amount of JS).
- Big inputs are served from `/data` instead of git (section 2).

## 11. Open tasks

1. Find a source with **fluoride / nitrate** readings (none in any CGWB file we have)
2. Scarcity: add groundwater-level / extraction data and a real availability target (section 9)
3. Confirm the uranium units with CGWB
4. **After a Mac reboot:** remove the port workaround (restore `run.sh.bak-20261129`, remove `com.jalytics.dbrelay`) and
   re-sync the server clone with GitHub (back up, then `git fetch && git reset --hard origin/main`)
5. Replace the map boundaries with Survey of India-approved ones before any official use
