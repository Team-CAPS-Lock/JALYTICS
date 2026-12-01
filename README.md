# Jalytics: Drinking Water Quality Dashboard

**Live:** https://jalytics.teentechindia.com

A FastAPI server scores CGWB groundwater samples with regional machine-learning models and streams the results to a
map of India (vanilla JS + Leaflet). Click a state to see its districts, then a district to see its mandals.
It also shows a water scarcity score for the coming dry season for every district and mandal.

## Run

Needs Python 3.11+ and a MySQL database (for independently submitted samples).

```bash
pip install -r requirements.txt
export DATABASE_URL=mysql+pymysql://jalytics:PASSWORD@127.0.0.1:3306/jalytics
uvicorn main:app --port 8000
# open http://localhost:8000
```

The `samples` table is created on first start.

## Files

```
main.py                    # FastAPI server (API + serves the page)
requirements.txt
samples.csv                # official CGWB samples, 28 states
model.pkl, model_info.json # water quality model, North India
static/southmodel.pkl      # water quality model, South India
westmodel.pkl              # water quality model, West + Central India
eastmodel.pkl              # water quality model, East + North-East India
anomaly.pkl                # unusual-sample detector
api/model.pkl              # team chloride model
scarcity/                  # water scarcity scores per district and mandal
geo/                       # state, district and mandal maps
static/                    # index.html, app.js, style.css, CSV upload template
```

## API

- `GET /api/stream/{state|district|mandal}?state=&district=`: results per region (Server-Sent Events)
- `GET /api/scarcity`, `GET /api/scarcity/mandals?state=&district=`: water scarcity scores
- `GET /api/model`, `GET /api/limits`, `GET /api/years`
- `POST /api/samples`: add independent test results; `GET /api/independent`: latest ones
