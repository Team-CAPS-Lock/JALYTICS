"""Builds and fills the MySQL database (third normal form, see dbms.sql). The server reads everything from it.

Run it once after setting up MySQL, and again whenever data/samples.csv, the scarcity feature CSVs or
models/scarcity_info.json change:
    python load_db.py        (uses DATABASE_URL, like main.py)

Steps:
1. A database made by an older version (place names in every row) is moved over: its independent tests are kept.
2. The data tables are emptied (official samples, wells, scarcity tables); the tests of the public never are.
3. dbms.sql creates any missing table, the stored procedure and the trigger.
4. Places are added to states, districts and mandals (names already there keep their ids), then the wells,
   the official samples and the scarcity inputs are loaded with the ids of their places.
"""
import json
import os

import pandas as pd
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError

DATA_TABLES = ["official_samples", "wells", "scarcity_state", "scarcity_district", "scarcity_mandal", "scarcity_info"]
OLD_TABLES = ["official_samples", "scarcity_features_district", "scarcity_features_mandal"]   # older layout
READINGS = ["ph", "Hardness", "Solids", "Sulfate", "Conductivity", "Fluoride", "Nitrate", "Arsenic", "Iron", "Uranium",
            "Chloride", "Sodium", "Bicarbonate", "Calcium", "Magnesium", "Alkalinity", "Carbonate", "Silica"]
TEST_READINGS = ["ph", "Conductivity", "Sodium", "Bicarbonate", "Carbonate", "Alkalinity", "Iron", "Hardness", "Solids",
                 "Sulfate", "Chloride"]
DISTRICT_INPUTS = ["monsoon_vs_normal_pct", "october_rain_vs_normal_mm", "october_soil", "october_soil_vs_normal_pct",
                   "summer_soil_vs_normal_pct", "summer_heat", "normal_year_rain", "stage_of_extraction",
                   "stressed_units_pct", "density"]

db = create_engine(os.environ["DATABASE_URL"])


def run_sql_file(file):
    """Runs a .sql file one statement at a time, like the mysql client does (it understands DELIMITER)."""
    delimiter, lines = ";", []
    with db.begin() as con:
        for line in open(file, encoding="utf-8"):
            if line.strip().upper().startswith("DELIMITER"):
                delimiter = line.split()[1]
            else:
                lines.append(line)
                if line.rstrip().endswith(delimiter):
                    statement, lines = "".join(lines).rstrip()[:-len(delimiter)], []
                    try:
                        con.exec_driver_sql(statement)
                    except DBAPIError as problem:
                        if problem.orig.args[0] != 1419:   # 1419: binary logging on, trigger not allowed yet
                            raise
                        print("The trigger was not created: run  SET PERSIST log_bin_trust_function_creators = 1  "
                              "as root, then run load_db.py again")


def key(name) -> str:
    """How MySQL compares names here: spaces at the ends removed, case ignored."""
    return str(name).strip().casefold()


def columns_of(table) -> list:
    tables = inspect(db).get_table_names()
    return [c["name"] for c in inspect(db).get_columns(table)] if table in tables else []


# 1. Independent tests of an older database (with state, district and mandal in every row) are kept aside
old_tests = {}
for table in ("samples", "samples_deleted"):
    if "state" in columns_of(table):
        old_tests[table] = pd.read_sql(f"SELECT * FROM {table}", db)
        with db.begin() as con:
            con.exec_driver_sql(f"DROP TABLE {table}")
        print(f"{table}: {len(old_tests[table])} rows of the older layout kept aside")

# 2. Data tables are rebuilt on every run (official samples first: they point to the wells)
with db.begin() as con:
    con.exec_driver_sql("SET FOREIGN_KEY_CHECKS = 0")
    for table in DATA_TABLES + OLD_TABLES:
        con.exec_driver_sql(f"DROP TABLE IF EXISTS {table}")
    con.exec_driver_sql("SET FOREIGN_KEY_CHECKS = 1")

# 3. Tables, stored procedure and trigger
run_sql_file("dbms.sql")

# 4. Places: every state, district and mandal named in the data or in a kept test
samples = pd.read_csv("data/samples.csv", low_memory=False)
districts_in = pd.read_csv("data/scarcity_features_district.csv")
mandals_in = pd.read_csv("data/scarcity_features_mandal.csv")
kept = pd.concat(list(old_tests.values()), ignore_index=True) if old_tests else pd.DataFrame(columns=["state", "district", "mandal"])
for frame in (samples, districts_in, mandals_in, kept):
    for col in ("state", "district", "mandal"):
        if col in frame:
            frame[col] = frame[col].astype(str).str.strip()
# The scarcity files come first, so their spelling of a name is the one kept (names differing only in case are one place)
sources = [mandals_in, districts_in, samples, kept]
places = pd.concat([f[[c for c in ("state", "district", "mandal") if c in f]] for f in sources], ignore_index=True)


def add_names(sql, rows):
    with db.begin() as con:
        for start in range(0, len(rows), 5000):
            con.execute(text(sql), rows[start:start + 5000])


add_names("INSERT IGNORE INTO states (name) VALUES (:name)",
          [{"name": n} for n in places["state"].drop_duplicates()])
state_id = {key(n): i for i, n in db.connect().execute(text("SELECT state_id, name FROM states")).all()}

pairs = places[["state", "district"]].dropna().drop_duplicates()
add_names("INSERT IGNORE INTO districts (state_id, name) VALUES (:state_id, :name)",
          [{"state_id": state_id[key(s)], "name": d} for s, d in pairs.itertuples(index=False)])
district_id = {(s, key(n)): i for i, s, n in db.connect().execute(text("SELECT district_id, state_id, name FROM districts")).all()}


def district_of(state, district):
    return district_id[(state_id[key(state)], key(district))]


triples = places[["state", "district", "mandal"]].dropna().drop_duplicates()
add_names("INSERT IGNORE INTO mandals (district_id, name) VALUES (:district_id, :name)",
          [{"district_id": district_of(s, d), "name": m} for s, d, m in triples.itertuples(index=False)])
mandal_id = {(d, key(n)): i for i, d, n in db.connect().execute(text("SELECT mandal_id, district_id, name FROM mandals")).all()}


def mandal_of(state, district, mandal):
    return mandal_id[(district_of(state, district), key(mandal))]


print(f"places: {len(state_id)} states, {len(district_id)} districts, {len(mandal_id)} mandals")

# Wells: the station of a sample is "state|district|station|latitude|longitude"; a well belongs to one mandal
samples["mandal_id"] = [mandal_of(s, d, m) for s, d, m in zip(samples["state"], samples["district"], samples["mandal"])]
parts = samples["station"].astype(str).str.split("|", expand=True)
samples["well_name"] = parts[2].str.strip()
samples["latitude"] = pd.to_numeric(parts[3], errors="coerce")
samples["longitude"] = pd.to_numeric(parts[4], errors="coerce")
wells = samples[["mandal_id", "station"]].drop_duplicates().reset_index(drop=True)
wells["well_id"] = wells.index + 1
samples = samples.merge(wells, on=["mandal_id", "station"], how="left")
well_rows = samples.drop_duplicates("well_id")[["well_id", "mandal_id", "well_name", "latitude", "longitude"]]
well_rows.rename(columns={"well_name": "name"}).to_sql("wells", db, if_exists="append", index=False, chunksize=5000, method="multi")
samples[["well_id", "year"] + READINGS].to_sql("official_samples", db, if_exists="append", index=False, chunksize=5000, method="multi")
print(f"wells: {len(well_rows)}; official_samples: {len(samples)} rows from data/samples.csv")

# Scarcity inputs, each with the place it describes
states_part = districts_in.drop_duplicates("state")[["state", "region", "reservoir_vs_normal_pct"]].copy()
states_part.insert(0, "state_id", [state_id[key(s)] for s in states_part.pop("state")])
states_part.to_sql("scarcity_state", db, if_exists="append", index=False, method="multi")
district_part = districts_in[DISTRICT_INPUTS].copy()
district_part.insert(0, "district_id", [district_of(s, d) for s, d in zip(districts_in["state"], districts_in["district"])])
district_part.to_sql("scarcity_district", db, if_exists="append", index=False, method="multi")
mandal_part = pd.DataFrame({"mandal_id": [mandal_of(s, d, m) for s, d, m in zip(mandals_in["state"], mandals_in["district"], mandals_in["mandal"])],
                            "monsoon_vs_normal_pct": mandals_in["monsoon_vs_normal_pct"]})
mandal_part.to_sql("scarcity_mandal", db, if_exists="append", index=False, chunksize=5000, method="multi")
info = json.dumps(json.load(open("models/scarcity_info.json", encoding="utf-8")), ensure_ascii=False)
with db.begin() as con:
    con.execute(text("INSERT INTO scarcity_info (info_id, season, info) VALUES (1, :season, :info)"),
                {"season": districts_in["season"].iloc[0], "info": info})
print(f"scarcity: {len(states_part)} states, {len(district_part)} districts, {len(mandal_part)} mandals")

# Independent tests of an older database, moved over with their ids and dates
for table, rows in old_tests.items():
    rows = rows.copy()
    rows["mandal_id"] = [mandal_of(s, d, m) for s, d, m in zip(rows["state"], rows["district"], rows["mandal"])]
    keep = ["id", "mandal_id"] + [c for c in TEST_READINGS if c in rows] + ["created_at"]
    if table == "samples_deleted":
        keep = ["archive_id"] + keep + ["deleted_at"]
    rows[keep].to_sql(table, db, if_exists="append", index=False, method="multi")
    print(f"{table}: {len(rows)} rows moved over")
