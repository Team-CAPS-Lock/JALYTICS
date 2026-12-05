"""Fills the MySQL database with all the dashboard's data. The server reads everything from these tables.

Run it once after setting up MySQL, and again whenever data/samples.csv, the scarcity feature CSVs or models/scarcity_info.json change:
    python load_db.py        (uses DATABASE_URL, like main.py)

Tables (each one is replaced on every run):
- official_samples:   CGWB groundwater samples (data/samples.csv, built offline from the CGWB files)
- scarcity_features_district: scarcity model inputs per district for 2026, with the reservoir figure of its state
                              (data/scarcity_features_district.csv, saved by notebooks/Scarcity_Model.ipynb)
- scarcity_features_mandal:   each mandal's own monsoon rain vs normal (data/scarcity_features_mandal.csv)
- scarcity_info:      description of the scarcity model, one JSON text (models/scarcity_info.json)
The server reads the scarcity inputs and the model description from these tables, never from files, and predicts
the scores from them on every request.
Independent samples added through the website stay in their own table, `samples`, and are never touched here.
"""
import json
import os

import pandas as pd
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy import String, create_engine, text

TABLES = {
    "official_samples": ("data/samples.csv", ["state", "district", "mandal", "year"]),
    "scarcity_features_district": ("data/scarcity_features_district.csv", ["state", "district"]),
    "scarcity_features_mandal": ("data/scarcity_features_mandal.csv", ["state", "district"]),
}

db = create_engine(os.environ["DATABASE_URL"])

for table, (csv_file, index_columns) in TABLES.items():
    data = pd.read_csv(csv_file, low_memory=False)
    text_columns = data.select_dtypes(include=["object", "string"]).columns
    for col in text_columns:
        data[col] = data[col].str.strip()  # MySQL compares "Puri " and "Puri" as different
    # Text columns become VARCHAR so they can be indexed; numbers stay numbers
    text_types = {col: String(255) for col in text_columns}
    data.to_sql(table, db, if_exists="replace", index=False, dtype=text_types, chunksize=5000, method="multi")
    with db.begin() as con:
        con.execute(text(f"CREATE INDEX ix_{table}_place ON {table} ({', '.join(index_columns)})"))
    print(f"{table}: {len(data)} rows loaded from {csv_file}")

# The scarcity model description, kept as one JSON text
info = json.dumps(json.load(open("models/scarcity_info.json", encoding="utf-8")), ensure_ascii=False)
pd.DataFrame({"info": [info]}).to_sql("scarcity_info", db, if_exists="replace", index=False,
                                      dtype={"info": LONGTEXT}, method="multi")
print("scarcity_info: model description loaded from models/scarcity_info.json")
