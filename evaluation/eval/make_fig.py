"""Fig. 2: test MAE vs lead time (climatology core with its deployed settings)."""
import os, pandas as pd, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
HERE = os.path.dirname(os.path.abspath(__file__)); OUT = os.path.join(HERE, "out"); P = os.path.join(HERE, "..", "paper")
a = pd.read_csv(f"{OUT}/forecast_test_metrics.csv")
a = a[~a.model.isin(["Proposed statistical core", "Ridge (Fourier) [deployed settings]"])]
a["model"] = a["model"].replace({"Proposed statistical core [deployed settings]": "Proposed statistical core"})
r = pd.concat([a, pd.read_csv(f"{OUT}/lstm_test_metrics.csv"), pd.read_csv(f"{OUT}/adaptive_test_metrics.csv")])
names = {"Persistence": "Persistence", "Seasonal naive": "Seasonal naive", "Monthly climatology (rule)": "Monthly climatology", "Ridge (Fourier)": "Ridge (Fourier)",
         "LSTM (20 units, 5 seeds)": "LSTM", "Proposed statistical core": "Climatology core (v3)", "Adaptive anchor (online back-test)": "Adaptive anchor (v3.1)"}
style = {"Persistence": ("#1f77b4", "o", "-"), "Seasonal naive": ("#17becf", "s", "-"), "Monthly climatology": ("#7f7f7f", "^", "-"), "Ridge (Fourier)": ("#2ca02c", "v", "-"),
         "LSTM": ("#9467bd", "D", "-"), "Climatology core (v3)": ("#ff7f0e", "x", "--"), "Adaptive anchor (v3.1)": ("#d62728", "*", "-")}
plt.rcParams.update({"font.size": 7, "font.family": "serif", "axes.linewidth": 0.6})
fig, axs = plt.subplots(1, 4, figsize=(7.16, 1.85), constrained_layout=True)
panels = [("lab", "temp", "Lab temperature (°C)"), ("kitchen_mailroom", "temp", "Kitchen/Mailroom temp. (°C)"), ("lab", "hum", "Lab humidity (% RH)"), ("kitchen_mailroom", "hum", "Kitchen/Mailroom hum. (% RH)")]
hrs = {1: 11.4, 2: 22.8, 6: 68.4}
for ax, (room, var, title) in zip(axs, panels):
    for m, lab in names.items():
        s = r[(r.room == room) & (r["var"] == var) & (r.model == m)].sort_values("h"); c, mk, ls = style[lab]; ours = "v3.1" in lab
        ax.plot([hrs[h] for h in s.h], s.MAE, color=c, marker=mk, ls=ls, lw=1.4 if ours else 0.9, ms=4 if ours else 3, label=lab, zorder=5 if ours else 2)
    ax.set_title(title, fontsize=7); ax.set_xticks([11.4, 22.8, 68.4]); ax.set_xticklabels(["11.4", "22.8", "68.4"]); ax.set_xlabel("Lead time (h)"); ax.grid(alpha=0.3, lw=0.4)
axs[0].set_ylabel("Test MAE")
h, lb = axs[0].get_legend_handles_labels()
fig.legend(h, lb, loc="lower center", ncol=7, fontsize=6.3, frameon=False, bbox_to_anchor=(0.5, -0.13))
fig.savefig(f"{P}/fig_forecast.pdf", bbox_inches="tight"); fig.savefig(f"{P}/fig_forecast.png", dpi=200, bbox_inches="tight")
