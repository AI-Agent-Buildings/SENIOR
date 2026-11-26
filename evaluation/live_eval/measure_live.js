#!/usr/bin/env node
/* Live measurement of the AERIS real-time path (Home Assistant via n8n) and of the deployed agentic workflow.
 * Node.js 18+, no packages. Run it from a computer on the internet (e.g. on campus):
 *
 *   node measure_live.js --voice https://<n8n>/webhook/voice --voice-key <voice access key>
 *                        [--agentic https://<n8n>/webhook/agenticAI --agentic-key <dashboard access key>]
 *                        [--n 20] [--device "lab light"] [--no-switch] [--agentic-n 10]
 *
 * A. live reading   : "what's the temperature?"        -> n8n reads Home Assistant, replies with the value
 * B. live overview  : "what's on right now?"            -> n8n reads all HA states
 * C. live switching : "turn on/off the <device>"        -> n8n calls the HA service (n/2 on/off pairs, the
 *                     device is switched OFF again at the end). Pick a device that is safe to toggle (default:
 *                     the lab light) and run it when the room is empty; if the assistant asks for confirmation
 *                     because the room is occupied, the run stops switching and reports it.
 * D. agentic request: the deployed analytical workflow with the real LLM, for the current hour (optional).
 *
 * Times are end-to-end, measured by this computer (request sent -> reply received), so they include the
 * internet path to the n8n server. Results: live_results.json and live_results.csv in this folder.
 */
const fs = require("fs"), path = require("path");
const arg = (k, d) => { const i = process.argv.indexOf("--" + k); return i > 0 ? process.argv[i + 1] : d; };
const flag = (k) => process.argv.includes("--" + k);
const VOICE = arg("voice"), VKEY = arg("voice-key", ""), AG = arg("agentic"), AKEY = arg("agentic-key", "");
const N = +arg("n", 20), DEVICE = arg("device", "lab light"), AGN = +arg("agentic-n", 10), SWITCH = !flag("no-switch");
if (!VOICE) { console.error("Usage: node measure_live.js --voice https://<n8n>/webhook/voice --voice-key <key> [--agentic URL --agentic-key KEY]"); process.exit(1); }
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const rows = [];

async function call(url, body, headers = {}, timeout = 60000) {
  const t0 = performance.now();
  try {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body), signal: AbortSignal.timeout(timeout) });
    const text = await r.text(); let j = null; try { j = JSON.parse(text); } catch (_) {}
    return { ms: performance.now() - t0, status: r.status, json: j, text: text.slice(0, 300) };
  } catch (e) { return { ms: performance.now() - t0, status: 0, json: null, text: String(e).slice(0, 200) }; }
}
async function voice(test, text, extra = {}) {
  const r = await call(VOICE, { text, key: VKEY, ...extra });
  const j = r.json || {};
  // a reading only counts as successful when a value came back (not "unavailable"); a switch when HA confirmed it
  const ok = r.status === 200 && j.ok !== false && (test !== "reading" || (j.readings || []).length > 0)
    && (test !== "switch" || (j.actions || []).some(a => /done|already/.test(a.result || "")));
  const row = { test, text, ms: Math.round(r.ms), http: r.status, ok, intent: j.intent || null, needs_confirm: !!j.needs_confirm,
    actions: (j.actions || []).map(a => `${a.device || a.entity_id}:${a.result || ""}`).join(" "), readings: (j.readings || []).length,
    reply: (j.reply || r.text || "").replace(/\s+/g, " ").slice(0, 160), time: new Date().toISOString() };
  rows.push(row);
  console.log(`${test.padEnd(9)} ${String(row.ms).padStart(6)} ms  ${ok ? "ok  " : "FAIL"} ${row.reply.slice(0, 90)}`);
  return row;
}

(async () => {
  console.log(`AERIS live measurement - ${new Date().toISOString()}\n`);
  // quick check of the key before doing anything else
  const first = await voice("check", "help");
  if (first.http !== 200 || first.intent === "auth") { console.log("\nThe voice webhook did not accept the request (wrong URL or access key?). Nothing else was run."); return save(); }

  for (let i = 0; i < N; i++) { await voice("reading", "what's the temperature?"); await sleep(1000); }
  for (let i = 0; i < Math.min(N, 10); i++) { await voice("overview", "what's on right now?"); await sleep(1000); }
  if (!rows.some(x => x.test === "reading" && x.ok)) console.log("\nNote: no temperature value came back - check the climate sensor in Home Assistant.");

  if (SWITCH) {
    let stopped = false;
    for (let i = 0; i < Math.ceil(N / 2) && !stopped; i++) {
      for (const verb of ["on", "off"]) {
        const r = await voice("switch", `turn ${verb} the ${DEVICE}`);
        if (r.needs_confirm) { console.log(`\nThe assistant asks for confirmation (someone is in the room). Switching stopped; run again when the room is empty.`); stopped = true; break; }
        await sleep(3000);
      }
    }
    await voice("restore", `turn off the ${DEVICE}`);
  }

  if (AG) {
    for (let i = 0; i < AGN; i++) {
      const now = new Date(); now.setMinutes(0, 0, 0);
      const room = (i % 3) + 1;
      const r = await call(AG, { date: now.toISOString().slice(0, 16), room_id: room }, AKEY ? { "X-AERIS-Key": AKEY } : {}, 180000);
      const j = r.json || {};
      const ok = r.status === 200 && typeof j.temperature === "number" && !!j.recommendation;
      rows.push({ test: "agentic", text: `room ${room}`, ms: Math.round(r.ms), http: r.status, ok, intent: j._backendBadge || null, needs_confirm: false,
        actions: "", readings: 0, reply: String(j.recommendation || r.text || "").replace(/\s+/g, " ").slice(0, 160), time: new Date().toISOString() });
      console.log(`agentic   ${String(Math.round(r.ms)).padStart(6)} ms  ${ok ? "ok  " : "FAIL"} room ${room}: ${String(j.recommendation || r.text).slice(0, 80)}`);
      await sleep(2000);
    }
  }
  save();
})();

function save() {
  const q = (a, p) => { const s = [...a].sort((x, y) => x - y); return s.length ? s[Math.min(s.length - 1, Math.floor(p * (s.length - 1)))] : null; };
  const summary = {};
  for (const t of ["reading", "overview", "switch", "agentic"]) {
    const r = rows.filter(x => x.test === t); if (!r.length) continue;
    const ms = r.map(x => x.ms);
    summary[t] = { n: r.length, ok: r.filter(x => x.ok).length, median_s: +(q(ms, 0.5) / 1000).toFixed(2), p95_s: +(q(ms, 0.95) / 1000).toFixed(2),
      max_s: +(Math.max(...ms) / 1000).toFixed(2), ...(t === "switch" ? { done: r.filter(x => /:done/.test(x.actions)).length } : {}) };
  }
  const out = { measured_at: new Date().toISOString(), device: DEVICE, voice_url_host: new URL(VOICE).host, summary, rows };
  fs.writeFileSync(path.join(__dirname, "live_results.json"), JSON.stringify(out, null, 1));
  const cols = ["test", "text", "ms", "http", "ok", "intent", "needs_confirm", "actions", "readings", "reply", "time"];
  fs.writeFileSync(path.join(__dirname, "live_results.csv"), [cols.join(",")].concat(rows.map(r => cols.map(c => JSON.stringify(r[c] ?? "")).join(","))).join("\n"));
  console.log("\nSummary (seconds):"); console.log(JSON.stringify(summary, null, 1));
  console.log("\nSaved live_results.json and live_results.csv - send live_results.json for the paper.");
}
