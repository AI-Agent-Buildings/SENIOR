"""Energy, demand and comfort indicators from MEASURED data only.
(1) M5 cumulative energy meters, 1 Jan - 20 Jun 2024 (11.4 h resolution).
(2) Live Home Assistant hourly log, 2026 (only hours flagged real_* = 1).
(3) Counterfactual (estimated, not measured) savings of the AERIS after-hours plug-load actions.
(4) Comfort / limit indicators of the measured climate."""
import glob
import numpy as np, pandas as pd
from common import M5, SENSOR_CSV, climate, save_json, OUT

TARIFF_AED = (0.29, 0.44)   # SEWA published slab rates incl. 6-fils fuel surcharge (uaeinform.com, Sep 2026); assumption
WORK = (8, 18)

def load(p):
    d = pd.read_csv(p); d.columns = ["time", "v"]; d["time"] = pd.to_datetime(d.time.str[:19])
    return d.set_index("time").v.astype(float)

def m5_energy():
    out = {}
    for f in sorted(glob.glob(f"{M5}/KWh/Total/*.csv")):
        name = f.split("Data ")[-1][:-4]
        s = load(f).dropna()
        d = s.diff()
        d[d < 0] = np.nan                                   # meter resets -> missing
        days = (s.index[-1] - s.index[0]).total_seconds() / 86400
        e = float(d.sum())
        out[name] = {"kWh": e, "days": days, "kWh_per_day": e / days, "annualised_kWh": e / days * 365,
                     "peak_window_kW": float(d.max() / 11.4), "mean_kW": e / days / 24, "resets": int((s.diff() < 0).sum())}
    tot = sum(v["kWh"] for v in out.values())
    for v in out.values(): v["share"] = v["kWh"] / tot
    return out, tot

def live_log():
    s = pd.read_csv(SENSOR_CSV)
    s["ts"] = pd.to_datetime(s.timestamp.str[:19])
    s["hour"] = s.ts.dt.hour; s["dow"] = s.ts.dt.dayofweek
    s["after_hours"] = ~((s.dow < 5) & (s.is_holiday == 0) & (s.hour >= WORK[0]) & (s.hour < WORK[1]))
    sig = {"printer": ("printer_power_w", "real_printer"), "microwave": ("microwave_power_w", "real_microwave"),
           "kettle": ("kettle_power_w", "real_kettle"), "water_dispenser": ("water_dispenser_power_w", "real_water"),
           "coffee_machine": ("coffee_machine_power_w", "real_coffee"), "corridor_tv": ("corridor_tv_power_w", "real_tv")}
    res = {}
    for k, (col, fl) in sig.items():
        r = s[s[fl] == 1]
        if r.empty: continue
        span_h = (r.ts.max() - r.ts.min()).total_seconds() / 3600 + 1
        kwh = r[col].sum() / 1000                              # hourly mean W x 1 h
        ah = r[r.after_hours]
        res[k] = {"hours": int(len(r)), "start": str(r.ts.min()), "end": str(r.ts.max()), "coverage": len(r) / span_h,
                  "kWh": kwh, "mean_W": float(r[col].mean()), "peak_hourly_W": float(r[col].max()),
                  "after_hours_share_of_hours": float(r.after_hours.mean()),
                  "after_hours_kWh": float(ah[col].sum() / 1000), "after_hours_energy_share": float(ah[col].sum() / max(1e-9, r[col].sum())),
                  "after_hours_mean_W": float(ah[col].mean()) if len(ah) else 0.0,
                  "work_mean_W": float(r[~r.after_hours][col].mean()) if (~r.after_hours).any() else 0.0}
    # also live occupancy / light logs
    for k, (col, fl) in {"mailroom_occupancy": ("mailroom_occupied", "real_mailroom_occupancy"), "mailroom_light": ("mailroom_light_on", "real_mailroom_light"),
                         "kitchen_light": ("kitchen_light_on", "real_kitchen_light"), "lab_light": ("lab_light_on", "real_lab_light"), "lab_pc": ("lab_pc_on", "real_pc")}.items():
        r = s[s[fl] == 1]
        if r.empty: continue
        span_h = (r.ts.max() - r.ts.min()).total_seconds() / 3600 + 1
        res[k] = {"hours": int(len(r)), "start": str(r.ts.min()), "end": str(r.ts.max()), "coverage": len(r) / span_h,
                  "on_share": float(r[col].mean()), "on_share_after_hours": float(r[r.after_hours][col].mean()) if r.after_hours.any() else None}
    # hours of the year that are after-hours under the UAE calendar (2026)
    yr = s[s.ts.dt.year == 2025]
    ah_frac = float(yr.after_hours.mean())
    return res, ah_frac

def savings(live, ah_frac, m5):
    """AERIS energy actions switch targeted loads off after hours. Estimate on ONE baseline (the measured M5 2024
    consumption): avoidable = annualised M5 energy x share of the device's energy used after hours in the live HA log.
    Assumes the 2026 after-hours share applies to 2024 use and full operator compliance (an upper bound)."""
    targeted = {"printer": "Printer", "coffee_machine": "Coffee Machine", "kettle": "Kettle", "microwave": "Microwave"}
    rows = {}
    for k, m5name in targeted.items():
        if k not in live or m5name not in m5: continue
        share = live[k]["after_hours_energy_share"]; base = m5[m5name]["annualised_kWh"]
        e_year = share * base
        rows[k] = {"after_hours_energy_share": share, "m5_annual_kWh": base, "avoidable_kWh_per_year_full": e_year,
                   "avoidable_kWh_per_year_half": e_year / 2, "measured_hours": live[k]["hours"],
                   "aed_per_year_full": [e_year * TARIFF_AED[0], e_year * TARIFF_AED[1]]}
    return rows

def comfort():
    from anomaly_eval import COMFORT, SAFETY
    c = climate(); out = {}
    for room, key in (("lab", "lab"), ("kitchen", "kitchen_mailroom"), ("mailroom", "kitchen_mailroom")):
        d = c[key].dropna()
        band_t = np.array([COMFORT[m][:2] for m in d.index.month]); band_h = np.array([COMFORT[m][2:] for m in d.index.month])
        t, h = d.temp.values, d.hum.values
        out[room] = {"n_windows": int(len(d)),
                     "T_mean": float(t.mean()), "T_min": float(t.min()), "T_max": float(t.max()),
                     "RH_mean": float(h.mean()), "RH_max": float(h.max()),
                     "share_T_outside_comfort_band": float(((t < band_t[:, 0]) | (t > band_t[:, 1])).mean()),
                     "share_T_below_band (overcooling)": float((t < band_t[:, 0]).mean()),
                     "share_RH_above_band": float((h > band_h[:, 1]).mean()),
                     "share_RH_gt_60": float((h > 60).mean()), "share_RH_gt_65": float((h > 65).mean()), "share_RH_gt_70": float((h > 70).mean()),
                     "RH_excess_pct_hours_over_65": float(np.clip(h - 65, 0, None).sum() * 11.4),
                     "share_outside_room_limits_T": float(((t < SAFETY[room]["temp"][0]) | (t > SAFETY[room]["temp"][1])).mean()),
                     "share_outside_room_limits_RH": float(((h < SAFETY[room]["hum"][0]) | (h > SAFETY[room]["hum"][1])).mean())}
    return out

def main():
    m5, tot = m5_energy()
    live, ah_frac = live_log()
    sav = savings(live, ah_frac, m5)
    com = comfort()
    res = {"m5_energy": m5, "m5_total_kWh": tot, "live_log": live, "after_hours_fraction_of_year": ah_frac,
           "savings_estimate": sav, "savings_total_full_kWh": sum(v["avoidable_kWh_per_year_full"] for v in sav.values()),
           "plug_load_annualised_kWh_M5": sum(v["annualised_kWh"] for v in m5.values()), "tariff_AED_per_kWh": TARIFF_AED, "comfort": com}
    save_json("energy_results.json", res)
    print("M5 measured plug-load energy (1 Jan-20 Jun 2024):")
    for k, v in sorted(m5.items(), key=lambda x: -x[1]["kWh"]):
        print(f"  {k:16s} {v['kWh']:7.1f} kWh ({v['share']*100:4.1f} %)  {v['kWh_per_day']:.3f} kWh/d  annual {v['annualised_kWh']:6.0f} kWh  peak-window {v['peak_window_kW']*1000:5.0f} W  resets={v['resets']}")
    print(f"  TOTAL {tot:.1f} kWh, annualised {res['plug_load_annualised_kWh_M5']:.0f} kWh/yr")
    print(f"after-hours fraction of the year: {ah_frac:.3f}")
    for k, v in live.items(): print(" live", k, {a: (round(b, 3) if isinstance(b, float) else b) for a, b in v.items()})
    for k, v in sav.items(): print(" saving", k, {a: (np.round(b, 1) if not isinstance(b, int) else b) for a, b in v.items()})
    print(f" total avoidable (100% compliance): {res['savings_total_full_kWh']:.0f} kWh/yr = "
          f"{res['savings_total_full_kWh']/res['plug_load_annualised_kWh_M5']*100:.1f}% of measured plug load")
    for k, v in com.items(): print(" comfort", k, {a: round(b, 3) for a, b in v.items()})

if __name__ == "__main__":
    main()
