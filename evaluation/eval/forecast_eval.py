"""Rolling-origin forecasting evaluation on the measured M5 climate data (native 11.4 h resolution).

For every origin t in a period, each model sees ONLY readings with timestamp <= t (expanding window),
and forecasts the reading at t+h. Settings are selected on the validation period (April 2024);
the test period (1 May - 20 Jun 2024) is used once, with the selected settings.
"""
import sys, time, itertools
import numpy as np, pandas as pd
from common import climate, calendar_flags, add_calendar, metrics, save_json, WINDOW_H, SPLIT, OUT

HORIZONS = [1, 2, 6]          # windows ahead: 11.4 h, 22.8 h, 68.4 h
VARS = ["temp", "hum"]

# ---------------------------------------------------------------- models
def persistence(hist, tgt_ts, h, var, **kw):
    s = hist[var].dropna()
    return s.iloc[-1]

def seasonal_naive(hist, tgt_ts, h, var, lag=15, **kw):
    # value 'lag' windows before the target (lag 2 = ~same time previous day, 15 = ~one week earlier)
    s = hist[var]
    pos = len(hist) - 1 + h - lag      # index of target - lag in the full grid
    if pos < 0 or pos > len(hist) - 1:
        return persistence(hist, tgt_ts, h, var)
    v = s.iloc[pos]
    if not np.isfinite(v):
        return persistence(hist, tgt_ts, h, var)
    return v

def monthly_climatology(hist, tgt_ts, h, var, **kw):
    s = hist[var].dropna()
    same = s[s.index.month == tgt_ts.month]
    return same.mean() if len(same) >= 5 else s.mean()

def fourier_features(ts_utc):
    # identical to the n8n Ridge node: hour (k=1..3), day-of-year (k=1..3), day-of-week (k=1..2), UTC
    hour = ts_utc.hour + ts_utc.minute / 60
    doy = np.asarray(ts_utc.dayofyear) + hour / 24          # JS: (t - Date.UTC(y,0,0)) / 1 day
    dow = np.asarray(ts_utc.dayofweek) + hour / 24          # JS: ((getUTCDay()+6)%7) -> Monday = 0
    f = []
    for k in (1, 2, 3):
        f += [np.sin(2 * np.pi * k * hour / 24), np.cos(2 * np.pi * k * hour / 24)]
    for k in (1, 2, 3):
        f += [np.sin(2 * np.pi * k * doy / 365.25), np.cos(2 * np.pi * k * doy / 365.25)]
    for k in (1, 2):
        f += [np.sin(2 * np.pi * k * dow / 7), np.cos(2 * np.pi * k * dow / 7)]
    return np.column_stack(f)

def ridge(hist, tgt_ts, h, var, alpha=1.0, **kw):
    s = hist[var].dropna()
    idx = s.index - pd.Timedelta(hours=4)          # local -> UTC, as the JS node uses getUTC*
    X = fourier_features(idx); y = s.values
    Xa = np.column_stack([np.ones(len(X)), X])
    R = alpha * np.eye(Xa.shape[1]); R[0, 0] = 0      # intercept not regularised
    beta = np.linalg.solve(Xa.T @ Xa + R, Xa.T @ y)
    xt = fourier_features(pd.DatetimeIndex([tgt_ts - pd.Timedelta(hours=4)]))
    return float(np.r_[1, xt[0]] @ beta)

def stat_baseline(hist, tgt_ts, h, var, tau=None, **kw):
    """Port of the n8n 'Generate Prediction Prompt' baseline:
    climatology(month, hour) + day-type offset + last anomaly * exp(-lead/tau)."""
    tau = tau if tau is not None else (48.0 if var == "temp" else 36.0)
    s = hist.dropna(subset=[var])
    mh = s.groupby(["month", "hour"])[var].mean()
    mo = s.groupby("month")[var].mean()
    overall = s[var].mean()
    def clim(m, hr):
        if (m, hr) in mh.index: return mh.loc[(m, hr)]
        if m in mo.index: return mo.loc[m]
        return overall
    c = np.array([clim(m, hr) for m, hr in zip(s.month, s.hour)])
    resid = s[var].values - c
    off = {}
    for dt in ("workday", "weekend", "holiday"):
        sel = (s.daytype.values == dt)
        off[dt] = resid[sel].mean() if sel.sum() >= 24 else 0.0
    ram = resid[s.ramadan.values == 1].mean() if (s.ramadan.values == 1).sum() >= 24 else 0.0
    def offset(daytype, ramadan): return off.get(daytype, 0.0) + (ram if ramadan else 0.0)
    last = s.iloc[-1]
    lead = (tgt_ts - s.index[-1]).total_seconds() / 3600
    a_last = last[var] - (clim(last.month, last.hour) + offset(last.daytype, last.ramadan))
    trow = kw["target_row"]
    base = clim(tgt_ts.month, tgt_ts.hour) + offset(trow.daytype, trow.ramadan)
    return base + a_last * np.exp(-lead / tau)

MODELS = {
    "Persistence": persistence,
    "Seasonal naive": seasonal_naive,
    "Monthly climatology (rule)": monthly_climatology,
    "Ridge (Fourier)": ridge,
    "Proposed statistical core": stat_baseline,
}

# ---------------------------------------------------------------- evaluation loop
def run(df, period, model, h, var, **kw):
    ys, ps, ts = [], [], []
    per = df["split"].values
    for i in range(len(df) - h):
        if per[i] != period and not (period == "test" and per[i] == "val" and False):
            continue
        j = i + h
        if df["split"].iloc[j] != period: continue
        y = df[var].iloc[j]
        if not np.isfinite(y): continue
        hist = df.iloc[: i + 1]
        if hist[var].notna().sum() < 20: continue
        p = MODELS[model](hist, df.index[j], h, var, target_row=df.iloc[j], **kw)
        ys.append(y); ps.append(p); ts.append(df.index[j])
    return np.array(ys), np.array(ps), ts

def main():
    clim_ = climate(); flags = calendar_flags()
    data = {}
    for room, df in clim_.items():
        d = add_calendar(df, flags)
        d["split"] = [("train" if t <= pd.Timestamp(SPLIT["train_end"]) else "val" if t <= pd.Timestamp(SPLIT["val_end"]) else "test") for t in d.index]
        data[room] = d
    # ---- 1. selection on validation (April) ----
    grids = {"Ridge (Fourier)": {"alpha": [0.01, 0.1, 1.0, 10.0, 100.0]},
             "Seasonal naive": {"lag": [2, 15]},
             "Proposed statistical core": {"tau": [6, 12, 24, 36, 48, 72, 96, 168]}}
    chosen = {}
    for model, grid in grids.items():
        (pname, values), = grid.items()
        for var in VARS:
            scores = {}
            for v in values:
                maes = []
                for room, d in data.items():
                    for h in HORIZONS:
                        y, p, _ = run(d, "val", model, h, var, **{pname: v})
                        maes.append(np.mean(np.abs(p - y)))
                scores[v] = float(np.mean(maes))
            best = min(scores, key=scores.get)
            chosen[(model, var)] = (pname, best, scores)
            print(f"[val] {model:28s} {var}: {pname} scores {({k: round(s, 3) for k, s in scores.items()})} -> {best}", flush=True)
    # ---- 2. test, selected settings (plus deployed settings for reference) ----
    rows = []; preds = {}
    for room, d in data.items():
        for var in VARS:
            for h in HORIZONS:
                for model in MODELS:
                    kw = {}
                    if (model, var) in chosen:
                        pname, best, _ = chosen[(model, var)]; kw = {pname: best}
                    t0 = time.perf_counter()
                    y, p, ts = run(d, "test", model, h, var, **kw)
                    dt = (time.perf_counter() - t0) / max(1, len(y))
                    m = metrics(y, p); m.update(room=room, var=var, h=h, model=model, settings=kw, sec_per_forecast=dt)
                    rows.append(m); preds[f"{room}|{var}|{h}|{model}"] = {"t": [str(x) for x in ts], "y": y.tolist(), "p": p.tolist()}
                # deployed settings of the proposed core and Ridge
                for model, kw in (("Proposed statistical core", {"tau": 48.0 if var == "temp" else 36.0}), ("Ridge (Fourier)", {"alpha": 1.0})):
                    y, p, ts = run(d, "test", model, h, var, **kw)
                    m = metrics(y, p); m.update(room=room, var=var, h=h, model=model + " [deployed settings]", settings=kw)
                    rows.append(m)
                print(f"[test] {room} {var} h={h} done", flush=True)
    res = pd.DataFrame(rows)
    res.to_csv(f"{OUT}/forecast_test_metrics.csv", index=False)
    save_json("forecast_test_preds.json", preds)
    save_json("forecast_selection.json", {f"{k[0]}|{k[1]}": {"param": v[0], "chosen": v[1], "val_mae": v[2]} for k, v in chosen.items()})
    n = {room: {s: int((d.split == s).sum()) for s in ("train", "val", "test")} for room, d in data.items()}
    save_json("split_sizes.json", n)
    with pd.option_context("display.width", 200, "display.max_rows", 500):
        print(res[["room", "var", "h", "model", "n", "MAE", "RMSE", "MAPE", "R2"]].round(3).to_string(index=False))

if __name__ == "__main__":
    main()
