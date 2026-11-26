"""Hourly validation on real Home Assistant data (long-term statistics = hourly means of the live sensors).

Kitchen: LUMI sensor in the Kitchen area, 13 May 2025 - 4 Nov 2026.  Lab: View Plus sensor, 13 May - 31 Jul 2025.
Exported read-only from the building's Home Assistant (recorder/statistics_during_period, period = hour).

Protocol: no retuning - every forecaster runs with the settings deployed in the workflow. The adaptive anchor and the
five candidates are computed by the workflow's own JavaScript (wf_v31/anchor.js via hourly_anchor.js), so the numbers
describe the deployed node. The LSTM keeps the deployed architecture, trained only on data before the test period.
Rolling origin, expanding window: every forecast uses only readings at or before its origin.
Stuck-sensor runs (>= 12 identical hourly means) are removed before evaluation.

    python3 hourly_eval.py prepare   -> out/hourly_items_<room>.json, out/hourly_tasks_<room>.json
    (node ../wf_v31/hourly_anchor.js out/hourly_items_<room>.json out/hourly_tasks_<room>.json out/hourly_anchor_<room>.json)
    python3 hourly_eval.py lstm      -> out/hourly_lstm.json
    python3 hourly_eval.py report    -> out/hourly_metrics.csv, ../paper/tables/hourly.tex, macros in hourly_macros.json
"""
import json, os, sys, subprocess
import numpy as np, pandas as pd
from common import OUT, SENSOR_CSV, ATT, metrics

CSV = os.environ.get("AERIS_HA_HOURLY", os.path.join(ATT, "ha_hourly_climate.csv"))
ROOMS = {"kitchen": {"room_id": 1, "test": ("2026-01-01", "2026-11-05"), "train_end": "2025-10-31 23:00", "val_end": "2025-12-31 23:00"},
         "lab": {"room_id": 2, "test": ("2025-07-01", "2025-08-01"), "train_end": "2025-06-20 23:00", "val_end": "2025-06-30 23:00"}}
HORIZONS = [1, 6, 24]
STRIDE = 7          # every 7th hour as origin: cycles through all hours of the day
STUCK = 12
NAMES = {"persistence": "Persistence", "seasonal_naive": "Seasonal na\\\"ive (24 h)", "monthly_climatology": "Monthly climatology (rule)",
         "ridge_fourier": "Ridge, Fourier features", "climatology_core": "Climatology core (v3)", "lstm": "LSTM (5 seeds)", "anchor": "Adaptive anchor (v3.1)"}

def load():
    d = pd.read_csv(CSV, index_col=0, parse_dates=True)
    d.index = d.index.tz_convert("Asia/Dubai").tz_localize(None)
    d = d.reindex(pd.date_range(d.index.min(), d.index.max(), freq="h"))
    removed = {}
    for c in d.columns:
        s = d[c]; run = (s != s.shift()).cumsum(); L = s.groupby(run).transform("size")
        stuck = (L >= STUCK) & s.notna(); removed[c] = int(stuck.sum()); d.loc[stuck, c] = np.nan
    flags = pd.read_csv(SENSOR_CSV, usecols=["timestamp", "is_holiday", "is_ramadan"])
    flags["date"] = pd.to_datetime(flags.timestamp.str[:10]); flags = flags.groupby("date")[["is_holiday", "is_ramadan"]].max()
    f = flags.reindex(d.index.normalize()).fillna(0)
    d["is_holiday"] = f["is_holiday"].values.astype(int); d["is_ramadan"] = f["is_ramadan"].values.astype(int)
    out = {}
    for room in ROOMS:
        r = d[[f"{room}_temperature", f"{room}_humidity", "is_holiday", "is_ramadan"]].copy()
        r.columns = ["temp", "hum", "is_holiday", "is_ramadan"]
        out[room] = r[r[["temp", "hum"]].notna().all(axis=1)]
    return out, removed

iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:00+04:00")

def prepare():
    data, removed = load()
    info = {"stuck_hours_removed": removed}
    for room, r in data.items():
        cfg = ROOMS[room]
        items = [{"timestamp": iso(t), "room_id": cfg["room_id"], "temperature": float(v.temp), "humidity": float(v.hum),
                  "is_holiday": int(v.is_holiday), "is_ramadan": int(v.is_ramadan)} for t, v in r.iterrows()]
        have = set(r.index)
        t0, t1 = pd.Timestamp(cfg["test"][0]), pd.Timestamp(cfg["test"][1])
        tasks = []
        for o in pd.date_range(t0, t1, freq=f"{STRIDE}h"):
            for h in HORIZONS:
                tg = o + pd.Timedelta(hours=h)
                if tg < t1 and tg in have and r.index[r.index <= o].size: tasks.append({"origin": iso(o), "target": iso(tg), "h": h})
        json.dump(items, open(f"{OUT}/hourly_items_{room}.json", "w")); json.dump(tasks, open(f"{OUT}/hourly_tasks_{room}.json", "w"))
        info[room] = {"hours": len(r), "first": str(r.index.min()), "last": str(r.index.max()), "tasks": len(tasks),
                      "test_hours": int(((r.index >= t0) & (r.index < t1)).sum())}
    json.dump(info, open(f"{OUT}/hourly_info.json", "w"), indent=1); print(json.dumps(info, indent=1))

def lstm():
    from lstm_np import LSTM
    from lstm_eval import SEQ, UNITS, MAX_EPOCHS, PATIENCE, BATCH, LR, SEEDS, windows
    data, _ = load(); res = {}
    for room, r in data.items():
        cfg = ROOMS[room]
        g = r[["temp", "hum"]].reindex(pd.date_range(r.index.min(), r.index.max(), freq="h"))
        tr_end, va_end = pd.Timestamp(cfg["train_end"]), pd.Timestamp(cfg["val_end"])
        split = np.where(g.index <= tr_end, "train", np.where(g.index <= va_end, "val", "test"))
        lo = g[split == "train"].min().values; hi = g[split == "train"].max().values
        sc = (g.values - lo) / (hi - lo)
        Xtr, Ytr = windows(sc, np.where(split == "train")[0]); Xva, Yva = windows(sc, np.where(split == "val")[0])
        filled = pd.DataFrame(sc).ffill().values
        tasks = json.load(open(f"{OUT}/hourly_tasks_{room}.json")); pos = {t: i for i, t in enumerate(g.index)}
        preds = {}
        for seed in SEEDS:
            net = LSTM(2, UNITS, 2, seed=seed); rng = np.random.default_rng(seed); best = (np.inf, None, 0); bad = 0
            for ep in range(1, MAX_EPOCHS + 1):
                order = rng.permutation(len(Xtr))
                for k in range(0, len(order), BATCH):
                    b = order[k:k + BATCH]; _, gr = net.loss_grad(Xtr[b], Ytr[b]); net.step(gr, LR)
                vl = np.mean((net.predict(Xva) - Yva) ** 2)
                if vl < best[0] - 1e-6: best = (vl, net.get(), ep); bad = 0
                else:
                    bad += 1
                    if bad >= PATIENCE: break
            net.set(best[1])
            # batch the recursive forecasts over all origins
            origins = sorted({t["origin"] for t in tasks})
            oi = np.array([pos[pd.Timestamp(o[:16])] for o in origins])
            seq = np.stack([filled[i - SEQ + 1:i + 1] for i in oi])
            steps = {}
            for s in range(1, max(HORIZONS) + 1):
                nxt = net.predict(seq); seq = np.concatenate([seq[:, 1:], nxt[:, None]], axis=1)
                if s in HORIZONS: steps[s] = np.clip(nxt, 0, 1) * (hi - lo) + lo
            om = {o: k for k, o in enumerate(origins)}
            preds[seed] = {f"{t['origin']}|{t['h']}": steps[t["h"]][om[t["origin"]]].tolist() for t in tasks}
            print(room, "seed", seed, "best epoch", best[2], flush=True)
        res[room] = preds
    json.dump(res, open(f"{OUT}/hourly_lstm.json", "w"))

def report():
    data, _ = load(); L = json.load(open(f"{OUT}/hourly_lstm.json")); rows = []; picks = {}
    for room in ROOMS:
        A = json.load(open(f"{OUT}/hourly_anchor_{room}.json")); r = data[room]
        for var, key, ak in (("temp", "t", "t"), ("hum", "h", "hh")):
            for h in HORIZONS:
                sel = [a for a in A if a["h"] == h]
                y = np.array([r.loc[pd.Timestamp(a["target"][:16]), var] for a in sel])
                cols = {c: np.array([a[ak]["cands"][c] for a in sel]) for c in ["persistence", "seasonal_naive", "monthly_climatology", "ridge_fourier", "climatology_core"]}
                cols["anchor"] = np.array([a[ak]["value"] for a in sel])
                vi = 0 if var == "temp" else 1
                lst = [np.array([L[room][s][f"{a['origin']}|{h}"][vi] for a in sel]) for s in L[room]]
                for m, p in cols.items(): rows.append({"room": room, "var": var, "h": h, "model": m, **metrics(y, p)})
                ms = [metrics(y, p) for p in lst]
                rows.append({"room": room, "var": var, "h": h, "model": "lstm", **{k: float(np.mean([q[k] for q in ms])) for k in ("n", "MAE", "RMSE", "MAPE", "R2")},
                             "MAE_sd": float(np.std([q["MAE"] for q in ms]))})
                picks[f"{room}|{var}|{h}"] = pd.Series([a[ak]["model"] for a in sel]).value_counts().to_dict()
    res = pd.DataFrame(rows); res.to_csv(f"{OUT}/hourly_metrics.csv", index=False)
    # regret over the 12 cells
    reg = []
    for (room, var, h), g in res.groupby(["room", "var", "h"]):
        best = g.MAE.min()
        for _, x in g.iterrows(): reg.append({"model": x.model, "excess": 100 * (x.MAE / best - 1), "rank": int((g.MAE < x.MAE - 1e-12).sum()) + 1})
    reg = pd.DataFrame(reg).groupby("model").agg(mean_rank=("rank", "mean"), mean_excess=("excess", "mean"), max_excess=("excess", "max"))
    json.dump({"picks": picks, "regret": reg.round(2).to_dict()}, open(f"{OUT}/hourly_summary.json", "w"), indent=1)
    with pd.option_context("display.width", 220, "display.max_rows", 300):
        print(res.pivot_table(index="model", columns=["room", "var", "h"], values="MAE").round(3).to_string()); print(reg.round(1))
    return res, reg

if __name__ == "__main__":
    {"prepare": prepare, "lstm": lstm, "report": report}[sys.argv[1]]()
