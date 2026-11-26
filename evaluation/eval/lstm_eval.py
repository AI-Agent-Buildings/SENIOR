"""LSTM baseline with the deployed architecture (20 units, 7-step window, joint [T, H] output, min-max scaling,
<=30 epochs), trained ONLY on the training split, epochs chosen by early stopping on validation, frozen on test.
Rolling-origin recursive forecasts; 5 random seeds."""
import json
import numpy as np, pandas as pd
from common import climate, metrics, SPLIT, OUT
from lstm_np import LSTM

SEQ, UNITS, MAX_EPOCHS, PATIENCE, BATCH, LR = 7, 20, 30, 5, 16, 1e-3
SEEDS = [0, 1, 2, 3, 4]
HORIZONS = [1, 2, 6]

def windows(arr, idx_ok):
    X, Y = [], []
    for j in idx_ok:
        if j - SEQ < 0: continue
        x = arr[j - SEQ:j]
        if np.isnan(x).any() or np.isnan(arr[j]).any(): continue
        X.append(x); Y.append(arr[j])
    return np.array(X), np.array(Y)

def main():
    rows = []; info = {}
    for room, df in climate().items():
        split = np.array(["train" if t <= pd.Timestamp(SPLIT["train_end"]) else "val" if t <= pd.Timestamp(SPLIT["val_end"]) else "test" for t in df.index])
        tr = df[split == "train"]
        lo = tr.min().values; hi = tr.max().values
        sc = (df.values - lo) / (hi - lo)
        Xtr, Ytr = windows(sc, np.where(split == "train")[0])
        Xva, Yva = windows(sc, np.where(split == "val")[0])
        per_seed = {}
        for seed in SEEDS:
            net = LSTM(2, UNITS, 2, seed=seed); r = np.random.default_rng(seed)
            best = (np.inf, None, 0); bad = 0
            for ep in range(1, MAX_EPOCHS + 1):
                order = r.permutation(len(Xtr))
                for k in range(0, len(order), BATCH):
                    b = order[k:k + BATCH]; _, g = net.loss_grad(Xtr[b], Ytr[b]); net.step(g, LR)
                vl = np.mean((net.predict(Xva) - Yva) ** 2)
                if vl < best[0] - 1e-6: best = (vl, net.get(), ep); bad = 0
                else:
                    bad += 1
                    if bad >= PATIENCE: break
            net.set(best[1])
            # rolling-origin recursive forecasts on test, inputs = data <= origin (gaps forward-filled causally)
            filled = pd.DataFrame(sc).ffill().values
            preds = {h: [] for h in HORIZONS}
            for i in range(len(df)):
                for h in HORIZONS:
                    j = i + h
                    if j >= len(df) or split[j] != "test" or split[i] != "test": continue
                    seq = filled[i - SEQ + 1:i + 1].copy()
                    if len(seq) < SEQ: continue
                    for _ in range(h):
                        nxt = net.predict(seq[None])[0]
                        seq = np.vstack([seq[1:], nxt])
                    p = np.clip(nxt, 0, 1) * (hi - lo) + lo          # same inverse scaling + clamp as the JS node
                    preds[h].append((j, p))
            per_seed[seed] = {"best_epoch": best[2], "val_mse": float(best[0]), "preds": preds}
        info[room] = {s: {"best_epoch": v["best_epoch"], "val_mse": v["val_mse"]} for s, v in per_seed.items()}
        for vi, var in enumerate(["temp", "hum"]):
            for h in HORIZONS:
                ms = []
                for seed in SEEDS:
                    pr = per_seed[seed]["preds"][h]
                    y = np.array([df[var].iloc[j] for j, _ in pr]); p = np.array([pp[vi] for _, pp in pr])
                    ms.append(metrics(y, p))
                agg = {k: float(np.mean([m[k] for m in ms])) for k in ("MAE", "RMSE", "MAPE", "R2")}
                sd = {k + "_sd": float(np.std([m[k] for m in ms])) for k in ("MAE", "RMSE", "MAPE", "R2")}
                rows.append({"room": room, "var": var, "h": h, "model": "LSTM (20 units, 5 seeds)", "n": ms[0]["n"], **agg, **sd})
        print(room, info[room], flush=True)
    res = pd.DataFrame(rows)
    res.to_csv(f"{OUT}/lstm_test_metrics.csv", index=False)
    json.dump({"hyper": {"seq_len": SEQ, "units": UNITS, "max_epochs": MAX_EPOCHS, "patience": PATIENCE, "batch": BATCH, "lr": LR,
                         "optimizer": "Adam(b1=0.9,b2=0.999,eps=1e-7)", "loss": "MSE", "init": "Glorot-uniform W, orthogonal U, forget bias 1", "seeds": SEEDS},
               "train_info": info}, open(f"{OUT}/lstm_info.json", "w"), indent=1)
    print(res.round(3).to_string(index=False))

if __name__ == "__main__":
    main()
