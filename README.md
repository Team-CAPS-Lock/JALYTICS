# Jalytics: Drinking Water Quality Dashboard

**Live:** https://jalytics.teentechindia.com · **Project context:** [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) (dashboard, ML, API, scarcity model, hosting) · **Data files:** https://jalytics.teentechindia.com/data

![Jalytics technical architecture](docs/architecture.svg)

FastAPI streams results from the water-quality models and the water scarcity model to a map of India. Click a state to see its districts, then click a district to see its mandals. The page uses Leaflet and Pico CSS (side panel), with a legend on the map, a Good / Moderate / Poor bar, collapsed sections and a "Predict again" button that re-runs all predictions for the current view.

## Setup

```
JALYTICS/
├── main.py            # FastAPI app: API, live predictions, web page, /data explorer
├── load_db.py         # fills MySQL from data/ and models/
├── requirements.txt   # scikit-learn 1.9.1 is required by the .pkl files
├── models/            # north/south/west/east_model.pkl (the teammates' water-quality models, unchanged), anomaly.pkl,
│                      # quality_models.json, north_info.json, scarcity_<region>.pkl, scarcity_info.json
├──            # offline cleaning, offline training, offline map preparation, offline scarcity preparation, offline rain preparation (run from the repo root)
├── notebooks/         # Scarcity_Model.ipynb (trains the scarcity models); East_India_Random_Forest.ipynb and
│                      # South_India_TheFinalOne.ipynb (reference notebooks of two teammates' models)
├── data/              # samples.csv, scarcity_*.csv, census / districts / groundwater / reservoirs inputs, raw/ (CGWB source CSVs)
├── geo/               # states.geojson (ST_NM), districts.geojson (DISTRICT, ST_NM), mandals.geojson (MANDAL, DISTRICT)
├── static/            # index.html, app.js, style.css (vanilla JS + Pico CSS, no build step), independent_template.csv
└── docs/              # architecture diagram
```

```bash
pip install -r requirements.txt
export DATABASE_URL=mysql+pymysql://jalytics:PASSWORD@127.0.0.1:3306/jalytics   # MySQL is required
python load_db.py                    # fills MySQL (first time, and after data changes)
uvicorn main:app --reload            # http://localhost:8000
```

### Large input files (not in this repo)

These are too big for git and are listed in `.gitignore`. They are only needed to rebuild the data
(`offline cleaning`, `offline map preparation`, `offline scarcity preparation`, `offline rain preparation`, the scarcity notebook).
The app itself runs without them. Download each file from https://jalytics.teentechindia.com/data (the `/data` page lists
every data file, with preview and download) and put it at the same path.

| Path | Original source |
|---|---|
| `data/raw/` (one CGWB CSV per region) | CGWB groundwater quality data |
| `data/geoBoundaries-IND-ADM3_simplified.geojson` | geoBoundaries India ADM3 (Local Government Directory, 2018, ODbL 1.0) |
| `data/weather.csv` | NASA POWER (made by `offline scarcity preparation`) |
| `data/imd_rain_district.csv`, `data/imd_rain_mandal.csv` | IMD gridded rainfall, imdpune.gov.in (made by `offline rain preparation`) |

The download caches `data/imd/` and `data/weather/` are not in git either; the scripts re-create them.

## How it works

Everything the server uses is in MySQL (`python load_db.py` fills it): the official samples, the two scarcity feature tables and the scarcity model description. Independent tests are in their own table, `samples`.

`GET /api/stream/{state|district|mandal}?state=..&district=..` sends one Server-Sent Event per region as the models score it, then a final `done` event. The UI colours each region as its event arrives. Water quality is predicted live for every region in the stream. The water scarcity score is predicted live on every request: the 4 scarcity models give the dry-season outlook (`predict_proba`) and `main.py` combines it into the 0-100 score (40% monsoon rain, 30% reservoirs, 20% outlook, 10% groundwater), exactly as `notebooks/Scarcity_Model.ipynb` does.

`python offline cleaning` regenerates `data/samples.csv` from the CGWB files in `data/raw/`. District names are mapped to the 2011 district map with `ALIASES` (adds `year` and the extra parameters Fluoride, Nitrate, Arsenic, Iron, Uranium, Chloride; non-numeric readings become empty).
Note: Fluoride and Nitrate are empty in the source CSVs, so they show as "no data".

### Water-quality models

Four regional Random Forests, made by four different teammates and kept original (`models/north_model.pkl`, `south_model.pkl`, `west_model.pkl`, `east_model.pkl`). `models/quality_models.json` describes each one: states, author, its own input names and test scores. `main.py` only standardises the interface: every model gets the same four readings (pH, conductivity, sodium, bicarbonate) under its own column names and answers Good / Moderate / Poor. States in no list use the North model.

| Region | Accuracy | Macro F1 | Poor recall |
|---|---|---|---|
| North | 0.828 | 0.829 | 0.935 |
| South | 0.879 | 0.867 | 0.904 |
| West + Central | 0.897 | 0.89 | 0.92 |
| East + North-East | 0.889 | 0.84 | 0.89 |

- **Good**: hardness, Ca, Mg, sulfate and chloride all within BIS acceptable limits. **Poor**: any beyond permissible limits. Otherwise **Moderate**. Train/test split is grouped by well.
- An Isolation Forest (`models/anomaly.pkl`, trained on all of India) flags unusual samples (`anomalies` per region).
- Each region reports `good_pct`, `moderate_pct`, `poor_pct`; `safe_pct` = 100 - `poor_pct` (within permissible limits).
- Details are served at `GET /api/model`.

`offline training` retrains the North model and the anomaly detector. Rebuild: `python offline cleaning && python offline training && python load_db.py`, then restart the server.

### Endpoints

- `GET /api/model` - description and scores of the water-quality models and the scarcity model.
- `GET /api/limits` - the `LIMITS` table: `{param: {label, unit, min?, max}}`.
- `GET /api/years` - sorted years present in the data.
- `GET /api/stream/{level}?state=&district=&independent=&year=` - SSE as above. Each row also has
  `exceed` (% of tested samples outside the limit), `mean` and `tested` (count), keyed by parameter. `null` means no readings.
- `GET /api/scarcity` and `GET /api/scarcity/mandals?state=&district=` - scarcity score per district, or per mandal of one district.
- `GET /api/independent?limit=20` - newest independent samples first (max 200).
- `POST /api/samples` - add independent samples (see below).
- `GET /data` - public data explorer: every data file with size, rows, columns, description, preview, search and download.

### Limits

Limits are the BIS IS 10500:2012 permissible limits (in the absence of an alternate source). Edit `LIMITS` in `main.py` to change them.
Conductivity has no BIS limit, so it is not in `LIMITS`. The Chloride reading and its limit are shown as a limit breach (the old chloride-class team model was removed from the app).

## Independent test results

Anyone can add results from the side panel. They can enter one sample for a mandal they click on the map, or upload a CSV in bulk using `static/independent_template.csv`. CSV rows without state, district and mandal go to the selected mandal.

- Independent results are stored only in MySQL (table `samples` in the `DATABASE_URL` database, created on start). `data/samples.csv` is never changed.
- After an add, the page switches on "Include independent tests", resets the year and redraws, so new data shows at once (for example Manipur, which has no official data).
- `POST /api/samples` takes a JSON list of samples, up to 10,000 per request. A location is required. Every reading is optional, but must be 0 or more, and pH must be between 0 and 14.
- **Include independent tests** toggle:
  - Off: the model runs on official data only.
  - On: official and independent samples are combined before the model runs. Tooltips show how many samples were independent.

## Things you may need to change

- **Model columns:** the four inputs are in `models/quality_models.json` (`inputs` and each model's `model_inputs`). Models must return Good / Moderate / Poor.
- **Independent sample columns:** `FEATURES` in `main.py` and `static/app.js`.
- **GeoJSON property names:** edit `GEO` in `static/app.js`.
- **Region names** must match between `data/samples.csv` and the GeoJSON files. Matching ignores case.
- **Boundaries:** for official use, take them from Survey of India–approved sources.

Note: the 2011 district map files Telangana's 10 districts under Andhra Pradesh; `geo/districts.geojson` has been edited to put them under Telangana.

## Hosting

The live site runs on a home server (Mac mini) behind a Cloudflare tunnel. Files are copied there over SSH, because the server cannot reach GitHub at the moment (a macOS port bug). See section 8 of [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md).
