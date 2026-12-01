"""Scores water samples with the model and streams region stats to the UI (Server-Sent Events).

The model (offline training, from TheFinalOne.ipynb) is a Random Forest that predicts 3 classes from
pH, conductivity, sodium and bicarbonate: Good / Moderate / Poor (BIS IS 10500 acceptable / permissible).
An Isolation Forest (anomaly.pkl) flags unusual samples. Model details are served at /api/model.

Official data (samples.csv) is read-only. Samples added by independent users go to a separate
MySQL database (set DATABASE_URL) and are only included when the UI asks for them.
"""
import asyncio
import json
import os
from typing import Literal

import joblib
import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ConfigDict, Field, create_model
from sqlalchemy import Column, DateTime, Float, Integer, MetaData, String, Table, create_engine, func, insert, select

# Columns the model reads (must match offline training).
MODEL_INPUTS = ["ph", "Conductivity", "Sodium", "Bicarbonate"]
# Columns of an independent sample: model inputs + extra readings. Keep in sync with FEATURES in app.js.
FEATURES = MODEL_INPUTS + ["Hardness", "Solids", "Sulfate", "Chloride"]
LOCATION = ["state", "district", "mandal"]
# Independent samples live in MySQL, e.g. DATABASE_URL=mysql+pymysql://jalytics:PASSWORD@127.0.0.1:3306/jalytics
DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise SystemExit("Set DATABASE_URL to your MySQL database, e.g. mysql+pymysql://jalytics:PASSWORD@127.0.0.1:3306/jalytics")
# BIS IS 10500:2012 permissible limits (no alternate source). Edit here to change what counts as "exceeding".
LIMITS = {
    "ph": {"label": "pH", "unit": "", "min": 6.5, "max": 8.5},
    "Solids": {"label": "TDS", "unit": "mg/L", "max": 2000},
    "Hardness": {"label": "Hardness", "unit": "mg/L", "max": 600},
    "Sulfate": {"label": "Sulfate", "unit": "mg/L", "max": 400},
    "Calcium": {"label": "Calcium", "unit": "mg/L", "max": 200},
    "Magnesium": {"label": "Magnesium", "unit": "mg/L", "max": 100},
    "Chloride": {"label": "Chloride", "unit": "mg/L", "max": 1000},
    "Fluoride": {"label": "Fluoride", "unit": "mg/L", "max": 1.5},
    "Nitrate": {"label": "Nitrate (as N)", "unit": "mg N/L", "max": 10},
    "Arsenic": {"label": "Arsenic", "unit": "mg/L", "max": 0.01},
    "Iron": {"label": "Iron", "unit": "mg/L", "max": 1.0},
    "Uranium": {"label": "Uranium", "unit": "mg/L", "max": 0.03},
}
PARAMS = list(LIMITS)
MAX_UPLOAD = 10_000

# Four regional Random Forests with the same 4 inputs and classes (Good / Moderate / Poor).
# Each sample is scored by the model of its region (see region()).
SOUTH = {"andhra pradesh", "telangana", "karnataka", "kerala", "tamil nadu", "puducherry"}
WEST = {"gujarat", "maharashtra", "rajasthan", "dadara & nagar havelli", "goa", "daman & diu",
        "madhya pradesh", "chhattisgarh"}   # West + Central India
EAST = {"odisha", "west bengal", "bihar", "jharkhand", "assam", "tripura", "meghalaya", "arunachal pradesh", "arunanchal pradesh",
        "nagaland", "manipur", "mizoram", "sikkim"}   # East + North-East India


def region(state) -> str:
    s = str(state).strip().casefold()
    return "south" if s in SOUTH else "west" if s in WEST else "east" if s in EAST else "north"


MODELS = {
    "north": (joblib.load("model.pkl"), json.load(open("model_info.json"))),  # offline training
    "south": (joblib.load("static/southmodel.pkl"), {                          # original, from the notebook
        "inputs": MODEL_INPUTS, "classes": ["Good", "Moderate", "Poor"],
        "trained_on": "CGWB groundwater, South India: AP, Karnataka, Kerala, TN, Telangana (26,325 rows)",
        "test_accuracy": 0.879, "macro_f1": 0.867, "poor_recall": 0.904,
        "method": "notebook TheFinalOne.ipynb: Random Forest, 3 classes (BIS acceptable / permissible)"}),
    "west": (joblib.load("westmodel.pkl"), {                                    # West_Central_India_Random_Forest.ipynb
        "inputs": MODEL_INPUTS, "classes": ["Good", "Moderate", "Poor"],
        "trained_on": "CGWB groundwater, West + Central India: Gujarat, Maharashtra, Rajasthan, DNH, MP, "
                      "Chhattisgarh (58,282 rows, 7,355 wells)",
        "test_accuracy": 0.897, "macro_f1": 0.89, "poor_recall": 0.92,
        "method": "notebook West_Central_India_Random_Forest.ipynb: Random Forest, 3 classes (BIS acceptable / permissible)"}),
    "east": (joblib.load("eastmodel.pkl"), {                                    # East_India_Random_Forest.ipynb
        "inputs": MODEL_INPUTS, "classes": ["Good", "Moderate", "Poor"],
        "trained_on": "CGWB groundwater, East + North-East India: Odisha, West Bengal, Bihar, Jharkhand, Assam, "
                      "Tripura, Meghalaya, Arunachal Pradesh, Nagaland (14,859 rows, 4,444 wells)",
        "test_accuracy": 0.889, "macro_f1": 0.84, "poor_recall": 0.89,
        "method": "notebook East_India_Random_Forest.ipynb: Random Forest, 3 classes (BIS acceptable / permissible)"}),
}
anomaly = joblib.load("anomaly.pkl")   # Isolation Forest: -1 = unusual sample
# Team model (Priyanshu, api/model.pkl): chloride class from 9 readings, Logistic Regression, North India notebook.
CHLORIDE = joblib.load("api/model.pkl")
CHLORIDE_INPUTS = ["ph", "Conductivity", "EstHardness", "Calcium", "Magnesium", "Sodium", "Sulfate", "Alkalinity",
                   "Bicarbonate"]
CHLORIDE_INFO = {"name": "Chloride class (team model)", "inputs": CHLORIDE_INPUTS,
                 "classes": ["Acceptable", "Permissible", "Above Permissible"],
                 "trained_on": "CGWB groundwater, North India (notebook North_India_Groundwater…)",
                 "test_accuracy": 0.940, "macro_f1": 0.873, "poor_recall": 0.92,
                 "method": "Logistic Regression; label = chloride ≤250 / ≤1000 / >1000 mg/L"}
# Scarcity model (Scarcity_Model.ipynb): chance that the coming dry season (Nov-May) is a drought season, predicted
# at the end of the monsoon from IMD rainfall, soil moisture, heat, groundwater stress and population.
# The notebook saves one prediction per district and per mandal; the server only reads them.
scarcity = pd.read_csv("scarcity/scarcity_predictions.csv")
SCARCITY_INFO = json.load(open("scarcity/scarcity_info.json"))
SCARCITY_RISK = {(str(s).casefold(), str(d).casefold()): r
                 for s, d, r in zip(scarcity["state"], scarcity["district"], scarcity["risk_pct"])}
scarcity_mandals = pd.read_csv("scarcity/scarcity_mandal_predictions.csv")
MANDAL_RISK = {(str(s).casefold(), str(d).casefold(), str(m).casefold()): r for s, d, m, r in
               zip(scarcity_mandals["state"], scarcity_mandals["district"], scarcity_mandals["mandal"],
                   scarcity_mandals["risk_pct"])}


def scarcity_risk(level, g):
    """Mandal / district: its own risk. State: average of all its districts."""
    if level == "mandal":
        k = (str(g["state"].iloc[0]).casefold(), str(g["district"].iloc[0]).strip().casefold(),
             str(g["mandal"].iloc[0]).strip().casefold())
        return MANDAL_RISK.get(k)
    if level == "state":
        state = str(g["state"].iloc[0]).casefold()
        risks = [r for (s, d), r in SCARCITY_RISK.items() if s == state]
    else:
        pairs = set(zip(g["state"].astype(str).str.casefold(), g["district"].astype(str).str.strip().str.casefold()))
        risks = [SCARCITY_RISK[p] for p in pairs if p in SCARCITY_RISK]
    return round(sum(risks) / len(risks), 1) if risks else None


official = pd.read_csv("samples.csv")  # readings + state, district, mandal columns
MEDIANS = official[MODEL_INPUTS].median()  # fills missing readings before scoring

db = create_engine(DATABASE_URL, pool_pre_ping=True)
samples_table = Table(
    "samples", MetaData(),
    Column("id", Integer, primary_key=True),
    *[Column(c, String(120), nullable=False) for c in LOCATION],
    *[Column(f, Float) for f in FEATURES],
    Column("created_at", DateTime, server_default=func.now()),
)
samples_table.metadata.create_all(db)  # creates the table on first start

# One independent sample: a location is required, every reading is optional but must be >= 0 (pH 0-14).
Sample = create_model(
    "Sample",
    __config__=ConfigDict(str_strip_whitespace=True),
    **{c: (str, Field(min_length=1)) for c in LOCATION},
    **{f: (float | None, Field(None, ge=0, le=14 if f == "ph" else None)) for f in FEATURES},
)

app = FastAPI(title="Water Quality API")


@app.middleware("http")
async def no_stale_pages(request, call_next):
    """Browsers and Cloudflare must check for a newer page, JS, CSS or map file every time (an unchanged file
    costs only a short "not modified" reply, thanks to its ETag)."""
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.endswith((".html", ".js", ".css", ".geojson")):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.post("/api/samples")
def add_samples(samples: list[Sample]):
    if not 1 <= len(samples) <= MAX_UPLOAD:
        raise HTTPException(422, f"Send between 1 and {MAX_UPLOAD} samples at a time")
    with db.begin() as con:
        con.execute(insert(samples_table), [s.model_dump() for s in samples])
    return {"added": len(samples)}


def dataset(independent: bool) -> pd.DataFrame:
    df = official.assign(source="official")
    if independent:
        cols = [samples_table.c[c] for c in LOCATION + FEATURES + ["created_at"]]
        extra = pd.read_sql(select(*cols), db)
        extra["year"] = pd.to_datetime(extra.pop("created_at")).dt.year  # missing params stay NaN
        df = pd.concat([df, extra.assign(source="independent")], ignore_index=True)
    return df


def num(x, digits=None):
    """Number for JSON: NaN/None -> None; rounded to `digits` significant digits if given."""
    if x is None or pd.isna(x):
        return None
    return float(f"{x:.{digits}g}") if digits else float(x)


def exceed_pct(values: pd.Series, limit: dict):
    """Percent of readings outside the limit (None if there are no readings)."""
    values = values.dropna()
    if values.empty:
        return None
    bad = (values > limit["max"]) | (values < limit.get("min", float("-inf")))
    return round(float(bad.mean()) * 100, 1)


@app.get("/api/model")
def about_model():
    names = {"north": "North India", "south": "South India", "west": "West + Central India",
             "east": "East + North-East India"}
    scores = "; ".join(f'{r["region"]}: accuracy {r["model accuracy"]}, recall {r["model recall"]}, AUC {r["model AUC"]}'
                       for r in SCARCITY_INFO["results"])
    scarcity_info = {"name": SCARCITY_INFO["name"],
                     "method": SCARCITY_INFO["score"] + ". Outlook model: Random Forest per region; " + SCARCITY_INFO["definition"],
                     "trained_on": "IMD gridded rainfall 2000-2026, NASA POWER soil moisture and heat, CWC reservoirs, "
                                   "CGWB groundwater 2022-2025, Census 2011 population; every district and mandal",
                     "summary": f'{SCARCITY_INFO["test"]}. {scores}', "details": SCARCITY_INFO}
    return {**{k: {"name": names[k], **info} for k, (_, info) in MODELS.items()}, "chloride": CHLORIDE_INFO,
            "scarcity": scarcity_info}


def chloride_class(g: pd.DataFrame) -> np.ndarray:
    """Team model: Acceptable / Permissible / Above Permissible chloride, per sample (its imputer fills gaps)."""
    x = g.assign(EstHardness=2.497 * g["Calcium"] + 4.118 * g["Magnesium"])[CHLORIDE_INPUTS].astype(float)
    return CHLORIDE.predict(x.set_axis(CHLORIDE.feature_names_in_, axis=1))


def predict(x: pd.DataFrame, states: pd.Series) -> np.ndarray:
    """Good / Moderate / Poor per sample, using the model of each sample's region."""
    out = np.empty(len(x), dtype=object)
    regions = states.map(region).to_numpy()
    for name in MODELS:
        rows = regions == name
        if rows.any():
            rf = MODELS[name][0]  # each model expects the column names it was trained with
            out[rows] = rf.predict(x[rows].set_axis(rf.feature_names_in_, axis=1))
    return out


@app.get("/api/scarcity/mandals")
def scarcity_mandal_list(state: str, district: str):
    """Scarcity risk for every mandal of one district, highest first."""
    rows = scarcity_mandals[(scarcity_mandals["state"].str.casefold() == state.strip().casefold())
                            & (scarcity_mandals["district"].str.casefold() == district.strip().casefold())]
    return json.loads(rows.sort_values("risk_pct", ascending=False).to_json(orient="records"))


@app.get("/api/scarcity")
def scarcity_list():
    """Scarcity risk next year for every district (from Scarcity_Model.ipynb), highest first."""
    return json.loads(scarcity.to_json(orient="records"))


@app.get("/api/limits")
def limits():
    return LIMITS


@app.get("/api/years")
def years():
    return sorted(int(y) for y in official["year"].unique())


@app.get("/api/independent")
def recent_independent(limit: int = 20):
    limit = max(1, min(limit, 200))
    rows = pd.read_sql(select(samples_table).order_by(samples_table.c.id.desc()).limit(limit), db)
    rows["created_at"] = rows["created_at"].astype(str)
    return json.loads(rows.to_json(orient="records"))  # NaN -> null


@app.get("/api/stream/{level}")
async def stream(level: Literal["state", "district", "mandal"],
                 state: str | None = None, district: str | None = None,
                 independent: bool = False, year: int | None = None):
    df = dataset(independent)
    for col, val in (("state", state), ("district", district)):
        if val:
            df = df[df[col].astype(str).str.strip().str.casefold() == val.strip().casefold()]
    if year is not None:
        df = df[df["year"] == year]

    async def events():
        for _, g in df.groupby(df[level].astype(str).str.strip().str.casefold()):
            x = g[MODEL_INPUTS].astype(float).fillna(MEDIANS)
            classes = await asyncio.to_thread(predict, x, g["state"])  # one region per call
            unusual = anomaly.predict(np.log1p(x)) == -1
            share = pd.Series(classes).value_counts(normalize=True)
            share = {c: round(float(share.get(c, 0)) * 100, 1) for c in ("Good", "Moderate", "Poor")}
            tds, cond = num(g["Solids"].mean()), num(g["Conductivity"].mean())
            row = {
                "name": str(g[level].iloc[0]).strip(),
                "samples": int(len(g)),
                "independent": int((g["source"] == "independent").sum()),
                "good_pct": share["Good"],
                "moderate_pct": share["Moderate"],
                "poor_pct": share["Poor"],
                "anomalies": int(unusual.sum()),
                "safe_pct": round(100 - share["Poor"], 1),  # within permissible limits
                "chloride_above_pct": round(float((chloride_class(g) == "Above Permissible").mean()) * 100, 1),
                "scarcity_risk": scarcity_risk(level, g),
                "ph": num(g["ph"].mean(), 3),
                "tds": None if tds is None else int(tds),
                "conductivity": None if cond is None else int(cond),
                "exceed": {p: exceed_pct(g[p], LIMITS[p]) for p in PARAMS},
                "mean": {p: num(g[p].mean(), 3) for p in PARAMS},
                "tested": {p: int(g[p].notna().sum()) for p in PARAMS},
            }
            yield f"data: {json.dumps(row)}\n\n"
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


app.mount("/geo", StaticFiles(directory="geo"), name="geo")
app.mount("/", StaticFiles(directory="static", html=True), name="static")
