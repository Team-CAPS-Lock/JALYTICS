# Standalone prediction API (earlier version)

A teammate's first API. It takes one sample with 9 features (pH, EC, Estimated Hardness, Calcium,
Magnesium, Sodium, Sulphate, Total Alkalinity, Bicarbonate) and returns its predicted class.

```bash
cd api && pip install -r requirements.txt && uvicorn main:app
# POST /predict  {"pH": 7.2, "EC": 900, ...}
```

The dashboard at the repo root doesn't use this. See `../CONTEXT.md`.
