// Runs the workflow's own adaptive anchor (anchor.js + helpers.js, identical to the n8n node) on an hourly series.
//   node hourly_anchor.js <items.json> <tasks.json> <out.json>
// items: [{timestamp, room_id, temperature, humidity, is_holiday, is_ramadan}]  (old sheet layout)
// tasks: [{origin: ISO, target: ISO, h}] ; every forecast uses only rows with ts <= origin.
const fs = require("fs");
const src = fs.readFileSync(__dirname + "/helpers.js", "utf8") + "\n" + fs.readFileSync(__dirname + "/anchor.js", "utf8") +
  "\nreturn { normalizeRows, adaptiveAnchor, localParts, idxAtOrBefore };";
const H = new Function(src)();
const [itemsF, tasksF, outF] = process.argv.slice(2);
const items = JSON.parse(fs.readFileSync(itemsF, "utf8"));
const rows = H.normalizeRows(items, items[0].room_id);
const byTs = new Map(rows.map((r, i) => [r.ts.getTime(), i]));
const tasks = JSON.parse(fs.readFileSync(tasksF, "utf8"));
const out = []; const t0 = Date.now();
for (const [n, k] of tasks.entries()) {
  const origin = new Date(k.origin), tgt = new Date(k.target);
  const end = H.idxAtOrBefore(rows, origin.getTime());
  if (end < 0) continue;
  const ti = byTs.get(tgt.getTime());
  const trow = ti != null ? rows[ti] : null;
  const info = { holiday: trow ? trow.holiday : 0, ramadan: trow ? trow.ramadan : 0, dow: H.localParts(tgt).dow };
  const a = H.adaptiveAnchor(rows, end, tgt, info);
  out.push({ origin: k.origin, target: k.target, h: k.h, last: rows[end].ts.toISOString(),
    t: { model: a.t.model, value: a.t.value, cands: a.t.candidates, mae: a.t.recent_mae },
    hh: { model: a.h.model, value: a.h.value, cands: a.h.candidates, mae: a.h.recent_mae } });
  if (n % 500 === 0) console.error(`${n}/${tasks.length} ${((Date.now() - t0) / (n + 1)).toFixed(0)} ms/call`);
}
fs.writeFileSync(outF, JSON.stringify(out));
console.error(`done ${out.length} in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
