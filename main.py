"""Scores water samples with the models and streams region stats to the UI (Server-Sent Events).

Four regional Random Forests (models/*_model.pkl, described in models/quality_models.json), each trained in its
region's own notebook in notebooks/. Each region has its own inputs, chosen from its own data (4 to 6 readings),
and all answer Good / Moderate / Poor (BIS IS 10500). An Isolation Forest (models/anomaly.pkl) flags unusual samples.
Model details are served at /api/model.

All data is read from MySQL (set DATABASE_URL), a database in third normal form defined in dbms.sql; build and fill
it with `python load_db.py`. Official CGWB samples (official_samples, read-only here) belong to a well, a well to a
mandal, a mandal to a district and a district to a state. Samples added by independent users go to the table samples
and are only included when the UI asks for them. Independent samples have full CRUD
(POST / GET /api/independent / PUT / DELETE); updates go through the stored procedure update_sample and deletes are
copied to samples_deleted by a trigger (both in dbms.sql). Changing or deleting needs role=admin.
"""
import asyncio
import html
import json
import os
import urllib.parse
import warnings
from typing import Literal

import joblib
import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ConfigDict, Field, create_model
from sklearn.exceptions import InconsistentVersionWarning
from sqlalchemy import Float, MetaData, create_engine, delete, func, insert, select, text
from sqlalchemy.exc import DBAPIError, InvalidRequestError

# The anomaly and scarcity models were pickled with scikit-learn 1.9.0, so loading them under 1.9.1 warns once per
# tree model. Only that one category is silenced.
warnings.filterwarnings("ignore", category=InconsistentVersionWarning)

# Water-quality models: one per region, each with its own inputs. quality_models.json describes them all.
QUALITY_INFO = json.load(open("models/quality_models.json", encoding="utf-8"))
REGIONS = QUALITY_INFO["regions"]
QUALITY_INPUTS = sorted({c for r in REGIONS.values() for c in r["model_inputs"]})   # every region's inputs
# Columns of an independent sample: model inputs + extra readings. Keep in sync with FEATURES in app.js.
FEATURES = ["ph", "Conductivity", "Sodium", "Bicarbonate", "Carbonate", "Alkalinity", "Iron", "Hardness", "Solids",
            "Sulfate", "Chloride"]
assert set(QUALITY_INPUTS) <= set(FEATURES), "every model input must be a field of an independent sample"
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

# Each sample is scored by the model of its state's region (see region()); states in no list use the North model.
MODELS = {name: joblib.load(r["file"]) for name, r in REGIONS.items()}
anomaly = joblib.load("models/anomaly.pkl")   # Isolation Forest: -1 = unusual sample
ANOMALY_INPUTS = ["ph", "Conductivity", "Sodium", "Bicarbonate"]   # same order as anomaly.feature_names_in_


def unusual_samples(x: pd.DataFrame) -> np.ndarray:
    """True for samples the Isolation Forest flags. It was fitted on log1p of ANOMALY_INPUTS, with these column names.
    Readings are clipped at 0 first (negative values are not physical and would make log1p NaN); x is already
    median-filled, and fillna(0) below only guards against a column with no median at all."""
    inputs = pd.DataFrame(x.to_numpy(dtype=float), columns=list(anomaly.feature_names_in_), index=x.index)
    return anomaly.predict(np.log1p(inputs.clip(lower=0).fillna(0))) == -1


def region(state) -> str:
    s = str(state).strip().casefold()
    return next((name for name, r in REGIONS.items() if s in r["states"]), "north")


# Water scarcity score (notebooks/Scarcity_Model.ipynb): the model inputs per district and mandal and the model
# description are in MySQL (load_db.py). The score is predicted from them on every request.
db = create_engine(DATABASE_URL, pool_pre_ping=True)
# The database is in third normal form (dbms.sql): states > districts > mandals > wells > official samples, public
# tests per mandal, and each scarcity input with the place it describes. load_db.py builds and fills it.
TABLES = ["states", "districts", "mandals", "wells", "official_samples", "samples", "samples_deleted",
          "scarcity_state", "scarcity_district", "scarcity_mandal", "scarcity_info"]
schema = MetaData()
try:
    schema.reflect(db, only=TABLES)
except InvalidRequestError as missing:
    raise SystemExit(f"{missing}\nRun  python load_db.py  to build the database")
if "mandal_id" not in schema.tables["samples"].c:
    raise SystemExit("The database has the older layout: run  python load_db.py  (it keeps the independent tests)")
states_table, districts_table, mandals_table, wells_table = (schema.tables[t] for t in TABLES[:4])
official_table, samples_table = schema.tables["official_samples"], schema.tables["samples"]
scarcity_state_table, scarcity_district_table = schema.tables["scarcity_state"], schema.tables["scarcity_district"]
scarcity_mandal_table, scarcity_info_table = schema.tables["scarcity_mandal"], schema.tables["scarcity_info"]
for table in schema.tables.values():
    for column in table.c:
        if isinstance(column.type, Float):
            column.type.asdecimal = False  # MySQL DOUBLE would otherwise come back as Decimal, not float

# Place names as columns of a query, and the joins that reach them
STATE = states_table.c.name.label("state")
DISTRICT = districts_table.c.name.label("district")
MANDAL = mandals_table.c.name.label("mandal")
MANDAL_PLACES = mandals_table.join(districts_table).join(states_table)       # a mandal with its district and state


def where_place(query, state=None, district=None):
    """Only the rows of one state, or of one district (MySQL compares the names ignoring case)."""
    if state:
        query = query.where(states_table.c.name == state.strip())
    if district:
        query = query.where(districts_table.c.name == district.strip())
    return query



def query(statement) -> list:
    """Rows of a SELECT, as tuples."""
    with db.connect() as con:
        return con.execute(statement).all()


SEASON, info_text = query(select(scarcity_info_table.c.season, scarcity_info_table.c.info))[0]
SCARCITY_INFO = json.loads(info_text)  # model description for /api/model

# The four scarcity Random Forests (one per region), loaded once. They are only models; scores are predicted per request.
SCARCITY_FEATURES = SCARCITY_INFO["inputs"]
SCARCITY_MODELS = {r: joblib.load(f"models/scarcity_{r}.pkl") for r in ("north", "south", "west", "east")}
for scarcity_model in SCARCITY_MODELS.values():
    scarcity_model.n_jobs = 1  # a few hundred rows: threads would cost more than they save
SCARCITY_WEIGHTS = {"rain_score": 0.40, "reservoir_score": 0.30, "outlook_score": 0.20, "groundwater_score": 0.10}


def between_0_and_1(values):
    return values.clip(lower=0, upper=1)


def scarcity_score(rows):
    """0-100 score from the indicators (same as scarcity_score() in step 7 of the notebook)."""
    rows["reservoir_vs_normal_pct"] = rows["reservoir_vs_normal_pct"].astype(float)  # None -> NaN when a state has none
    rows["rain_score"] = between_0_and_1(-rows["monsoon_vs_normal_pct"] / 60)
    rows["reservoir_score"] = between_0_and_1(-rows["reservoir_vs_normal_pct"] / 60)
    rows["outlook_score"] = rows["outlook_pct"] / 100
    rows["groundwater_score"] = between_0_and_1((rows["stage_of_extraction"] - 60) / 40)
    total = 0
    weight_used = 0
    for column, weight in SCARCITY_WEIGHTS.items():
        known = rows[column].notna()
        total = total + rows[column].fillna(0) * weight
        weight_used = weight_used + known * weight
    rows["risk_pct"] = (total / weight_used * 100).round(1)
    return rows


def district_scores(state=None, district=None) -> pd.DataFrame:
    """Reads the inputs of the districts from MySQL, predicts the drought outlook and scores them (every request)."""
    inputs = [c for c in scarcity_district_table.c if c.name != "district_id"]
    q = (select(STATE, DISTRICT, scarcity_state_table.c.region, scarcity_state_table.c.reservoir_vs_normal_pct, *inputs)
         .select_from(scarcity_district_table.join(districts_table).join(states_table).join(scarcity_state_table)))
    rows = pd.read_sql(where_place(q, state, district), db)
    rows.columns = [str(c) for c in rows.columns]  # plain names, as the models were trained with
    rows["season"] = SEASON
    rows["outlook_pct"] = 0.0
    for name, model in SCARCITY_MODELS.items():
        own = rows["region"] == name
        if own.any():
            rows.loc[own, "outlook_pct"] = model.predict_proba(rows.loc[own, SCARCITY_FEATURES])[:, 1] * 100
    for col in ("outlook_pct", "monsoon_vs_normal_pct", "october_soil_vs_normal_pct"):
        rows[col] = rows[col].round(1)  # the notebook rounds these before it scores
    rows = scarcity_score(rows)
    columns = ["state", "district", "region", "outlook_pct", "monsoon_vs_normal_pct", "october_rain_vs_normal_mm",
               "october_soil_vs_normal_pct", "stage_of_extraction", "stressed_units_pct", "density", "season",
               "reservoir_vs_normal_pct", "rain_score", "reservoir_score", "outlook_score", "groundwater_score",
               "risk_pct"]
    return rows[columns].sort_values("risk_pct", ascending=False, kind="mergesort")


def mandal_scores(state=None, district=None) -> pd.DataFrame:
    """Mandals: their own monsoon rain from MySQL, the other inputs (and the outlook) from their district."""
    q = (select(STATE, DISTRICT, MANDAL, scarcity_mandal_table.c.monsoon_vs_normal_pct)
         .select_from(scarcity_mandal_table.join(MANDAL_PLACES)))
    rows = pd.read_sql(where_place(q, state, district), db)
    rows["monsoon_vs_normal_pct"] = rows["monsoon_vs_normal_pct"].round(1)
    parts = district_scores(state, district)[["state", "district", "outlook_pct", "stage_of_extraction",
                                              "reservoir_vs_normal_pct"]]
    rows = scarcity_score(rows.merge(parts, on=["state", "district"], how="inner"))
    rows = rows[["state", "district", "mandal", "risk_pct", "monsoon_vs_normal_pct", "reservoir_vs_normal_pct"]]
    return rows.sort_values("risk_pct", ascending=False, kind="mergesort")


def scarcity_risks(level) -> dict:
    """Risk of every place of one level, predicted now from MySQL. Keys are lower-case names."""
    if level == "mandal":
        rows = mandal_scores()
        keys = zip(rows["state"], rows["district"], rows["mandal"])
    else:
        rows = district_scores()
        keys = zip(rows["state"], rows["district"])
    return {tuple(str(k).strip().casefold() for k in key): r for key, r in zip(keys, rows["risk_pct"])}


def scarcity_risk(level, g, risks):
    """Mandal / district: its own risk. State: average of all its districts."""
    if level == "mandal":
        k = tuple(str(g[c].iloc[0]).strip().casefold() for c in ("state", "district", "mandal"))
        return risks.get(k)
    if level == "state":
        state = str(g["state"].iloc[0]).strip().casefold()
        found = [r for (s, d), r in risks.items() if s == state]
    else:
        pairs = set(zip(g["state"].astype(str).str.strip().str.casefold(),
                        g["district"].astype(str).str.strip().str.casefold()))
        found = [risks[p] for p in pairs if p in risks]
    return round(sum(found) / len(found), 1) if found else None


# Fills missing readings before the anomaly check (the water-quality Random Forests handle missing readings themselves)
MEDIANS = pd.read_sql(select(*[official_table.c[c] for c in ANOMALY_INPUTS]), db).median()


def mandal_id(con, state, district, mandal) -> int:
    """Id of a mandal, adding its state, district or mandal when the name is new (as the procedure update_sample does)."""
    con.execute(text("INSERT IGNORE INTO states (name) VALUES (:name)"), {"name": state})
    s = con.execute(text("SELECT state_id FROM states WHERE name = :name"), {"name": state}).scalar_one()
    con.execute(text("INSERT IGNORE INTO districts (state_id, name) VALUES (:s, :name)"), {"s": s, "name": district})
    d = con.execute(text("SELECT district_id FROM districts WHERE state_id = :s AND name = :name"),
                    {"s": s, "name": district}).scalar_one()
    con.execute(text("INSERT IGNORE INTO mandals (district_id, name) VALUES (:d, :name)"), {"d": d, "name": mandal})
    return con.execute(text("SELECT mandal_id FROM mandals WHERE district_id = :d AND name = :name"),
                       {"d": d, "name": mandal}).scalar_one()


# What each role may do with independent samples. The UI sends the role chosen in its header menu (?role=).
RIGHTS = {"admin": {"create", "update", "delete"}, "user": {"create"}}
Role = Literal["admin", "user"]


def check_role(role: str, action: str):
    if action not in RIGHTS[role]:
        raise HTTPException(403, f"Only an admin may {action} independent tests (role: {role})")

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
    if path.endswith(("/", ".html", ".js", ".css", ".geojson")):  # "/" is a page too
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.post("/api/samples")
def add_samples(samples: list[Sample], role: Role = "user"):
    """Create: adds independent tests (a JSON list of 1 to 10,000)."""
    check_role(role, "create")
    if not 1 <= len(samples) <= MAX_UPLOAD:
        raise HTTPException(422, f"Send between 1 and {MAX_UPLOAD} samples at a time")
    with db.begin() as con:   # one transaction: all samples are added, or none
        ids, rows = {}, []
        for s in samples:
            place = (s.state, s.district, s.mandal)
            if place not in ids:
                ids[place] = mandal_id(con, *place)
            rows.append({"mandal_id": ids[place], **s.model_dump(exclude=set(LOCATION))})
        con.execute(insert(samples_table), rows)
    return {"added": len(samples)}


@app.put("/api/samples/{sample_id}")
def update_sample(sample_id: int, sample: Sample, role: Role = "user"):
    """Update: replaces one independent test, through the stored procedure update_sample (dbms.sql)."""
    check_role(role, "update")
    names = ", ".join(":" + c for c in LOCATION + FEATURES)   # the procedure's parameters, in this order
    try:
        with db.begin() as con:
            row = con.execute(text(f"CALL update_sample(:id, {names})"), {"id": sample_id, **sample.model_dump()})
            return dict(row.mappings().first())
    except DBAPIError as problem:
        if problem.orig.args[0] != 1644:   # 1644: an error raised by SIGNAL inside the procedure
            raise
        message = problem.orig.args[1]
        raise HTTPException(404 if message.startswith("No independent test") else 422, message)


@app.delete("/api/samples/{sample_id}")
def delete_sample(sample_id: int, role: Role = "user"):
    """Delete: removes one independent test. The trigger samples_before_delete first copies it to samples_deleted."""
    check_role(role, "delete")
    with db.begin() as con:
        deleted = con.execute(delete(samples_table).where(samples_table.c.id == sample_id)).rowcount
    if not deleted:
        raise HTTPException(404, "No independent test with this id")
    return {"deleted": sample_id}


def dataset(independent: bool, state=None, district=None, year=None) -> pd.DataFrame:
    """Samples of one region with their place names, read from MySQL."""
    readings = [c for c in official_table.c if c.name not in ("sample_id", "well_id", "year")]
    official = (select(STATE, DISTRICT, MANDAL, official_table.c.year, *readings)
                .select_from(official_table.join(wells_table).join(MANDAL_PLACES)))
    official = where_place(official, state, district)
    if year is not None:
        official = official.where(official_table.c.year == year)
    df = pd.read_sql(official, db).assign(source="official")
    if independent:
        extra = (select(STATE, DISTRICT, MANDAL, *[samples_table.c[c] for c in FEATURES + ["created_at"]])
                 .select_from(samples_table.join(MANDAL_PLACES)))
        extra = pd.read_sql(where_place(extra, state, district), db)
        extra["year"] = pd.to_datetime(extra.pop("created_at")).dt.year  # missing params stay NaN
        if year is not None:
            extra = extra[extra["year"] == year]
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
    """Water-quality models (one per region, each with its own inputs) and the scarcity score."""
    quality = {k: QUALITY_INFO[k] for k in ("classes", "label", "method")}
    return {"quality": {**quality, "regions": REGIONS}, "scarcity": SCARCITY_INFO}


def predict(x: pd.DataFrame, states: pd.Series) -> np.ndarray:
    """Good / Moderate / Poor per sample, using the model of each sample's region."""
    out = np.empty(len(x), dtype=object)
    regions = states.map(region).to_numpy()
    for name, model in MODELS.items():
        rows = regions == name
        if rows.any():
            out[rows] = model.predict(x.loc[rows, REGIONS[name]["model_inputs"]])  # the region's own inputs
    return out


@app.get("/api/scarcity/mandals")
def scarcity_mandal_list(state: str, district: str):
    """Scarcity score for every mandal of one district, highest first (predicted now)."""
    return json.loads(mandal_scores(state, district).to_json(orient="records"))


@app.get("/api/scarcity")
def scarcity_list():
    """Scarcity score for every district, highest first (predicted now)."""
    return json.loads(district_scores().to_json(orient="records"))


@app.get("/api/limits")
def limits():
    return LIMITS


@app.get("/api/years")
def years():
    official = {int(y) for (y,) in query(select(official_table.c.year).distinct())}
    own = {int(y) for (y,) in query(select(func.year(samples_table.c.created_at)).distinct()) if y is not None}
    return sorted(official | own)  # official sample years plus the years of independent samples


@app.get("/api/independent")
def recent_independent(limit: int = 20):
    limit = max(1, min(limit, 200))
    q = (select(samples_table.c.id, STATE, DISTRICT, MANDAL, *[samples_table.c[c] for c in FEATURES], samples_table.c.created_at)
         .select_from(samples_table.join(MANDAL_PLACES)).order_by(samples_table.c.id.desc()).limit(limit))
    rows = pd.read_sql(q, db)
    rows["created_at"] = rows["created_at"].astype(str)
    return json.loads(rows.to_json(orient="records"))  # NaN -> null


@app.get("/api/stream/{level}")
async def stream(level: Literal["state", "district", "mandal"],
                 state: str | None = None, district: str | None = None,
                 independent: bool = False, year: int | None = None):
    df = await asyncio.to_thread(dataset, independent, state, district, year)  # query MySQL
    risks = await asyncio.to_thread(scarcity_risks, level)  # scarcity predicted once for this request

    async def events():
        for _, g in df.groupby(df[level].astype(str).str.strip().str.casefold()):
            x = g[QUALITY_INPUTS].astype(float)   # missing readings stay missing
            classes = await asyncio.to_thread(predict, x, g["state"])  # one region per call
            unusual = unusual_samples(g[ANOMALY_INPUTS].astype(float).fillna(MEDIANS))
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
                "scarcity_risk": scarcity_risk(level, g, risks),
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


# ---- Estimates for regions with no samples, from their nearest regions that have samples (only on request) ----
GEO_FILES = {"state": ("geo/states.geojson", "ST_NM"), "district": ("geo/districts.geojson", "DISTRICT"),
             "mandal": ("geo/mandals.geojson", "MANDAL")}
PLACE_COLUMNS = {"state": ["state"], "district": ["state", "district"], "mandal": ["state", "district", "mandal"]}
NEIGHBOURS = 3                                            # nearest regions with samples that are used
MAX_KM = {"state": 300, "district": 150, "mandal": 60}    # regions farther away than this are not used


def centre(geometry) -> tuple:
    """Rough centre (longitude, latitude) of a map shape: the mean point of the outline of its largest part."""
    parts = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    outline = np.array(max((part[0] for part in parts), key=len))
    return float(outline[:, 0].mean()), float(outline[:, 1].mean())


def place_key(names) -> tuple:
    return tuple(str(n).strip().casefold() for n in names)


PLACES = {}   # level -> {(state, district, mandal) in lower case: (name on the map, longitude, latitude)}
for level_name, (geo_file, name_field) in GEO_FILES.items():
    with open(geo_file, encoding="utf-8") as f:
        features = [x for x in json.load(f)["features"] if x.get("geometry")]
    fields = ["ST_NM", "DISTRICT", "MANDAL"][:len(PLACE_COLUMNS[level_name])]
    PLACES[level_name] = {place_key(x["properties"][c] for c in fields): (x["properties"][name_field], *centre(x["geometry"]))
                          for x in features}


def km_between(lon1, lat1, lon2, lat2):
    """Great-circle distance in km (haversine); lon2 / lat2 may be arrays."""
    lon1, lat1, lon2, lat2 = map(np.radians, (lon1, lat1, lon2, lat2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * np.arcsin(np.sqrt(a))


@app.get("/api/estimate/{level}")
def estimate_empty(level: Literal["state", "district", "mandal"], state: str | None = None, district: str | None = None,
                   independent: bool = False, year: int | None = None):
    """Regions of this view that have no samples, estimated from up to 3 nearest regions that have samples.
    The neighbours' samples are scored with the model of the empty region's own state, and each neighbour counts
    in proportion to 1 / distance. Estimated rows have 0 samples of their own and list the neighbours used."""
    columns = PLACE_COLUMNS[level]
    # Neighbours may lie across the parent's border: districts and states look at all of India, mandals at the state
    df = dataset(independent, state if level == "mandal" else None, None, year)
    keys = pd.Series(list(zip(*(df[c].astype(str).str.strip().str.casefold() for c in columns))), index=df.index)
    groups = {k: g for k, g in df.groupby(keys) if k in PLACES[level]}
    if not groups:
        return []
    known = list(groups)
    lons = np.array([PLACES[level][k][1] for k in known])
    lats = np.array([PLACES[level][k][2] for k in known])
    view = place_key([v for v in (state, district) if v])
    risks = scarcity_risks(level)
    rows = []
    for k, (name, lon, lat) in PLACES[level].items():
        if k[:len(view)] != view or k in groups:
            continue   # outside this view, or it has samples of its own
        km = km_between(lon, lat, lons, lats)
        near = [i for i in np.argsort(km)[:NEIGHBOURS] if km[i] <= MAX_KM[level]]
        if not near:
            continue
        pooled = pd.concat([groups[known[i]] for i in near], ignore_index=True)
        weight = np.concatenate([np.full(len(groups[known[i]]), 1 / max(km[i], 1) / len(groups[known[i]])) for i in near])
        classes = predict(pooled[QUALITY_INPUTS].astype(float), pd.Series([k[0]] * len(pooled)))
        share = {c: round(float(weight[classes == c].sum() / weight.sum()) * 100, 1) for c in ("Good", "Moderate", "Poor")}
        tds, cond = num(pooled["Solids"].mean()), num(pooled["Conductivity"].mean())
        rows.append({
            "name": name, "samples": 0, "independent": 0, "estimated": True,
            "neighbours": [{"name": str(groups[known[i]][columns[-1]].iloc[0]).strip(), "km": int(round(km[i])),
                            "samples": len(groups[known[i]])} for i in near],
            "good_pct": share["Good"], "moderate_pct": share["Moderate"], "poor_pct": share["Poor"],
            "safe_pct": round(100 - share["Poor"], 1), "anomalies": 0,
            "scarcity_risk": scarcity_risk(level, pd.DataFrame([dict(zip(columns, k))]), risks),
            "ph": num(pooled["ph"].mean(), 3), "tds": None if tds is None else int(tds),
            "conductivity": None if cond is None else int(cond),
            "exceed": {p: exceed_pct(pooled[p], LIMITS[p]) for p in PARAMS},
            "mean": {p: num(pooled[p].mean(), 3) for p in PARAMS},
            "tested": {p: 0 for p in PARAMS},   # no readings of its own
        })
    return rows


# ---- Public data explorer: /data lists the files under data/, /data/<file> previews or downloads one (read-only) ----
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
DATA_EXT = (".csv", ".geojson", ".json")
DATA_SKIP = ("imd", "weather")  # big download caches, not data sets
DATA_INFO = {  # one line per known file (a path ending in "/" matches a whole folder)
    "samples.csv": "Cleaned CGWB water samples, as used by the dashboard.",
    "raw/": "CGWB source file for one region (input of the offline cleaning step).",
    "scarcity_predictions.csv": "Water scarcity scores per district.",
    "scarcity_mandal_predictions.csv": "Water scarcity scores per mandal.",
    "scarcity_features_district.csv": "Scarcity model inputs per district for this season (loaded into MySQL, predicted live).",
    "scarcity_features_mandal.csv": "Mandal monsoon rain vs normal for this season (loaded into MySQL, used in the live score).",
    "imd_rain_district.csv": "IMD rainfall per district.",
    "imd_rain_mandal.csv": "IMD rainfall per mandal.",
    "weather.csv": "NASA POWER weather per district.",
    "groundwater.csv": "CGWB groundwater assessment 2022-2025.",
    "census_2011_districts.csv": "Census 2011 figures per district.",
    "districts.csv": "District list.",
    "reservoirs_2026.csv": "CWC reservoir storage, 2026.",
    "geoBoundaries-IND-ADM3_simplified.geojson": "geoBoundaries sub-district (mandal) boundaries, the source of geo/mandals.geojson.",
}
PAGE = ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>{title}</title><link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@picocss/pico@2/css/pico.min.css">'
        '<style>table{{font-size:.8rem}} td,th{{padding:.25rem .5rem;white-space:nowrap}} .wide{{overflow-x:auto}}</style></head>'
        '<body><main class="container-fluid"><p><a href="/">Dashboard</a> | <a href="/data">Data files</a> | <a href="/docs">API docs</a></p>{body}</main></body></html>')
_file_stats = {}  # path -> (rows, columns), computed once


def data_files() -> list[str]:
    """Every .csv / .geojson / .json under data/ (relative paths with /), without the cache folders."""
    found = []
    for folder, dirs, names in os.walk(DATA_DIR):
        if folder == DATA_DIR:
            dirs[:] = [d for d in dirs if d not in DATA_SKIP]
        found += [os.path.relpath(os.path.join(folder, n), DATA_DIR).replace(os.sep, "/") for n in names if n.lower().endswith(DATA_EXT)]
    return sorted(found)


def data_info(path: str) -> str:
    return DATA_INFO.get(path) or next((t for k, t in DATA_INFO.items() if k.endswith("/") and path.startswith(k)), "")


def file_stats(path: str):
    """(rows, columns) of a file; CSV rows = lines - 1, GeoJSON rows = features. Counted once, then cached."""
    if path not in _file_stats:
        full = os.path.join(DATA_DIR, path)
        if path.endswith(".csv"):
            with open(full, "rb") as f:
                rows = sum(1 for _ in f) - 1
            _file_stats[path] = (rows, len(pd.read_csv(full, nrows=0, encoding="utf-8-sig").columns))
        elif path.endswith(".geojson"):
            with open(full, encoding="utf-8") as f:
                feats = json.load(f)["features"]
            _file_stats[path] = (len(feats), len(feats[0]["properties"]) if feats else 0)
        else:
            _file_stats[path] = (None, None)
    return _file_stats[path]


def html_table(columns, rows) -> str:
    head = "".join(f"<th>{html.escape(str(c))}</th>" for c in columns)
    body = "".join("<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in r) + "</tr>" for r in rows)
    return f'<div class="wide"><table class="striped"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


@app.get("/data", response_class=HTMLResponse)
def data_index():
    rows = []
    for p in data_files():
        n, cols = file_stats(p)
        mb = os.path.getsize(os.path.join(DATA_DIR, p)) / 1e6
        link = urllib.parse.quote(p)
        rows.append(f'<tr><td>{html.escape(p)}</td><td>{mb:.2f}</td><td>{"" if n is None else f"{n:,}"}</td><td>{cols or ""}</td>'
                    f'<td style="white-space:normal">{html.escape(data_info(p))}</td>'
                    f'<td><a href="/data/{link}">Preview</a> | <a href="/data/{link}?download=1">Download</a></td></tr>')
    table = ("<table class='striped'><thead><tr><th>File</th><th>MB</th><th>Rows</th><th>Columns</th><th>Description</th><th></th></tr></thead>"
             f"<tbody>{''.join(rows)}</tbody></table>")
    return PAGE.format(title="Jalytics data", body=f"<h1>Jalytics data files</h1><p>Open data behind the dashboard (read-only). "
                       f"Rows = records (CSV) or features (GeoJSON).</p><div class='wide'>{table}</div>")


@app.get("/data/{path:path}")
def data_file(path: str, rows: int = 100, q: str = "", download: int = 0):
    full = os.path.realpath(os.path.join(DATA_DIR, path))
    # Only a file from the listing is served: this blocks "..", other folders, and the cache folders
    if os.path.relpath(full, DATA_DIR).replace(os.sep, "/") not in data_files() or not os.path.isfile(full):
        raise HTTPException(404, "Not found")
    if download:
        return FileResponse(full, filename=os.path.basename(full))
    rows = min(max(rows, 1), 1000)
    q = q.strip()
    n, cols = file_stats(path)
    if path.endswith(".csv"):
        shown, columns = [], []
        for chunk in pd.read_csv(full, dtype=str, keep_default_na=False, encoding="utf-8-sig", encoding_errors="replace", chunksize=20000):
            columns = list(chunk.columns)
            if q:  # keep the rows where any cell contains the text
                chunk = chunk[chunk.apply(lambda c: c.str.contains(q, case=False, regex=False)).any(axis=1)]
            shown += chunk.head(rows - len(shown)).values.tolist()
            if len(shown) >= rows:
                break  # enough rows: the rest of the file is not read
    elif path.endswith(".geojson"):
        with open(full, encoding="utf-8") as f:
            feats = [x["properties"] for x in json.load(f)["features"]]
        columns = list(feats[0]) if feats else []
        if q:
            feats = [p for p in feats if q.lower() in " ".join(map(str, p.values())).lower()]
        shown = [[p.get(c, "") for c in columns] for p in feats[:rows]]
    else:
        with open(full, encoding="utf-8", errors="replace") as f:
            return HTMLResponse(PAGE.format(title=path, body=f"<h1>{html.escape(path)}</h1><pre>{html.escape(f.read(20000))}</pre>"))
    form = (f'<form method="get" role="group"><input name="q" value="{html.escape(q, quote=True)}" placeholder="Search text (any column)">'
            f'<input type="number" name="rows" min="1" max="1000" value="{rows}"><button>Show</button></form>')
    link = urllib.parse.quote(path)
    head = (f"<h1>{html.escape(path)}</h1><p>{html.escape(data_info(path))}</p><p>{n:,} {'features' if path.endswith('.geojson') else 'rows'}, "
            f"{len(columns)} columns. <a href='/data/{link}?download=1'>Download</a> | <a href='/data'>All files</a></p>{form}"
            f"<p>Showing {len(shown)} {'matching ' if q else ''}rows.</p>")
    return HTMLResponse(PAGE.format(title=path, body=head + html_table(columns, shown)))


app.mount("/geo", StaticFiles(directory="geo"), name="geo")
app.mount("/", StaticFiles(directory="static", html=True), name="static")
