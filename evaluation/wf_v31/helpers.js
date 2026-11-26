// ===================== AERIS shared helpers (same block in every code node) =====================
// Reads the Google Sheet in either layout:
//  • NEW "sensor_data" layout: one row per hour, one column per room/device
//    (kitchen_temperature_c, lab_humidity_pct, microwave_power_w, ...)
//  • OLD layout: timestamp, room_id, temperature, humidity
// and turns it into one record per room per hour.
const TZ_OFFSET_H = 4; // Asia/Dubai (UTC+4, no daylight saving)
const WORK_START_H = 8, WORK_END_H = 18; // office hours used for "working time"

const ROOMS = {
  1: {
    name: "Kitchen", t: "kitchen_temperature_c", h: "kitchen_humidity_pct",
    note: "Shared kitchen. The Aqara climate sensor is installed here.",
    signals: [
      { key: "light", col: "kitchen_light_on", label: "Kitchen light", kind: "onoff" },
      { key: "microwave_w", col: "microwave_power_w", label: "Microwave", kind: "power", activeW: 50 },
      { key: "coffee_w", col: "coffee_machine_power_w", label: "Coffee machine", kind: "power", activeW: 50 },
      { key: "kettle_w", col: "kettle_power_w", label: "Kettle", kind: "power", activeW: 100 },
      { key: "water_dispenser_w", col: "water_dispenser_power_w", label: "Water dispenser", kind: "power", activeW: 60 },
    ],
  },
  2: {
    name: "Lab", t: "lab_temperature_c", h: "lab_humidity_pct",
    note: "Data lab with workstations.",
    signals: [
      { key: "light", col: "lab_light_on", label: "Lab light", kind: "onoff" },
      { key: "pc_on", col: "lab_pc_on", label: "Lab PC", kind: "onoff" },
    ],
  },
  3: {
    name: "Mailroom", t: "mailroom_temperature_c", h: "mailroom_humidity_pct",
    note: "Mailroom. It has no climate sensor of its own: its temperature/humidity are the kitchen sensor's readings.",
    signals: [
      { key: "light", col: "mailroom_light_on", label: "Mailroom light", kind: "onoff" },
      { key: "occupied", col: "mailroom_occupied", label: "Mailroom occupancy", kind: "onoff" },
      { key: "printer_w", col: "printer_power_w", label: "Printer", kind: "power", activeW: 50 },
    ],
  },
};
const BUILDING_SIGNALS = [
  { key: "tv_w", col: "corridor_tv_power_w", label: "Corridor TV", kind: "power", activeW: 20 },
];
const DOW = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

function num(v) {
  if (v === null || v === undefined || v === "") return NaN;
  if (typeof v === "number") return v;
  return Number(String(v).replace(/,/g, "").trim());
}
function parseTs(v) {
  if (v === null || v === undefined || v === "") return null;
  if (typeof v === "number") { // Google Sheets serial date (local Dubai time)
    return new Date(Math.round((v - 25569) * 86400000) - TZ_OFFSET_H * 3600000);
  }
  let s = String(v).trim();
  if (/^\d{4}-\d{2}-\d{2} \d/.test(s)) s = s.replace(" ", "T");
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(s)) s += "+04:00"; // no zone given → Dubai
  const d = new Date(s);
  return isNaN(d.getTime()) ? null : d;
}
// Calendar fields in Dubai local time
function localParts(d) {
  const l = new Date(d.getTime() + TZ_OFFSET_H * 3600000);
  return {
    year: l.getUTCFullYear(), month: l.getUTCMonth() + 1, day: l.getUTCDate(),
    hour: l.getUTCHours(), dow: DOW[l.getUTCDay()],
    ymd: l.toISOString().slice(0, 10),
    label: l.toISOString().slice(0, 16).replace("T", " "),
  };
}
function isWeekend(dow) { return dow === "Saturday" || dow === "Sunday"; }
function dayTypeOf(r) { return r.holiday ? "holiday" : (isWeekend(r.dow) ? "weekend" : "workday"); }
function isWorkingTime(r) { return dayTypeOf(r) === "workday" && r.hour >= WORK_START_H && r.hour < WORK_END_H; }
function flag(v) { const n = num(v); return Number.isFinite(n) && n >= 0.5 ? 1 : 0; }

// items: n8n items (or plain objects) → [{ts, room, t, h, year, month, hour, dow, holiday, ramadan, measured, sig:{}, bsig:{}}]
function normalizeRows(items, onlyRoom) {
  const out = [];
  for (const it of items) {
    const row = it && it.json ? it.json : it;
    if (!row) continue;
    const ts = parseTs(row.timestamp ?? row.Timestamp ?? row.time);
    if (!ts) continue;
    const p = localParts(ts);
    const base = {
      ts, year: p.year, month: p.month, hour: p.hour, ymd: p.ymd,
      dow: row.day_of_week ? String(row.day_of_week).trim() : p.dow,
      holiday: flag(row.is_holiday), ramadan: flag(row.is_ramadan),
    };
    const bsig = {};
    for (const s of BUILDING_SIGNALS) { const v = num(row[s.col]); if (Number.isFinite(v)) bsig[s.key] = v; }

    if (row.kitchen_temperature_c !== undefined || row.lab_temperature_c !== undefined) {
      for (const [rid, cfg] of Object.entries(ROOMS)) {
        if (onlyRoom != null && +rid !== +onlyRoom) continue;
        const t = num(row[cfg.t]), h = num(row[cfg.h]);
        if (!Number.isFinite(t) || !Number.isFinite(h)) continue;
        const sig = {};
        for (const s of cfg.signals) { const v = num(row[s.col]); if (Number.isFinite(v)) sig[s.key] = v; }
        // real_climate (1 = measured, 0 = synthetic) is optional; null when the sheet has no such column
        const measured = row.real_climate === undefined || row.real_climate === "" ? null : flag(row.real_climate);
        out.push({ ...base, room: +rid, t, h, measured, sig, bsig });
      }
    } else if (row.room_id !== undefined) {
      const rid = +num(row.room_id);
      if (onlyRoom != null && rid !== +onlyRoom) continue;
      const t = num(row.temperature), h = num(row.humidity);
      if (!Number.isFinite(rid) || !Number.isFinite(t) || !Number.isFinite(h)) continue;
      out.push({ ...base, room: rid, t, h, measured: null, sig: {}, bsig });
    }
  }
  out.sort((a, b) => a.ts - b.ts);
  return out;
}

function mean(a) { return a.length ? a.reduce((s, x) => s + x, 0) / a.length : NaN; }
function std(a) { if (!a.length) return NaN; const m = mean(a); return Math.sqrt(mean(a.map(x => (x - m) * (x - m)))); }
function quantile(a, q) {
  if (!a.length) return NaN;
  const s = [...a].sort((x, y) => x - y);
  const i = (s.length - 1) * q, lo = Math.floor(i), hi = Math.ceil(i);
  return lo === hi ? s[lo] : s[lo] + (s[hi] - s[lo]) * (i - lo);
}
function round(x, d = 2) { return Number.isFinite(x) ? Number(x.toFixed(d)) : null; }
function clamp(x, lo, hi) { return Math.max(lo, Math.min(hi, x)); }
function roomName(id) { return (ROOMS[id] && ROOMS[id].name) || `Room ${id}`; }
