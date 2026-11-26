"""Generate the LaTeX table bodies and in-text macros of the paper from eval/out/*."""
import json, os
import numpy as np, pandas as pd
HERE = os.path.dirname(__file__); OUT = os.path.join(HERE, "out"); P = os.path.join(HERE, "..", "paper", "tables"); os.makedirs(P, exist_ok=True)
J = lambda f: json.load(open(os.path.join(OUT, f)))
macros = {}

# ---------------- forecasting ----------------
a = pd.read_csv(f"{OUT}/forecast_test_metrics.csv")
# the climatology core is reported with its DEPLOYED settings (tau 48/36 h), as described in the paper
a = a[~a.model.isin(["Proposed statistical core", "Ridge (Fourier) [deployed settings]"])]
a["model"] = a["model"].replace({"Proposed statistical core [deployed settings]": "Proposed statistical core"})
l = pd.read_csv(f"{OUT}/lstm_test_metrics.csv"); d = pd.read_csv(f"{OUT}/adaptive_test_metrics.csv")
r = pd.concat([a, l, d], ignore_index=True)
order = [("Persistence", "Persistence"), ("Seasonal naive", "Seasonal na\\\"ive (24 h)"), ("Monthly climatology (rule)", "Monthly climatology (rule)"),
         ("Ridge (Fourier)", "Ridge, Fourier features"), ("LSTM (20 units, 5 seeds)", "LSTM (5 seeds)$^{\\dagger}$"),
         ("Proposed statistical core", "Climatology core"), ("Adaptive anchor (online back-test)", "\\textbf{Adaptive anchor}")]
cells = [("lab", "temp"), ("lab", "hum"), ("kitchen_mailroom", "temp"), ("kitchen_mailroom", "hum")]
def fmt(x, d=2): return "--" if pd.isna(x) else f"{x:.{d}f}"
for h in (1, 2):
    lines = []
    for key, lab in order:
        row = [lab]
        for room, var in cells:
            s = r[(r.room == room) & (r["var"] == var) & (r.h == h) & (r.model == key)].iloc[0]
            best = r[(r.room == room) & (r["var"] == var) & (r.h == h)].MAE.min()
            mae = fmt(s.MAE); mae = f"\\textbf{{{mae}}}" if abs(s.MAE - best) < 1e-9 else mae
            row += [mae, fmt(s.RMSE), fmt(s.MAPE, 1), fmt(s.R2)]
        lines.append(" & ".join(row) + " \\\\")
    open(f"{P}/forecast_h{h}.tex", "w").write("\n".join(lines) + "\n")
# robustness summary (regret)
r["cell"] = r.room + "|" + r["var"] + "|" + r.h.astype(str)
best = r.groupby("cell").MAE.transform("min"); r["regret"] = (r.MAE / best - 1) * 100
rob = r.groupby("model").agg(mean_regret=("regret", "mean"), max_regret=("regret", "max"), avg_rank=("MAE", lambda x: 0))
ranks = r.groupby("cell").MAE.rank(); r["rank"] = ranks
rob["avg_rank"] = r.groupby("model")["rank"].mean()
# hourly validation on real HA data (hourly_eval.py), combined into the same robustness table
HOURLY = os.path.join(HERE, "out", "hourly_metrics.csv")
hmap = {"Persistence": "persistence", "Seasonal naive": "seasonal_naive", "Monthly climatology (rule)": "monthly_climatology",
        "Ridge (Fourier)": "ridge_fourier", "LSTM (20 units, 5 seeds)": "lstm", "Proposed statistical core": "climatology_core",
        "Adaptive anchor (online back-test)": "anchor"}
hr = pd.read_csv(HOURLY) if os.path.exists(HOURLY) else None
if hr is not None:
    hr["cell"] = hr.room + "|" + hr["var"] + "|" + hr.h.astype(str)
    hb = hr.groupby("cell").MAE.transform("min"); hr["regret"] = (hr.MAE / hb - 1) * 100; hr["rank"] = hr.groupby("cell").MAE.rank()
    hrob = hr.groupby("model").agg(mean_regret=("regret", "mean"), max_regret=("regret", "max"), avg_rank=("rank", "mean"))
    kit = lambda var, h: hr[(hr.room == "kitchen") & (hr["var"] == var) & (hr.h == h)].set_index("model").MAE
    kcols = [kit("temp", 1), kit("temp", 24), kit("hum", 1), kit("hum", 24)]
cols_vals = {}
lines = []
for key, lab in order:
    s = rob.loc[key]; vals = [s.mean_regret, s.max_regret]
    if hr is not None:
        hk = hmap[key]; vals += [hrob.loc[hk].mean_regret, hrob.loc[hk].max_regret] + [c.loc[hk] for c in kcols]
    cols_vals[key] = vals
mins = [min(v[i] for v in cols_vals.values()) for i in range(len(next(iter(cols_vals.values()))))]
for key, lab in order:
    v = cols_vals[key]
    cells_ = [(f"{x:.1f}" if i < 4 else (f"{x:.3f}" if i in (4, 5) else f"{x:.2f}")) for i, x in enumerate(v)]
    cells_ = [f"\\textbf{{{c}}}" if abs(v[i] - mins[i]) < 5e-4 else c for i, c in enumerate(cells_)]
    lines.append(lab + " & " + " & ".join(cells_) + " \\\\")
open(f"{P}/forecast_regret.tex", "w").write("\n".join(lines) + "\n")
if hr is not None:
    hi_ = json.load(open(os.path.join(HERE, "out", "hourly_info.json")))
    macros["HrHours"] = f"{hi_['kitchen']['hours'] + hi_['lab']['hours']:,}"; macros["HrKitHours"] = f"{hi_['kitchen']['hours']:,}"; macros["HrLabHours"] = f"{hi_['lab']['hours']:,}"
    macros["HrStuck"] = str(max(hi_["stuck_hours_removed"].values()))
    macros["HrKitCases"] = str(int(hr[(hr.room == "kitchen")].n.max())); macros["HrLabCases"] = str(int(hr[(hr.room == "lab")].n.max()))
    macros["HrAnchorRank"] = f"{hrob.loc['anchor'].avg_rank:.1f}"; macros["HrAnchorMean"] = f"{hrob.loc['anchor'].mean_regret:.1f}"
    macros["HrAnchorMax"] = f"{hrob.loc['anchor'].max_regret:.0f}"; macros["HrCoreMax"] = f"{hrob.loc['climatology_core'].max_regret:.0f}"
    oth = hrob.drop(["anchor", "climatology_core"]).max_regret; macros["HrOthersMin"] = f"{oth.min():.0f}"; macros["HrOthersMax"] = f"{oth.max():.0f}"
    r2 = lambda var, h, m="anchor": hr[(hr.room == "kitchen") & (hr["var"] == var) & (hr.h == h) & (hr.model == m)].R2.iloc[0]
    macros["HrKitHumRtwoOne"] = f"{r2('hum', 1):.2f}"; macros["HrKitHumRtwoDay"] = f"{r2('hum', 24):.2f}"
    macros["HrKitTRtwoOne"] = f"{r2('temp', 1):.2f}"; macros["HrKitTRtwoDay"] = f"{r2('temp', 24):.2f}"
macros["AnchorMaxRegret"] = f"{rob.loc['Adaptive anchor (online back-test)'].max_regret:.0f}"
others = rob.drop("Adaptive anchor (online back-test)").max_regret
macros["OthersMinMaxRegret"] = f"{others.min():.0f}"; macros["OthersMaxMaxRegret"] = f"{others.max():.0f}"
macros["PersistKitchenTmae"] = fmt(r[(r.room == "kitchen_mailroom") & (r["var"] == "temp") & (r.h == 1) & (r.model == "Persistence")].MAE.iloc[0])
macros["AnchorKitchenTmae"] = fmt(r[(r.room == "kitchen_mailroom") & (r["var"] == "temp") & (r.h == 1) & (r.model == "Adaptive anchor (online back-test)")].MAE.iloc[0])
macros["CoreLabTmae"] = fmt(r[(r.room == "lab") & (r["var"] == "temp") & (r.h == 1) & (r.model == "Proposed statistical core")].MAE.iloc[0])
macros["AnchorLabTmae"] = fmt(r[(r.room == "lab") & (r["var"] == "temp") & (r.h == 1) & (r.model == "Adaptive anchor (online back-test)")].MAE.iloc[0])
hum = r[(r["var"] == "hum")]
macros["HumMAEmin"] = fmt(hum.MAE.min(), 1); macros["HumMAEmax"] = fmt(hum.MAE.max(), 1); macros["HumRtwoMax"] = fmt(hum.R2.max(), 2)
sel = J("forecast_selection.json"); ad = J("adaptive_info.json"); li = J("lstm_info.json")
macros["RidgeAlphaT"] = f"{sel['Ridge (Fourier)|temp']['chosen']:g}"; macros["RidgeAlphaH"] = f"{sel['Ridge (Fourier)|hum']['chosen']:g}"
macros["AnchorW"] = str(ad["W_temp"])
best_by_cell = r.groupby("cell").MAE.transform("min")
macros["AnchorFirsts"] = str(int(((r.model == "Adaptive anchor (online back-test)") & ((r.MAE - best_by_cell).abs() < 5e-4)).sum()))
macros["LSTMepochs"] = ", ".join(str(v["best_epoch"]) for room in li["train_info"].values() for v in room.values())
sz = J("split_sizes.json")["lab"]; macros["Ntrain"], macros["Nval"], macros["Ntest"] = str(sz["train"]), str(sz["val"]), str(sz["test"])

# ---------------- anomaly ----------------
an = J("anomaly_results.json")
pooled = {x["detector"]: x for x in an["pooled"]}; ev = {x["detector"]: x for x in an["event_recall_by_type"]}
dorder = [("D1 safety limits", "L1 room limits"), ("D2 monthly mean +- 2 SD", "Monthly $\\mu\\pm2\\sigma$"), ("D3 hybrid D1|D2 (original)", "Rule baseline (L1 $\\cup$ $\\mu\\pm2\\sigma$)"),
          ("D4 seasonal comfort band", "L2 seasonal comfort band"), ("D5 rate of change (p99)", "L3 rate of change"), ("D6 flatline (stuck sensor)", "L4 flatline"),
          ("D7 agentic v3: D4|D5", "Band and rate baseline (L2 $\\cup$ L3)"), ("D8 proposed: D1|D4|D5|D6", "\\textbf{Full detector (L1--L4)}")]
lines = []
for key, lab in dorder:
    p, e = pooled[key], ev[key]
    lines.append(f"{lab} & {p['precision']:.2f} & {p['recall']:.2f} & {p['F1']:.2f} & {p['FAR']:.3f} & {p['miss_rate']:.2f} & "
                 + " & ".join(f"{e['ev_'+t]:.2f}" for t in ["spike", "hvac_failure", "drift", "stuck", "out_of_range"]) + " \\\\")
open(f"{P}/anomaly.tex", "w").write("\n".join(lines) + "\n")
macros["AnoFoneProp"] = f"{pooled['D8 proposed: D1|D4|D5|D6']['F1']:.2f}"; macros["AnoFoneVone"] = f"{pooled['D3 hybrid D1|D2 (original)']['F1']:.2f}"
macros["AnoFoneVthree"] = f"{pooled['D7 agentic v3: D4|D5']['F1']:.2f}"; macros["AnoFARProp"] = f"{pooled['D8 proposed: D1|D4|D5|D6']['FAR']:.3f}"
macros["AnoRecProp"] = f"{pooled['D8 proposed: D1|D4|D5|D6']['recall']:.2f}"; macros["AnoPrecProp"] = f"{pooled['D8 proposed: D1|D4|D5|D6']['precision']:.2f}"
macros["AnoReps"] = str(an["design"]["replicates"])
pk = {x["detector"]: x for x in an["pooled_breaches_kept"]}
macros["AnoFARPct"] = f"{pooled['D8 proposed: D1|D4|D5|D6']['FAR']*100:.1f}"
macros["AnoLonePrecKept"] = f"{pk['D1 safety limits']['precision']:.2f}"; macros["AnoPrecPropKept"] = f"{pk['D8 proposed: D1|D4|D5|D6']['precision']:.2f}"
macros["AnoFonePropKept"] = f"{pk['D8 proposed: D1|D4|D5|D6']['F1']:.2f}"; macros["AnoFARPropKept"] = f"{pk['D8 proposed: D1|D4|D5|D6']['FAR']:.3f}"
macros["AnoFoneVoneKept"] = f"{pk['D3 hybrid D1|D2 (original)']['F1']:.2f}"
others_stuck = max(ev[k]["ev_stuck"] for k in ev if k not in ("D6 flatline (stuck sensor)", "D8 proposed: D1|D4|D5|D6"))
macros["AnoStuckOthersMax"] = f"{others_stuck*100:.0f}"
macros["AnoMinTypeRecall"] = f"{min(ev['D8 proposed: D1|D4|D5|D6']['ev_'+t] for t in ['spike','hvac_failure','drift','stuck','out_of_range'])*100:.0f}"
cl = pd.DataFrame(an["clean_alarm_rate_by_room_var"])
lv = cl.groupby(["room", "var"]).limit_violation_rate.first()
macros["ViolLabRH"] = f"{lv[('lab','hum')]*100:.0f}"; macros["ViolMailRH"] = f"{lv[('mailroom','hum')]*100:.0f}"; macros["ViolKitRH"] = f"{lv[('kitchen','hum')]*100:.0f}"
labT = cl[(cl.room == "lab") & (cl["var"] == "temp") & (cl.detector == "D4 seasonal comfort band")].alarm_rate_in_limits.iloc[0]
macros["LabTcomfortAlarm"] = f"{labT*100:.0f}"

# ---------------- energy / comfort ----------------
en = J("energy_results.json")
names = {"Fridge": "Fridge", "Water Dispenser": "Water dispenser", "Printer": "Printer", "Kettle": "Kettle", "Coffee Machine": "Coffee machine", "Desktop": "Lab desktop", "Microwave": "Microwave"}
livekey = {"Printer": "printer", "Kettle": "kettle", "Coffee Machine": "coffee_machine", "Microwave": "microwave", "Water Dispenser": "water_dispenser"}
lines = []
for k, v in sorted(en["m5_energy"].items(), key=lambda x: -x[1]["kWh"]):
    lk = livekey.get(k); lv_ = en["live_log"].get(lk) if lk else None; sv = en["savings_estimate"].get(lk) if lk else None
    lines.append(f"{names[k]} & {v['kWh']:.1f} & {v['share']*100:.1f} & {v['annualised_kWh']:.0f} & {v['peak_window_kW']*1000:.0f} & "
                 + (f"{lv_['hours']:,} & {lv_['after_hours_energy_share']*100:.0f} & {lv_['peak_hourly_W']:.0f}" if lv_ else "-- & -- & --") + " & "
                 + (f"{sv['avoidable_kWh_per_year_full']:.0f}" if sv else "--") + " \\\\")
lines.append(f"\\midrule Total & {en['m5_total_kWh']:.1f} & 100 & {en['plug_load_annualised_kWh_M5']:.0f} & & & & & \\\\")
open(f"{P}/energy.tex", "w").write("\n".join(lines) + "\n")
robust = [k for k in ("printer", "kettle", "microwave") if en["live_log"][k]["hours"] >= 700]
s_rob = sum(en["savings_estimate"][k]["avoidable_kWh_per_year_full"] for k in robust)
macros["SaveRobust"] = f"{s_rob:.0f}"; macros["SaveRobustPct"] = f"{s_rob / en['plug_load_annualised_kWh_M5'] * 100:.0f}"
macros["SaveRobustAED"] = f"{s_rob*en['tariff_AED_per_kWh'][0]:.0f}--{s_rob*en['tariff_AED_per_kWh'][1]:.0f}"
macros["PlugAnnual"] = f"{en['plug_load_annualised_kWh_M5']:,.0f}"; macros["MfiveTotal"] = f"{en['m5_total_kWh']:.0f}"
macros["AfterHoursFrac"] = f"{en['after_hours_fraction_of_year']*100:.0f}"
macros["PrinterAH"] = f"{en['live_log']['printer']['after_hours_energy_share']*100:.0f}"; macros["PrinterHours"] = f"{en['live_log']['printer']['hours']:,}"
macros["PrinterCov"] = f"{en['live_log']['printer']['coverage']*100:.0f}"
macros["LabPCah"] = f"{en['live_log']['lab_pc']['on_share_after_hours']*100:.0f}"
c = en["comfort"]
lines = []
for room, lab in (("lab", "Lab"), ("kitchen", "Kitchen/Mail.$^{\\ddagger}$")):
    v = c[room]
    lines.append(f"{lab} & {v['T_mean']:.1f} [{v['T_min']:.1f}, {v['T_max']:.1f}] & {v['RH_mean']:.1f} [{v['RH_max']:.0f}] & {v['share_T_below_band (overcooling)']*100:.0f} & "
                 f"{v['share_RH_gt_60']*100:.0f} & {v['share_RH_gt_65']*100:.0f} & {v['share_RH_gt_70']*100:.0f} \\\\")
open(f"{P}/comfort.tex", "w").write("\n".join(lines) + "\n")
macros["OvercoolLab"] = f"{c['lab']['share_T_below_band (overcooling)']*100:.0f}"; macros["OvercoolKit"] = f"{c['kitchen']['share_T_below_band (overcooling)']*100:.0f}"
macros["RHsixtyfiveKit"] = f"{c['kitchen']['share_RH_gt_65']*100:.0f}"; macros["RHsixtyfiveLab"] = f"{c['lab']['share_RH_gt_65']*100:.0f}"

# ---------------- reliability benchmark ----------------
B = os.path.join(HERE, "..", "wf_v31", "bench")
PRE = "oai_" if os.path.exists(os.path.join(B, "oai_ok.json")) else "v31_"   # OpenAI model nodes (current) or Gemini (earlier runs)
rel = []
for fn, lab in ((PRE + "ok.json", "LLM healthy"), (PRE + "fail503.json", "LLM unavailable (HTTP 503)"), (PRE + "invalid.json", "Non-JSON LLM output"),
                (PRE + "outofband.json", "LLM value +10\\,\\textdegree C off")):
    f = os.path.join(B, fn)
    if not os.path.exists(f): continue
    j = json.load(open(f)); runs = j["runs"]; s = j["summary"]
    fb = np.mean(["fallback" in (x.get("reasoning") or "") or "error" in (x.get("reasoning") or "").lower() or "not valid JSON" in (x.get("reasoning") or "") for x in runs])
    within = np.mean([abs((x["temperature"] or 0) - (x["baseline_t"] or 0)) <= 1.5 + 1e-6 for x in runs if x["temperature"] is not None and x["baseline_t"] is not None])
    star = "$^{*}$" if fn.endswith("fail503.json") and s["valid_rate"] < 1 else ""
    rel.append(f"{lab} & {s['n']} & {s['valid_rate']*100:.0f}{star} & {fb*100:.0f} & {within*100:.0f} & {s['latency_median_s']:.1f} & {('$>$300' if star else f"{s['latency_p95_s']:.1f}")} \\\\")
open(f"{P}/reliability.tex", "w").write("\n".join(rel) + "\n")
def lat(fn, key="latency_median_s"):
    f = os.path.join(B, fn)
    return f"{json.load(open(f))['summary'][key]:.1f}" if os.path.exists(f) else "\\TBD{s}"
macros["RelLatOK"] = lat(PRE + "ok.json"); macros["RelLatFail"] = lat(PRE + "fail503.json"); macros["RelLatFailP"] = lat(PRE + "fail503.json", "latency_p95_s")
with open(f"{P}/macros.tex", "w") as f:
    for k, v in macros.items(): f.write(f"\\newcommand{{\\{k}}}{{{v}}}\n")
print(json.dumps(macros, indent=1)); print("tables written to", P)
