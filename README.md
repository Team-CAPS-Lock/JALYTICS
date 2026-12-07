# Jalytics: Drinking Water Quality Dashboard

**Live:** https://jalytics.teentechindia.com · **Project context:** [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) (dashboard, ML, API, scarcity model, hosting) · **Data files:** https://jalytics.teentechindia.com/data

![Jalytics technical architecture](docs/architecture.svg)

FastAPI streams results from the water-quality models and the water scarcity model to a map of India. Click a state to see its districts, then click a district to see its mandals. The page uses Leaflet and Pico CSS (side panel), with a legend on the map, a Good / Moderate / Poor bar, collapsed sections and a "Predict again" button that re-runs all predictions for the current view.

## Setup

```
JALYTICS/
├── main.py            # FastAPI app: API, live predictions, web page, /data explorer
├── load_db.py         # builds MySQL from dbms.sql and fills it from data/ and models/
├── dbms.sql           # 11 tables in third normal form, stored procedure, trigger
├── requirements.txt   # scikit-learn 1.9.1 is required by the .pkl files
├── models/            # north/south/west/east_model.pkl (regional water-quality models), anomaly.pkl,
│                      # quality_models.json, scarcity_<region>.pkl, scarcity_info.json
├── notebooks/         # one notebook per region (North_India_Model, South_India_TheFinalOne, West_Central_India_
│                      # Random_Forest, East_India_Random_Forest: each trains its region's model) + Scarcity_Model
├── data/              # not in git: download from https://jalytics.teentechindia.com/data
├── geo/               # states.geojson (ST_NM), districts.geojson (DISTRICT, ST_NM), mandals.geojson (MANDAL, DISTRICT)
├── static/            # index.html, app.js, style.css (vanilla JS + Pico CSS, no build step), independent_template.csv
└── docs/              # architecture, ER diagram, database schema, repository structure (PNG)
```

![Repository structure](docs/repo_structure.png)

```bash
pip install -r requirements.txt
export DATABASE_URL=mysql+pymysql://jalytics:PASSWORD@127.0.0.1:3306/jalytics   # MySQL is required
python load_db.py                    # builds and fills MySQL (first time, and after data changes)
uvicorn main:app --reload            # http://localhost:8000
```

### Data files (not in this repo)

The `data/` folder is not in git. Before `python load_db.py`, download `samples.csv`, `scarcity_features_district.csv`, `scarcity_features_mandal.csv`, `census_2011_districts.csv`, `districts.csv`, `groundwater.csv` and `reservoirs_2026.csv` into `data/`.
The files below are only needed to rebuild the data offline (see "Offline build steps" below). Download each file from https://jalytics.teentechindia.com/data (the `/data` page lists
every data file, with preview and download) and put it at the same path.

| Path | Original source |
|---|---|
| `data/raw/` (one CGWB CSV per region) | CGWB groundwater quality data |
| `data/geoBoundaries-IND-ADM3_simplified.geojson` | geoBoundaries India ADM3 (Local Government Directory, 2018, ODbL 1.0) |
| `data/weather.csv` | NASA POWER (prepared offline) |
| `data/imd_rain_district.csv`, `data/imd_rain_mandal.csv` | IMD gridded rainfall, imdpune.gov.in (prepared offline) |

The download caches `data/imd/` and `data/weather/` are not in git either; the offline build re-creates them.

## How it works


Everything the server uses is in MySQL, read with SQLAlchemy; `python load_db.py` builds and fills it (see Database below).

`GET /api/stream/{state|district|mandal}?state=..&district=..` sends one Server-Sent Event per region as the models score it, then a final `done` event. The UI colours each region as its event arrives. Water quality is predicted live for every region in the stream. The water scarcity score is predicted live on every request: the 4 scarcity models give the dry-season outlook (`predict_proba`) and `main.py` combines it into the 0-100 score (40% monsoon rain, 30% reservoirs, 20% outlook, 10% groundwater), exactly as `notebooks/Scarcity_Model.ipynb` does.

`data/samples.csv` is built offline from the CGWB files in `data/raw/`. District names are mapped to the 2011 district map with `ALIASES` (adds `year` and the extra parameters Fluoride, Nitrate, Arsenic, Iron, Uranium, Chloride; non-numeric readings become empty).
Note: Fluoride and Nitrate are empty in the source CSVs, so they show as "no data".

### Water-quality models

Four regional Random Forests (`models/north_model.pkl`, `south_model.pkl`, `west_model.pkl`, `east_model.pkl`), each trained in its own notebook (`notebooks/North_India_Model.ipynb`, `South_India_TheFinalOne.ipynb`, `West_Central_India_Random_Forest.ipynb`, `East_India_Random_Forest.ipynb`; the last section of each trains the model the dashboard uses). **Each region has its own inputs**, chosen from its own data: forward selection over every reading that is not part of the label, then the largest number of inputs (4 to 6) whose grouped cross-validated macro F1 is within one standard error of the region's best. `models/quality_models.json` describes each model: states, inputs, feature importance and test scores. All answer Good / Moderate / Poor. Missing readings are handled by the Random Forest itself. States in no list use the North model.

| Region | Inputs | Accuracy | Macro F1 | Poor recall |
|---|---|---|---|---|
| North | 6: Conductivity, Sodium, Bicarbonate, pH, Carbonate, Alkalinity | 0.832 | 0.831 | 0.917 |
| South | 5: Conductivity, Sodium, pH, Bicarbonate, Carbonate | 0.88 | 0.87 | 0.884 |
| West + Central | 5: Conductivity, Sodium, Bicarbonate, pH, Iron | 0.9 | 0.891 | 0.931 |
| East + North-East | 4: Conductivity, Sodium, Bicarbonate, pH | 0.892 | 0.847 | 0.906 |

- **Good**: hardness, Ca, Mg, sulfate and chloride all within BIS acceptable limits. **Poor**: any beyond permissible limits. Otherwise **Moderate**. Train/test split is grouped by well.
- An Isolation Forest (`models/anomaly.pkl`, trained on all of India) flags unusual samples (`anomalies` per region). See below.
- Each region reports `good_pct`, `moderate_pct`, `poor_pct`; `safe_pct` = 100 - `poor_pct` (within permissible limits).
- Details are served at `GET /api/model`.

Each model is trained in its notebook; the anomaly detector is trained offline. After the data or models change, run `python load_db.py` and restart the server.

#### Full test metrics

The offline evaluation rebuilds each author's own test set, checks it against the numbers they reported, and writes the full metrics to `models/quality_models.json` and `models/scarcity_info.json` (also shown in the Models section and served at `GET /api/model`). Scarcity metrics use the notebook's test-period model (trained before 2016, tested 2016-2025), not the saved all-years models.

Water quality:

| Region | Test samples | Accuracy | Balanced acc. | Macro P | Macro R | Macro F1 | Poor P | Poor R | Poor F1 | Kappa | MCC | ROC AUC | Log loss |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| North | 3,720 | 0.828 | 0.857 | 0.811 | 0.857 | 0.829 | 0.777 | 0.935 | 0.849 | 0.720 | 0.725 | 0.956 | 0.395 |
| South | 5,491 | 0.879 | 0.889 | 0.852 | 0.889 | 0.867 | 0.732 | 0.904 | 0.809 | 0.802 | 0.804 | 0.972 | 0.308 |
| West + Central | 11,506 | 0.897 | 0.908 | 0.871 | 0.908 | 0.888 | 0.803 | 0.918 | 0.857 | 0.823 | 0.825 | 0.977 | 0.292 |
| East + North-East | 2,903 | 0.889 | 0.887 | 0.808 | 0.887 | 0.840 | 0.637 | 0.888 | 0.742 | 0.787 | 0.787 | 0.969 | 0.307 |

Water scarcity:

| Region | Test rows | Accuracy | Precision | Recall | Specificity | F1 | ROC AUC | PR AUC | Brier score |
|---|---|---|---|---|---|---|---|---|---|
| North | 1,490 | 0.864 | 0.480 | 0.764 | 0.878 | 0.590 | 0.920 | 0.561 | 0.091 |
| South | 970 | 0.832 | 0.647 | 0.724 | 0.868 | 0.683 | 0.885 | 0.730 | 0.120 |
| West + Central | 1,613 | 0.923 | 0.664 | 0.883 | 0.929 | 0.758 | 0.968 | 0.850 | 0.052 |
| East + North-East | 1,804 | 0.925 | 0.577 | 0.816 | 0.936 | 0.676 | 0.967 | 0.752 | 0.053 |

- **Poor-class precision is the weak spot** (0.64-0.80): some Moderate samples are called Poor. **Poor recall is high** (0.89-0.94), so few unsafe samples are missed. For drinking water this is the safer way to be wrong.
- Scarcity **precision is low** (0.48-0.66) because drought seasons are rare (10-25% of the test rows), so a few false alarms outweigh the hits. ROC AUC and PR AUC are the fairer measures here.

#### Anomaly detector

- An **Isolation Forest** (300 trees, `contamination` 0.05), fitted once on **all of India** on `log1p` of 4 readings (pH, EC, sodium, bicarbonate). It isolates samples whose combination of readings is rare.
- `contamination` 0.05 means **about 5% of any sample set is always flagged**. The count is relative to the rest of the data, not a fault rate. The dashboard shows it as "unusual samples".
- **Unusual is not unsafe.** A flagged sample only looks different from the others, it can be perfectly good water. Check the reading, do not discard it.
- Missing readings are filled with the median before scoring. In `main.py` readings are clipped at 0 before `log1p` and passed under the column names the model was fitted with.
- There is **no accuracy figure** because there are no anomaly labels to test against.

### Endpoints

- `GET /api/model` - description and scores of the water-quality models and the scarcity model.
- `GET /api/limits` - the `LIMITS` table: `{param: {label, unit, min?, max}}`.
- `GET /api/years` - sorted years of the official data plus the years of independent samples.
- `GET /api/stream/{level}?state=&district=&independent=&year=` - SSE as above. Each row also has
  `exceed` (% of tested samples outside the limit), `mean` and `tested` (count), keyed by parameter. `null` means no readings.
- `GET /api/scarcity` and `GET /api/scarcity/mandals?state=&district=` - scarcity score per district, or per mandal of one district.
- `GET /api/independent?limit=20` - newest independent samples first (max 200).
- `POST /api/samples?role=` - add independent samples (see below).
- `PUT /api/samples/{id}?role=admin` - change one independent sample (calls the stored procedure `update_sample`).
- `DELETE /api/samples/{id}?role=admin` - delete one independent sample (the trigger `samples_before_delete` keeps a copy).
- `GET /api/estimate/{level}?state=&district=&independent=&year=` - estimates for the regions of a view that have no samples (see below).
- `GET /data` - public data explorer: every data file with size, rows, columns, description, preview, search and download.

### Limits

Limits are the BIS IS 10500:2012 permissible limits (in the absence of an alternate source). Edit `LIMITS` in `main.py` to change them.
Conductivity has no BIS limit, so it is not in `LIMITS`. The Chloride reading and its limit are shown as a limit breach (the old chloride-class team model was removed from the app).

## Regions with no samples

**Estimate empty areas** (button above the map, only on click): `GET /api/estimate/{level}` finds the regions of the current view that have no samples and estimates each from its 3 nearest regions that have samples (centre to centre, at most 300 km for states, 150 km for districts, 60 km for mandals). The neighbours' samples are scored with the model of the empty region's own state, and each neighbour counts in proportion to 1 / distance. Estimated regions get a dashed outline, "(est.)" in the table and a tooltip naming the neighbours and their distance; they add no samples to the totals.

## Database

MySQL 8, in third normal form: 11 tables, 1 stored procedure, 1 trigger, all defined in `dbms.sql`.

![ER diagram](docs/er_diagram.png)

![Database schema](docs/database_schema.png)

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

## Independent test results

Anyone can add results from the side panel. They can enter one sample for a mandal they click on the map, or upload a CSV in bulk using `static/independent_template.csv`. CSV rows without state, district and mandal go to the selected mandal.

- Independent results are stored only in MySQL (table `samples`, linked to its mandal). `data/samples.csv` is never changed. A test for a place not yet in the database adds that state, district or mandal.
- After an add, the page switches on "Include independent tests", resets the year and redraws, so new data shows at once (for example Manipur, which has no official data).
- `POST /api/samples` takes a JSON list of samples, up to 10,000 per request. A location is required. Every reading is optional, but must be 0 or more, and pH must be between 0 and 14.
- **Roles.** The header menu picks *Regular user* or *Admin*, and every change sent to the API carries it as `role=user` or
  `role=admin`. `RIGHTS` in `main.py` says what each role may do: a regular user may add samples; an admin may also edit
  and delete them (Edit / Delete next to each recent test). Anything else gets HTTP 403. The role is chosen, not proven:
  it shows role-based permissions, it is not a login.
- **Stored procedure and trigger** (`dbms.sql`, installed by `load_db.py` with the tables):
  - `update_sample(id, state, district, mandal, 11 readings)` checks the values (location required, pH 0-14, readings
    0 or more), finds or adds the mandal, and updates the row, raising an error with `SIGNAL` otherwise.
    `PUT /api/samples/{id}` calls it.
  - `samples_before_delete` (BEFORE DELETE on `samples`) copies the row into `samples_deleted` with the time of
    deletion, so a delete can be undone.
  - With binary logging on (MySQL's default), creating the trigger needs `SET PERSIST log_bin_trust_function_creators = 1`
    once, as root. Without it `load_db.py` prints a warning and deletes are not archived.
- **Include independent tests** toggle:
  - Off: the model runs on official data only.
  - On: official and independent samples are combined before the model runs. Tooltips show how many samples were independent.

## Things you may need to change

- **Model columns:** each region's inputs are its `model_inputs` in `models/quality_models.json`; every input must also be in `FEATURES`. Models must return Good / Moderate / Poor.
- **Independent sample columns:** `FEATURES` in `main.py` and `static/app.js`.
- **GeoJSON property names:** edit `GEO` in `static/app.js`.
- **Region names** must match between `data/samples.csv` and the GeoJSON files. Matching ignores case.
- **Boundaries:** for official use, take them from Survey of India–approved sources.

Note: the 2011 district map files Telangana's 10 districts under Andhra Pradesh; `geo/districts.geojson` has been edited to put them under Telangana.

## Hosting

The live site runs on a home server (Mac mini) behind a Cloudflare tunnel. Files are copied there over SSH, because the server cannot reach GitHub at the moment (a macOS port bug). See section 8 of [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md).

## Offline build steps

The offline build steps (cleaning the raw CGWB files into `data/samples.csv`, building the mandal map, preparing the scarcity inputs, computing the evaluation metrics) are kept by the team outside this repository. The repository contains everything needed to run the app: `main.py`, `load_db.py`, `dbms.sql`, `models/`, `geo/`, `static/` and `notebooks/`; the data files are on https://jalytics.teentechindia.com/data.
