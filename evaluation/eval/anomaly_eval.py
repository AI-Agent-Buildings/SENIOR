"""Labelled anomaly-detection benchmark.
Faults of five documented types are injected (seeded, R replicates) into the MEASURED test period
(1 May - 20 Jun 2024) of each room's temperature and humidity series. Detectors run online: the decision
for window t uses only readings <= t (including earlier injected faults, i.e. realistic contamination)."""
import numpy as np, pandas as pd
from common import climate, metrics, SPLIT, OUT, save_json

R = 30                  # Monte-Carlo replicates
EVENTS_PER_SERIES = 5   # one event of each type per replicate and series
SAFETY = {  # absolute limits used by the deployed Ridge/LSTM anomaly node (room-specific)
    "kitchen":  {"temp": (15, 32), "hum": (30, 75)},
    "lab":      {"temp": (18, 27), "hum": (40, 60)},
    "mailroom": {"temp": (15, 30), "hum": (25, 65)},
}
COMFORT = {  # monthly comfort band of the agentic anomaly node (before the +-0.5 C / +-3 % data adjustment)
    1: (21, 24, 40, 65), 2: (21, 24, 40, 65), 3: (22, 24, 40, 65), 4: (22, 25, 40, 68), 5: (20, 23, 45, 70), 6: (19, 22, 45, 72),
    7: (19, 22, 45, 75), 8: (19, 22, 45, 75), 9: (20, 23, 45, 72), 10: (21, 24, 40, 68), 11: (21, 24, 40, 65), 12: (21, 24, 40, 65)}
TYPES = ["spike", "hvac_failure", "drift", "stuck", "out_of_range"]

def inject(y, test_idx, sigma, var, rng):
    y = y.copy(); lab = np.zeros(len(y), int); ev = []
    free = np.ones(len(y), bool); free[: test_idx[0] + 8] = False   # keep the first test windows clean (history)
    for typ in TYPES:
        L = {"spike": 1, "hvac_failure": rng.integers(2, 5), "drift": 6, "stuck": rng.integers(6, 11), "out_of_range": 1}[typ]
        for _ in range(200):
            s = rng.integers(test_idx[0] + 8, test_idx[-1] - L)
            if free[s - 2:s + L + 2].all(): break
        sl = slice(s, s + L); sign = rng.choice([-1, 1])
        if typ == "spike": y[sl] += sign * rng.uniform(4, 6) * sigma
        elif typ == "hvac_failure": y[sl] += (rng.uniform(2, 4) if var == "temp" else rng.uniform(10, 20))   # cooling / dehumidification loss
        elif typ == "drift": y[sl] += sign * np.linspace(1, L, L) / L * (rng.uniform(1.5, 3) if var == "temp" else rng.uniform(8, 15))
        elif typ == "stuck": y[sl] = y[s - 1]
        elif typ == "out_of_range": y[sl] = rng.choice([0.0, -40.0, 85.0]) if var == "temp" else rng.choice([0.0, 100.0])
        lab[sl] = 1; free[s - 2:s + L + 2] = False; ev.append((typ, s, L))
    return y, lab, ev

def detect(y, idx, room, var, test_idx):
    """Return dict detector -> boolean flags for each test window (online)."""
    flags = {k: np.zeros(len(y), bool) for k in ["D1 safety limits", "D2 monthly mean +- 2 SD", "D3 hybrid D1|D2 (original)",
                                                 "D4 seasonal comfort band", "D5 rate of change (p99)", "D6 flatline (stuck sensor)",
                                                 "D7 agentic v3: D4|D5", "D8 proposed: D1|D4|D5|D6"]}
    lo, hi = SAFETY[room][var]
    months = idx.month
    for t in test_idx:
        v = y[t]
        if not np.isfinite(v): continue
        hist = y[:t]; hm = months[:t]
        ok = np.isfinite(hist)
        same = hist[ok & (hm == months[t])]
        base = same if len(same) >= 20 else hist[ok]
        mu, sd = base.mean(), base.std()
        d1 = v < lo or v > hi
        d2 = abs(v - mu) > 2 * sd
        c = COMFORT[months[t]]
        clo, chi = (c[0], c[1]) if var == "temp" else (c[2], c[3])
        adj = np.clip(base.mean() - (clo + chi) / 2, -0.5, 0.5) if var == "temp" else np.clip(base.mean() - (clo + chi) / 2, -3, 3)
        d4 = v < clo + adj or v > chi + adj
        dif = np.abs(np.diff(hist[ok]))
        d5 = (np.isfinite(y[t - 1]) and abs(v - y[t - 1]) > np.quantile(dif, 0.99)) if len(dif) > 30 else False
        flags["D1 safety limits"][t] = d1; flags["D2 monthly mean +- 2 SD"][t] = d2; flags["D3 hybrid D1|D2 (original)"][t] = d1 or d2
        prev = y[t - 3:t + 1]
        d6 = len(prev) == 4 and np.isfinite(prev).all() and np.ptp(prev) < 1e-6      # 4 identical consecutive means
        flags["D4 seasonal comfort band"][t] = d4; flags["D5 rate of change (p99)"][t] = d5; flags["D6 flatline (stuck sensor)"][t] = d6
        flags["D7 agentic v3: D4|D5"][t] = d4 or d5; flags["D8 proposed: D1|D4|D5|D6"][t] = d1 or d4 or d5 or d6
    return flags

def scores(flag, lab, test_idx, events, keep):
    f = flag[test_idx][keep]; l = lab[test_idx].astype(bool)[keep]
    tp = int((f & l).sum()); fp = int((f & ~l).sum()); fn = int((~f & l).sum()); tn = int((~f & ~l).sum())
    prec = tp / (tp + fp) if tp + fp else np.nan; rec = tp / (tp + fn) if tp + fn else np.nan
    f1 = 2 * prec * rec / (prec + rec) if prec and rec and np.isfinite(prec) and np.isfinite(rec) else 0.0
    ev_hit = {typ: bool(flag[s:s + L].any()) for typ, s, L in events}
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": prec, "recall": rec, "f1": f1,
            "far": fp / (fp + tn) if fp + tn else np.nan, "miss_rate": fn / (tp + fn) if tp + fn else np.nan, "events": ev_hit}

def main():
    clim = climate()
    # Two sensor streams: the public release has one climate sensor for the kitchen and mailroom, which is scored
    # once, with the kitchen limits. Limit-violation rates are still reported for all three rooms' limits.
    series = {"kitchen": clim["kitchen_mailroom"], "lab": clim["lab"]}
    rows = []; clean_rows = []; rows_incl = []
    for room in ["mailroom"]:
        df = clim["kitchen_mailroom"]; idx = df.index; test_idx = np.where(idx > pd.Timestamp(SPLIT["val_end"]))[0]
        for var in ["temp", "hum"]:
            y0 = df[var].values.astype(float); lo, hi = SAFETY[room][var]
            viol0 = (y0[test_idx] < lo) | (y0[test_idx] > hi)
            for k, f in detect(y0, idx, room, var, test_idx).items():
                clean_rows.append({"room": room, "var": var, "detector": k, "alarm_rate": float(f[test_idx].mean()),
                                   "alarm_rate_in_limits": float(f[test_idx][~viol0].mean()), "limit_violation_rate": float(viol0.mean())})
    for room, df in series.items():
        idx = df.index
        test_idx = np.where(idx > pd.Timestamp(SPLIT["val_end"]))[0]
        for var in ["temp", "hum"]:
            y0 = df[var].values.astype(float)
            sigma = np.nanstd(y0[idx <= pd.Timestamp(SPLIT["train_end"])])
            # alarm rate on the unmodified measured data
            fl = detect(y0, idx, room, var, test_idx)
            lo, hi = SAFETY[room][var]
            viol0 = (y0[test_idx] < lo) | (y0[test_idx] > hi)
            for k, f in fl.items():
                clean_rows.append({"room": room, "var": var, "detector": k, "alarm_rate": float(f[test_idx].mean()),
                                   "alarm_rate_in_limits": float(f[test_idx][~viol0].mean()), "limit_violation_rate": float(viol0.mean())})
            for rep in range(R):
                rng = np.random.default_rng(1000 * rep + (sum(map(ord, room + var)) % 997))
                y, lab, ev = inject(y0, test_idx, sigma, var, rng)
                lo, hi = SAFETY[room][var]
                viol = (y0[test_idx] < lo) | (y0[test_idx] > hi)          # genuine measured limit violations
                keep = (lab[test_idx] == 1) | ~viol                        # score faults vs. in-limit normal windows
                fl = detect(y, idx, room, var, test_idx)
                for k, f in fl.items():
                    s = scores(f, lab, test_idx, ev, keep)
                    rows.append({"room": room, "var": var, "rep": rep, "detector": k, **{a: b for a, b in s.items() if a != "events"},
                                 **{"ev_" + t: s["events"][t] for t in TYPES}})
                    # sensitivity: genuine limit breaches kept in scoring (counted as alarms on non-injected windows)
                    s2 = scores(f, lab, test_idx, ev, np.ones(len(test_idx), bool))
                    rows_incl.append({"room": room, "var": var, "rep": rep, "detector": k, **{a: b for a, b in s2.items() if a != "events"}})
        print(room, "done", flush=True)
    res = pd.DataFrame(rows); res.to_csv(f"{OUT}/anomaly_runs.csv", index=False)
    clean = pd.DataFrame(clean_rows); clean.to_csv(f"{OUT}/anomaly_clean_alarm_rate.csv", index=False)
    # pooled confusion over all rooms, variables and replicates (micro-average)
    g = res.groupby("detector")[["tp", "fp", "fn", "tn"]].sum()
    g["precision"] = g.tp / (g.tp + g.fp); g["recall"] = g.tp / (g.tp + g.fn)
    g["F1"] = 2 * g.precision * g.recall / (g.precision + g.recall); g["FAR"] = g.fp / (g.fp + g.tn); g["miss_rate"] = 1 - g.recall
    ev = res.groupby("detector")[["ev_" + t for t in TYPES]].mean()
    per_room = res.groupby(["detector", "room"])[["tp", "fp", "fn", "tn"]].sum()
    per_room["F1"] = 2 * per_room.tp / (2 * per_room.tp + per_room.fp + per_room.fn)
    per_room["FAR"] = per_room.fp / (per_room.fp + per_room.tn)
    gi = pd.DataFrame(rows_incl).groupby("detector")[["tp", "fp", "fn", "tn"]].sum()
    gi["precision"] = gi.tp / (gi.tp + gi.fp); gi["recall"] = gi.tp / (gi.tp + gi.fn)
    gi["F1"] = 2 * gi.precision * gi.recall / (gi.precision + gi.recall); gi["FAR"] = gi.fp / (gi.fp + gi.tn)
    out = {"pooled": g.reset_index().to_dict("records"), "pooled_breaches_kept": gi.reset_index().to_dict("records"), "event_recall_by_type": ev.reset_index().to_dict("records"),
           "per_room": per_room.reset_index().to_dict("records"),
           "clean_alarm_rate": clean.groupby("detector").alarm_rate.mean().to_dict(),
           "clean_alarm_rate_by_room_var": clean.to_dict("records"),
           "design": {"replicates": R, "events_per_series": EVENTS_PER_SERIES, "types": TYPES, "streams": list(series)}}
    save_json("anomaly_results.json", out)
    pd.set_option("display.width", 220)
    print(g[["precision", "recall", "F1", "FAR", "miss_rate"]].round(3).to_string())
    print(ev.round(2).to_string())
    print(per_room[["F1", "FAR"]].round(3).unstack().to_string())
    print(clean.pivot_table(index="detector", columns=["room", "var"], values="alarm_rate_in_limits").round(3).to_string())
    print(clean.groupby(["room", "var"]).limit_violation_rate.first().round(3).to_string())

if __name__ == "__main__":
    main()
