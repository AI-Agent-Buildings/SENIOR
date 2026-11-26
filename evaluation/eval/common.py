"""Shared data loading for the AERIS revision experiments.

Measured data: public M5-building dataset (Oulefki et al., Data in Brief 2024,
Zenodo 10.5281/zenodo.12750891, CC BY 4.0), 11 h 24 min mean values, 1 Jan - 20 Jun 2024.
Live data: hourly Home Assistant log (real_* flags = 1 in sensor_data.csv), 2026.
"""
import glob, os, json
import numpy as np, pandas as pd

M5 = os.environ.get("AERIS_M5", "/home/claude/adel8641/m5")  # path to the cloned M5 dataset
ATT = os.environ.get("AERIS_DATA", os.path.join(os.path.dirname(__file__), "..", "data"))
SENSOR_CSV = os.environ.get("AERIS_SHEET", f"{ATT}/sensor_data.csv")  # project sheet (calendar flags + live HA log)
OUT = os.path.join(os.path.dirname(__file__), "out")
os.makedirs(OUT, exist_ok=True)

WINDOW_H = 11.4  # Chronograf aggregation window (11 h 24 min)
SPLIT = {"train_end": "2024-03-31 23:59", "val_end": "2024-04-30 23:59"}  # test = 1 May - 20 Jun 2024
WORK_START, WORK_END = 8, 18


def _load(path):
    d = pd.read_csv(path)
    d.columns = ["time", "v"]
    d["time"] = pd.to_datetime(d["time"].str[:19])  # local Dubai time (UTC+4) as given
    return d.set_index("time")["v"].astype(float)


def climate():
    """Native-resolution measured climate. Kitchen and mailroom are the same sensor stream in the
    public dataset, so they are kept as one series ('kitchen_mailroom')."""
    t = {"lab": _load(glob.glob(f"{M5}/Temperature/*Lab.csv")[0]),
         "kitchen_mailroom": _load(glob.glob(f"{M5}/Temperature/*Kitchen.csv")[0])}
    h = {"lab": _load(glob.glob(f"{M5}/Humidity/*Lab.csv")[0]),
         "kitchen_mailroom": _load(glob.glob(f"{M5}/Humidity/*Kitchen.csv")[0])}
    km = _load(glob.glob(f"{M5}/Temperature/*Mailroom.csv")[0])
    both = pd.concat([t["kitchen_mailroom"], km], axis=1).dropna()
    assert (both.iloc[:, 0] - both.iloc[:, 1]).abs().max() < 1e-9, "kitchen != mailroom"
    out = {}
    for room in t:
        df = pd.DataFrame({"temp": t[room], "hum": h[room]})
        df = df.sort_index()
        out[room] = df
    return out


def calendar_flags():
    """Daily holiday / Ramadan flags from the project sheet (UAE public holidays, 2024)."""
    s = pd.read_csv(SENSOR_CSV, usecols=["timestamp", "is_holiday", "is_ramadan"])
    s["date"] = pd.to_datetime(s.timestamp.str[:10])
    return s.groupby("date")[["is_holiday", "is_ramadan"]].max()


def add_calendar(df, flags):
    out = df.copy()
    idx = out.index
    out["hour"] = idx.hour
    out["month"] = idx.month
    out["dow"] = idx.dayofweek  # Mon=0
    f = flags.reindex(idx.normalize()).fillna(0).values
    out["holiday"] = f[:, 0].astype(int)
    out["ramadan"] = f[:, 1].astype(int)
    out["weekend"] = out["dow"].isin([5, 6]).astype(int)  # UAE weekend Sat-Sun (since 2022)
    out["daytype"] = np.where(out.holiday == 1, "holiday", np.where(out.weekend == 1, "weekend", "workday"))
    return out


def split_of(ts):
    if ts <= pd.Timestamp(SPLIT["train_end"]):
        return "train"
    if ts <= pd.Timestamp(SPLIT["val_end"]):
        return "val"
    return "test"


def metrics(y, p):
    y, p = np.asarray(y, float), np.asarray(p, float)
    m = np.isfinite(y) & np.isfinite(p)
    y, p = y[m], p[m]
    e = p - y
    mae = np.mean(np.abs(e))
    rmse = np.sqrt(np.mean(e ** 2))
    mape = np.mean(np.abs(e) / np.abs(y)) * 100
    ss_res = np.sum(e ** 2); ss_tot = np.sum((y - y.mean()) ** 2)
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else np.nan
    return {"n": int(m.sum()), "MAE": mae, "RMSE": rmse, "MAPE": mape, "R2": r2}


def save_json(name, obj):
    with open(os.path.join(OUT, name), "w") as f:
        json.dump(obj, f, indent=1, default=float)
