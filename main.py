from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import pandas as pd
import joblib
from datetime import datetime
from pathlib import Path

app = FastAPI(title="IFM - Intelligent Fire Monitor", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

CSV_PATH = Path("data/sensor_data.csv")
MODEL_PATH = Path("model/predictor.pkl")
LABEL_MAP = {0: "SAFE", 1: "WARNING", 2: "DANGER"}

_cache: dict = {"data": None, "mtime": 0.0}


def get_model():
    if MODEL_PATH.exists():
        mtime = MODEL_PATH.stat().st_mtime
        if mtime != _cache["mtime"]:
            _cache["data"] = joblib.load(MODEL_PATH)
            _cache["mtime"] = mtime
        return _cache["data"]
    return None


def rule_predict(temp: float, humidity: float,
                 gas_analog: int, gas_digital: int,
                 flame_analog: int, flame_digital: int) -> int:
    # Digital outputs are the most reliable threshold signals
    if flame_digital == 1 or gas_digital == 1 or gas_analog > 2500 or temp > 40:
        return 2
    # Analog levels for early warning (flame_analog drops when IR increases)
    if gas_analog > 1200 or flame_analog < 1500 or temp > 35:
        return 1
    return 0


class SensorReading(BaseModel):
    temperature: float
    humidity: float
    gas_analog: int     # MQ-2  A0 — 0-4095
    gas_digital: int    # MQ-2  D0 — 1 = gas detected (above potentiometer threshold)
    flame_analog: int   # Flame A0 — 0-4095; lower value = more IR / stronger flame
    flame_digital: int  # Flame D0 — 1 = flame detected


@app.on_event("startup")
async def startup():
    Path("data").mkdir(exist_ok=True)
    Path("model").mkdir(exist_ok=True)


@app.get("/health")
def health():
    record_count = 0
    if CSV_PATH.exists():
        try:
            record_count = len(pd.read_csv(CSV_PATH))
        except Exception:
            pass
    return {
        "status": "ok",
        "model_loaded": MODEL_PATH.exists(),
        "records": record_count,
    }


@app.post("/api/data")
def receive_data(reading: SensorReading):
    model_pkg = get_model()
    if model_pkg:
        features = [[reading.temperature, reading.humidity,
                     reading.gas_analog, reading.gas_digital,
                     reading.flame_analog, reading.flame_digital]]
        prediction = int(model_pkg["model"].predict(features)[0])
        source = "ml_model"
    else:
        prediction = rule_predict(reading.temperature, reading.humidity,
                                  reading.gas_analog, reading.gas_digital,
                                  reading.flame_analog, reading.flame_digital)
        source = "rule_based"

    row = {
        "timestamp": datetime.now().isoformat(),
        "temperature": reading.temperature,
        "humidity": reading.humidity,
        "gas_analog": reading.gas_analog,
        "gas_digital": reading.gas_digital,
        "flame_analog": reading.flame_analog,
        "flame_digital": reading.flame_digital,
        "prediction": prediction,
        "label": LABEL_MAP[prediction],
    }

    df_row = pd.DataFrame([row])
    if not CSV_PATH.exists():
        df_row.to_csv(CSV_PATH, index=False)
    else:
        df_row.to_csv(CSV_PATH, mode="a", header=False, index=False)

    return {
        "status": "ok",
        "prediction": prediction,
        "label": LABEL_MAP[prediction],
        "source": source,
        "timestamp": row["timestamp"],
    }


@app.get("/api/data")
def get_data(limit: int = 100):
    if not CSV_PATH.exists():
        return []
    return pd.read_csv(CSV_PATH).tail(limit).to_dict(orient="records")


@app.get("/api/latest")
def get_latest():
    if not CSV_PATH.exists():
        return {}
    df = pd.read_csv(CSV_PATH)
    return {} if df.empty else df.iloc[-1].to_dict()


@app.get("/api/stats")
def get_stats():
    if not CSV_PATH.exists():
        return {"total_records": 0}
    df = pd.read_csv(CSV_PATH)
    if df.empty:
        return {"total_records": 0}
    return {
        "total_records": len(df),
        "avg_temperature": round(float(df["temperature"].mean()), 2),
        "avg_humidity": round(float(df["humidity"].mean()), 2),
        "avg_gas": round(float(df["gas_value"].mean()), 2),
        "flame_events": int(df["flame_detected"].sum()),
        "danger_count": int((df["prediction"] == 2).sum()),
        "warning_count": int((df["prediction"] == 1).sum()),
        "safe_count": int((df["prediction"] == 0).sum()),
    }


@app.get("/api/predict")
def predict_query(temperature: float, humidity: float,
                  gas_analog: int, gas_digital: int = 0,
                  flame_analog: int = 4095, flame_digital: int = 0):
    model_pkg = get_model()
    if model_pkg:
        features = [[temperature, humidity, gas_analog, gas_digital, flame_analog, flame_digital]]
        pred = int(model_pkg["model"].predict(features)[0])
        proba = model_pkg["model"].predict_proba(features)[0].tolist()
        return {"prediction": pred, "label": LABEL_MAP[pred], "probabilities": proba, "source": "ml_model"}
    pred = rule_predict(temperature, humidity, gas_analog, gas_digital, flame_analog, flame_digital)
    return {"prediction": pred, "label": LABEL_MAP[pred], "source": "rule_based"}


# Frontend static files — must be mounted LAST
app.mount("/", StaticFiles(directory="frontend", html=True), name="frontend")
