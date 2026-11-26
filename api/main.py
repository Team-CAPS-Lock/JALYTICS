
from fastapi import FastAPI, Request, HTTPException
from pathlib import Path
import pickle
import math
import joblib

app = FastAPI()

# Load the trained model
MODEL_PATH = Path(__file__).with_name("model.pkl")

with open(MODEL_PATH, "rb") as file:
    model = joblib.load(file)


# Features in the exact order expected by the model
FEATURES = [
    "pH",
    "EC",
    "Estimated Hardness",
    "Calcium",
    "Magnesium",
    "Sodium",
    "Sulphate",
    "Total Alkalinity",
    "Bicarbonate"
]


@app.get("/")
def home():
    return {
        "message": "Water Quality Prediction API is running"
    }


@app.post("/predict")
async def predict(request: Request):

    # Read incoming JSON
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(
            status_code=400,
            detail="Invalid JSON request"
        )

    # Check that the request is a JSON object
    if not isinstance(data, dict):
        raise HTTPException(
            status_code=400,
            detail="Request body must be a JSON object"
        )

    # Check for missing features
    missing = [feature for feature in FEATURES if feature not in data]

    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing features: {missing}"
        )

    # Convert inputs to numbers and validate them
    values = []

    for feature in FEATURES:
        try:
            value = float(data[feature])
        except (ValueError, TypeError):
            raise HTTPException(
                status_code=400,
                detail=f"{feature} must be a number"
            )

        if not math.isfinite(value):
            raise HTTPException(
                status_code=400,
                detail=f"{feature} must be a finite number"
            )

        values.append(value)

    # Make prediction
    try:
        prediction = model.predict([values])[0]

        # Convert NumPy values into regular Python values
        if hasattr(prediction, "item"):
            prediction = prediction.item()

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Prediction failed: {str(e)}"
        )

    return {
        "prediction": prediction
    }
