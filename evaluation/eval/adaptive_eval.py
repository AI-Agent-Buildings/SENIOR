"""Adaptive anchor: at each origin t, back-test every candidate forecaster over the last W origins whose
targets are already observed (target <= t), using only data available at those origins, and use the
candidate with the lowest recent MAE. W is selected on the validation period."""
import numpy as np, pandas as pd
from common import climate, calendar_flags, add_calendar, metrics, SPLIT, OUT, save_json
import forecast_eval as fe

CANDS = {"Persistence": {}, "Seasonal naive": {"lag": 2}, "Monthly climatology (rule)": {},
         "Ridge (Fourier)": {"alpha": 1.0}, "Proposed statistical core": {}}
WS = [10, 20, 40]

def all_preds(d, var, h):
    """P[model][i] = forecast for target i+h made at origin i (data <= i)."""
    P = {m: np.full(len(d), np.nan) for m in CANDS}
    for i in range(len(d) - h):
        hist = d.iloc[: i + 1]
        if hist[var].notna().sum() < 20: continue
        for m, kw in CANDS.items():
            kw = dict(kw)
            if m == "Proposed statistical core": kw["tau"] = 48.0 if var == "temp" else 36.0
            P[m][i] = fe.MODELS[m](hist, d.index[i + h], h, var, target_row=d.iloc[i + h], **kw)
    return P

def adaptive(d, var, h, P, W, period):
    y = d[var].values; split = d["split"].values
    ys, ps, picks = [], [], []
    for i in range(len(d) - h):
        j = i + h
        if split[i] != period or split[j] != period or not np.isfinite(y[j]): continue
        past = [k for k in range(max(0, i - h - W + 1), i - h + 1) if np.isfinite(y[k + h])]
        best, bm = np.inf, "Persistence"
        if len(past) >= 5:
            for m in CANDS:
                e = np.nanmean(np.abs(P[m][past] - y[np.array(past) + h]))
                if e < best: best, bm = e, m
        ys.append(y[j]); ps.append(P[bm][i]); picks.append(bm)
    return np.array(ys), np.array(ps), picks

def main():
    flags = calendar_flags(); data = {}
    for room, df in climate().items():
        d = add_calendar(df, flags)
        d["split"] = ["train" if t <= pd.Timestamp(SPLIT["train_end"]) else "val" if t <= pd.Timestamp(SPLIT["val_end"]) else "test" for t in d.index]
        data[room] = d
    P = {(room, var, h): all_preds(d, var, h) for room, d in data.items() for var in fe.VARS for h in fe.HORIZONS}
    print("precomputed", flush=True)
    val = {W: np.mean([np.mean(np.abs(np.subtract(*adaptive(data[r], v, h, P[(r, v, h)], W, "val")[:2][::-1]))) for r in data for v in fe.VARS for h in fe.HORIZONS]) for W in WS}
    # (selection pooled over rooms/vars/horizons, mean MAE in each unit is fine because both vars are compared per W)
    valT = {W: np.mean([np.mean(np.abs(np.subtract(*adaptive(data[r], "temp", h, P[(r, "temp", h)], W, "val")[:2][::-1]))) for r in data for h in fe.HORIZONS]) for W in WS}
    valH = {W: np.mean([np.mean(np.abs(np.subtract(*adaptive(data[r], "hum", h, P[(r, "hum", h)], W, "val")[:2][::-1]))) for r in data for h in fe.HORIZONS]) for W in WS}
    Wt = min(valT, key=valT.get); Wh = min(valH, key=valH.get)
    print("val MAE by W  temp:", {k: round(v, 3) for k, v in valT.items()}, "-> W =", Wt, "| hum:", {k: round(v, 3) for k, v in valH.items()}, "-> W =", Wh)
    rows = []; picks_all = {}
    for (room, var, h), Pm in P.items():
        W = Wt if var == "temp" else Wh
        y, p, picks = adaptive(data[room], var, h, Pm, W, "test")
        m = metrics(y, p); m.update(room=room, var=var, h=h, model="Adaptive anchor (online back-test)", settings={"W": W})
        rows.append(m); picks_all[f"{room}|{var}|{h}"] = pd.Series(picks).value_counts().to_dict()
    pd.DataFrame(rows).to_csv(f"{OUT}/adaptive_test_metrics.csv", index=False)
    save_json("adaptive_info.json", {"W_temp": Wt, "W_hum": Wh, "val_temp": valT, "val_hum": valH, "picks": picks_all})
    print(pd.DataFrame(rows)[["room", "var", "h", "n", "MAE", "RMSE", "MAPE", "R2"]].round(3).to_string(index=False))
    for k, v in picks_all.items(): print(k, v)

if __name__ == "__main__":
    main()
