# Jalytics: Drinking Water Quality Dashboard

**Live:** https://jalytics.teentechindia.com · **App context:** [CONTEXT.md](CONTEXT.md)

![Jalytics technical architecture](docs/architecture.svg)

FastAPI streams results from the water-quality models to a map of India. Click a state to see its districts, then click a district to see its mandals.

## Setup

```
water-dashboard/
├── main.py
├── offline cleaning   # static/north_india_groundwater_quality.csv + static/south_india_clean.csv (+ datasets/*.csv) -> samples.csv
├── offline training     # samples.csv -> model.pkl, anomaly.pkl, model_info.json
├── model.pkl          # Random Forest for North / rest of India (joblib)
├── static/southmodel.pkl  # Random Forest from TheFinalOne.ipynb, used for AP, Telangana, Karnataka, Kerala, TN
├── anomaly.pkl        # Isolation Forest (joblib)
├── samples.csv        # readings + state, district, mandal, year, station
├── geo/
│   ├── states.geojson     # property ST_NM
│   ├── districts.geojson  # properties DISTRICT, ST_NM
│   └── mandals.geojson    # properties MANDAL, DISTRICT
├── api/model.pkl      # team model (Priyanshu): chloride class, North India
├── frontend/          # React app (Vite + react-leaflet); dist/ is built and served by FastAPI
└── static/            # data files: source CSVs, southmodel.pkl
```

```bash
pip install -r requirements.txt
export DATABASE_URL=mysql+pymysql://jalytics:PASSWORD@127.0.0.1:3306/jalytics   # MySQL is required
uvicorn main:app --reload            # http://localhost:8000

# frontend (only when changing the UI)
cd frontend && npm install && npm run dev     # http://localhost:5173, proxies /api and /geo
npm run build                                  # writes frontend/dist, commit it
# open http://localhost:8000
```

## How it works

`GET /api/stream/{state|district|mandal}?state=..&district=..` sends one Server-Sent Event
per region as the model scores it, then a final `done` event. The UI colours each region as its event arrives.

`python offline cleaning` regenerates `samples.csv` from all available data (North India CSV, the notebook's `static/south_india_clean.csv`, and any CGWB CSVs in `datasets/`). District names are mapped to the 2011 district map with `ALIASES`
(adds `year` and the extra parameters Fluoride, Nitrate, Arsenic, Iron, Uranium, Chloride; non-numeric readings become empty).
Note: Fluoride and Nitrate are empty in the source CSV, so they show as "no data".

### Model

`offline training` (method from `static/TheFinalOne.ipynb`) trains on `samples.csv`:

- A Random Forest predicts 3 classes from pH, conductivity, sodium and bicarbonate:
  **Good** (all of hardness, Ca, Mg, sulfate, chloride within BIS acceptable limits), **Poor** (any beyond permissible limits), otherwise **Moderate**.
  Train/test split is grouped by `station` so a station never appears in both.
- An Isolation Forest (`anomaly.pkl`) flags unusual samples (`anomalies` per region).
- Each region reports `good_pct`, `moderate_pct`, `poor_pct`; `safe_pct` = 100 - `poor_pct` (within permissible limits).
- Metrics and training info are saved to `model_info.json` and served at `GET /api/model`.

Rebuild everything: `python offline cleaning && python offline training`, then restart the server.

### Endpoints

- `GET /api/model` - contents of `model_info.json` (method, inputs, trained on, accuracy, macro F1, Poor recall).
- `GET /api/limits` - the `LIMITS` table: `{param: {label, unit, min?, max}}`.
- `GET /api/years` - sorted years present in `samples.csv`.
- `GET /api/stream/{level}?state=&district=&independent=&year=` - SSE as above. Each row also has
  `exceed` (% of tested samples outside the limit), `mean` and `tested` (count), keyed by parameter. `null` means no readings.
- `GET /api/independent?limit=20` - newest independent samples first (max 200).
- `POST /api/samples` - add independent samples (see below).

### Limits

Limits are the BIS IS 10500:2012 permissible limits (in the absence of an alternate source). Edit `LIMITS` in `main.py` to change them.
Conductivity has no BIS limit, so it is not in `LIMITS`.

## Independent test results

Anyone can add results from the side panel. They can enter one sample for a mandal they click on the map, or upload a CSV in bulk using `/independent_template.csv` (in `frontend/public/`). CSV rows without state, district and mandal go to the selected mandal.

- Independent results are stored only in MySQL (table `samples` in the `DATABASE_URL` database, created on start). `samples.csv` is never changed.
- `POST /api/samples` takes a JSON list of samples, up to 10,000 per request. A location is required. Every reading is optional, but must be 0 or more, and pH must be between 0 and 14.
- **Include independent tests** toggle:
  - Off: the model runs on official data only.
  - On: official and independent samples are combined before the model runs. Tooltips show how many samples were independent.

## Things you may need to change

- **Model columns:** edit `MODEL_INPUTS` in `main.py` and `offline training`, then retrain. The model must return Good / Moderate / Poor.
- **Independent sample columns:** `FEATURES` in `main.py` and `frontend/src/AddSamples.jsx`.
- **GeoJSON property names:** edit `GEO` in `frontend/src/api.js`.
- **Region names** must match between `samples.csv` and the GeoJSON files. Matching ignores case.
- **Boundaries:** for official use, take them from Survey of India–approved sources.

## Models by region

Each sample is scored by the model for its state (`SOUTH` in `main.py`): `static/southmodel.pkl` (the notebook's original) for South India, `model.pkl` (`offline training`) for the rest. Both use pH, EC, sodium and bicarbonate and predict Good / Moderate / Poor. The anomaly detector is trained on all of India.

Note: the 2011 district map files Telangana's 10 districts under Andhra Pradesh; `geo/districts.geojson` has been edited to put them under Telangana.
