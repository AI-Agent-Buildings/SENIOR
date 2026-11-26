const fs = require("fs");
const src = fs.readFileSync(__dirname + "/helpers.js", "utf8") + "\n" + fs.readFileSync(__dirname + "/anchor.js", "utf8") +
  "\nreturn { normalizeRows, adaptiveAnchor, candidateForecasts, localParts, dayTypeOf };";
const H = new Function(src)();
const items = JSON.parse(fs.readFileSync(__dirname + "/m5_lab_items.json", "utf8"));
const ref = JSON.parse(fs.readFileSync(__dirname + "/py_ref_lab.json", "utf8"));
const rows = H.normalizeRows(items, 2);
const grid = items.map(it => new Date(it.timestamp));
const MAP = { persistence: "Persistence", seasonal_naive: "Seasonal naive", monthly_climatology: "Monthly climatology (rule)", ridge_fourier: "Ridge (Fourier)", climatology_core: "Proposed statistical core" };
let n = 0, pickSame = 0, maxDiff = 0, candMax = {}; const t0 = Date.now();
for (const [key, r] of Object.entries(ref)) {
  const [v, h, ts] = key.split("|");
  const tgt = new Date(ts.replace(" ", "T") + "+04:00");
  const gi = grid.findIndex(g => g.getTime() === tgt.getTime());
  const originTs = grid[gi - +h].getTime();
  let end = -1; for (let k = 0; k < rows.length; k++) if (rows[k].ts.getTime() <= originTs) end = k;
  const row = rows.find(x => x.ts.getTime() === tgt.getTime());
  const info = { holiday: row ? row.holiday : 0, ramadan: row ? row.ramadan : 0, dow: H.localParts(tgt).dow };
  const a = H.adaptiveAnchor(rows, end, tgt, info);
  const k = v === "temp" ? "t" : "h";
  n++; if (MAP[a[k].model] === r.pick) pickSame++;
  maxDiff = Math.max(maxDiff, Math.abs(a[k].value - r.p));
  for (const [c, pv] of Object.entries(a[k].candidates)) candMax[c] = Math.max(candMax[c] || 0, Math.abs(pv - r.cands[MAP[c]]));
}
console.log({ n, pickAgreement: (pickSame / n).toFixed(3), maxAnchorDiff: maxDiff.toFixed(4), candMaxDiff: candMax, ms_per_call: ((Date.now() - t0) / n).toFixed(1) });
