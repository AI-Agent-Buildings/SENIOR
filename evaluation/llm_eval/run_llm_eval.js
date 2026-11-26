#!/usr/bin/env node
/* Real-LLM evaluation of the AERIS agentic workflow (v3.1), executed OUTSIDE n8n with the workflow's own node code.
 *
 *   OPENAI_API_KEY=... node run_llm_eval.js [--check] [--model gpt-5.6-luna]   (or GEMINI_API_KEY=... --provider gemini)
 *                                          [--temperature auto|off] [--reps 3] [--stride 4] [--horizons 1,2]
 *                                          [--full 30] [--rpm 8] [--base https://generativelanguage.googleapis.com]
 *
 * - Reads the node code from ../workflows/Agentic_AI_v3.1.json (Build Statistical Context, Generate Prediction Prompt, Parse
 *   Forecast Output, Generate Anomaly Prompt, Parse Anomaly Output, Generate Recommendation Prompt, Parse Decision Output).
 * - Data: measured M5 readings (../data/m5_native.json). Every case only sees readings at or before its forecast origin.
 * - Part A (accuracy): forecast agent only, every --stride-th test origin, horizons --horizons, --reps repetitions.
 * - Part B (pipeline): --full complete 3-agent requests for latency, JSON validity and token usage.
 * - Results are appended to results-<model>.jsonl (resumable: finished cases are skipped), then summarised into
 *   llm_results.json and ../../paper/llm_results.tex (macros used by the paper).
 */
const fs = require("fs"), path = require("path");
const arg = (k, d) => { const i = process.argv.indexOf("--" + k); return i > 0 ? process.argv[i + 1] : d; };
const PROVIDER = arg("provider", process.env.OPENAI_API_KEY ? "openai" : "gemini");      // openai | gemini
const MODEL = arg("model", PROVIDER === "openai" ? "gpt-5.6-luna" : "gemini-3.8-flash");
const REPS = +arg("reps", 3), STRIDE = +arg("stride", 1), FULL = +arg("full", 30);
const HORIZONS = arg("horizons", "1,2").split(",").map(Number), RPM = +arg("rpm", PROVIDER === "openai" ? 30 : 8);
const BASE = arg("base", PROVIDER === "openai" ? "https://api.openai.com/v1" : "https://generativelanguage.googleapis.com");
const KEY = (PROVIDER === "openai" ? process.env.OPENAI_API_KEY : process.env.GEMINI_API_KEY) || "";
const CHECK = process.argv.includes("--check");                     // one test call, nothing saved
const IS_STUB = /127\.0\.0\.1|localhost/.test(BASE);   // test runs against a local stub never write paper numbers
const TEMPS = { forecast: 0.2, anomaly: 0.2, decision: 0.3 };       // as configured in the workflow's model nodes
let SEND_TEMP = arg("temperature", "auto") !== "off";               // auto: dropped automatically if the model rejects it
const HERE = __dirname, OUTF = path.join(HERE, `results-${MODEL.replace(/[^\w.-]/g, "_")}.jsonl`);
if (!KEY && !IS_STUB) { console.error(`Set ${PROVIDER === "openai" ? "OPENAI_API_KEY" : "GEMINI_API_KEY"} first`); process.exit(1); }

// ---------- workflow code ----------
const WF = JSON.parse(fs.readFileSync(path.join(HERE, "..", "workflows", "Agentic_AI_v3.1.json"), "utf8"));
const code = (name) => WF.nodes.find(n => n.name === name).parameters.jsCode;
function runNode(name, ctx) {
  const items = ctx.items || [];
  const $input = { all: () => items, first: () => items[0], item: items[0] };
  const refs = ctx.refs || {};
  const $ = (n) => { const r = refs[n]; if (!r) throw new Error("no ref " + n); return { all: () => r, first: () => r[0], item: r[0] }; };
  const store = ctx.store || {};
  const fn = new Function("$input", "$", "$json", "$getWorkflowStaticData", code(name));
  const out = fn($input, $, items[0] ? items[0].json : {}, () => store);
  return Array.isArray(out) ? out : [out];
}

// ---------- data ----------
const DATA = JSON.parse(fs.readFileSync(path.join(HERE, "..", "data", "m5_native.json"), "utf8"));   // [{timestamp, room_id, temperature, humidity, is_holiday, is_ramadan, split}]
const byRoom = {}; for (const r of DATA) (byRoom[r.room_id] = byRoom[r.room_id] || []).push(r);
for (const k in byRoom) byRoom[k].sort((a, b) => new Date(a.timestamp) - new Date(b.timestamp));

// ---------- LLM ----------
class Fatal extends Error {}
let lastCall = 0;
function buildRequest(system, user, temperature) {
  if (PROVIDER === "openai") {
    const body = { model: MODEL, messages: [{ role: "system", content: system }, { role: "user", content: user }] };   // Chat Completions, as in the n8n OpenAI node
    if (SEND_TEMP) body.temperature = temperature;
    return { url: `${BASE}/chat/completions`, headers: { "Content-Type": "application/json", Authorization: `Bearer ${KEY}` }, body };
  }
  const body = { systemInstruction: { parts: [{ text: system }] }, contents: [{ role: "user", parts: [{ text: user }] }], generationConfig: SEND_TEMP ? { temperature } : {} };
  return { url: `${BASE}/v1beta/models/${MODEL}:generateContent${KEY ? "?key=" + KEY : ""}`, headers: { "Content-Type": "application/json" }, body };
}
function parseReply(j) {           // -> text + usage in one format {promptTokenCount, candidatesTokenCount, thoughtsTokenCount}
  if (PROVIDER === "openai") {
    const c = ((j.choices || [])[0] || {}).message || {};
    const u = j.usage || {}, reasoning = ((u.completion_tokens_details || {}).reasoning_tokens) || 0;
    return { text: typeof c.content === "string" ? c.content : "", usage: { promptTokenCount: u.prompt_tokens || 0, candidatesTokenCount: Math.max(0, (u.completion_tokens || 0) - reasoning), thoughtsTokenCount: reasoning } };
  }
  const parts = ((((j.candidates || [])[0] || {}).content || {}).parts || []).filter(p => !p.thought);
  return { text: parts.map(p => p.text || "").join(""), usage: j.usageMetadata || {} };
}
async function llm(system, user, temperature) {
  const wait = Math.max(0, lastCall + 60000 / RPM - Date.now()); if (wait) await new Promise(r => setTimeout(r, wait));
  lastCall = Date.now();
  const t0 = Date.now(), MAXA = 7;                              // patient: 1 call + 6 retries with back-off for overload/rate limits
  let last = "", tried = 0;
  for (let attempt = 1; attempt <= MAXA; attempt++) {
    let busy = false; tried = attempt;
    const rq = buildRequest(system, user, temperature);
    try {
      const r = await fetch(rq.url, { method: "POST", headers: rq.headers, body: JSON.stringify(rq.body), signal: AbortSignal.timeout(90000) });
      const j = await r.json().catch(() => ({}));
      if (r.ok) { const p = parseReply(j); return { ok: true, text: p.text, ms: Date.now() - t0, attempts: attempt, usage: p.usage, temperature: SEND_TEMP ? temperature : null }; }
      const msg = JSON.stringify(j.error || j);
      last = `${r.status} ${msg.slice(0, 200)}`;
      if (r.status === 400 && SEND_TEMP && /temperature/i.test(msg)) {      // reasoning models only accept their default temperature
        SEND_TEMP = false; console.log("This model does not accept a temperature setting - continuing with the model's default."); attempt--; continue;
      }
      if (/insufficient_quota|billing|credit|prepayment/i.test(msg) || [400, 401, 402, 403, 404].includes(r.status)) throw new Fatal(last);
      busy = r.status === 429 || r.status >= 500;
      if (!busy) break;
    } catch (e) { if (e instanceof Fatal) throw e; last = String(e).slice(0, 160); busy = true; }
    if (attempt < MAXA) await new Promise(r => setTimeout(r, Math.min(60000, 2000 * 2 ** (attempt - 1))));
  }
  return { ok: false, text: "", ms: Date.now() - t0, error: last, usage: {}, attempts: tried, unavailable: /^(429|5\d\d)|TimeoutError|fetch failed/.test(last) };
}
const isJson = (t) => { if (!t) return false; let s = t.trim().replace(/^```(?:json)?\s*/i, "").replace(/\s*```$/i, ""); try { JSON.parse(s); return true; } catch (_) { const a = s.indexOf("{"), b = s.lastIndexOf("}"); try { return a >= 0 && JSON.parse(s.slice(a, b + 1)) && true; } catch (__) { return false; } } };

// ---------- one request through the workflow logic ----------
async function request(room, originIdx, h, full) {
  const series = byRoom[room], target = series[originIdx + h], origin = series[originIdx];
  const asOf = new Date(origin.timestamp);
  const items = DATA.filter(r => new Date(r.timestamp) <= asOf && r.temperature != null && r.humidity != null).map(r => ({ json: r }));
  const T = {}; let t0 = Date.now();
  const ctx = runNode("Build Statistical Context", { items });
  const pred = runNode("Generate Prediction Prompt", { items: [{ json: { date: target.timestamp, room_id: room, model: ctx[0].json.model } }],
                                                      refs: { "Load Historical Dataset": items } });
  T.prepare_ms = Date.now() - t0;
  const r1 = await llm(pred[0].json.llm_input.system, pred[0].json.llm_input.user, TEMPS.forecast);
  t0 = Date.now();
  const pf = runNode("Parse Forecast Output", { items: [{ json: r1.ok ? { output: r1.text } : { error: { message: r1.error } } }], refs: { "Generate Prediction Prompt": pred } });
  const rec = { room, origin: origin.timestamp, target: target.timestamp, h, actual_t: target.temperature, actual_h: target.humidity,
    anchor_t: pred[0].json._context.baseline.temperature, anchor_h: pred[0].json._context.baseline.humidity,
    anchor_model_t: (pred[0].json._context.anchor || {}).temperature?.model, anchor_model_h: (pred[0].json._context.anchor || {}).humidity?.model,
    guard_t: pred[0].json._context.baseline.guard.temperature, guard_h: pred[0].json._context.baseline.guard.humidity,
    llm_t: pf[0].json.prediction.temperature, llm_h: pf[0].json.prediction.humidity, source: pf[0].json.prediction.source,
    clipped: /guard band/.test(pf[0].json.prediction.forecast_note || ""), f_ok: r1.ok, f_json: isJson(r1.text), f_ms: r1.ms, f_attempts: r1.attempts,
    f_usage: r1.usage, f_error: r1.error || null };
  if (full) {
    const an = runNode("Generate Anomaly Prompt", { items: pf, refs: { "Load Historical Dataset": items, "Build Statistical Context": ctx } });
    const r2 = await llm(an[0].json.anomaly_input.system, an[0].json.anomaly_input.user, TEMPS.anomaly);
    const pa = runNode("Parse Anomaly Output", { items: [{ json: { output: r2.text } }], refs: { "Generate Anomaly Prompt": an } });
    const gr = runNode("Generate Recommendation Prompt", { items: pa });
    const r3 = await llm(gr[0].json.decision_system, gr[0].json.chatInput, TEMPS.decision);
    const pd = runNode("Parse Decision Output", { items: [{ json: { output: r3.text } }], refs: { "Generate Recommendation Prompt": gr } });
    T.post_ms = Date.now() - t0 - r2.ms - r3.ms;
    rec._r2 = r2; rec._r3 = r3;
    Object.assign(rec, { a_ok: r2.ok, a_json: isJson(r2.text), a_ms: r2.ms, a_usage: r2.usage, d_ok: r3.ok, d_json: isJson(r3.text), d_ms: r3.ms, d_usage: r3.usage,
      t_status: pd[0].json.prediction.temperature_status, h_status: pd[0].json.prediction.humidity_status,
      rec_T: pd[0].json.prediction.recommended_temperature, plan_T: gr[0].json.prediction.target_temperature,
      recommendation: pd[0].json.prediction.recommendation });
  }
  const un = [r1, rec._r2, rec._r3].find(x => x && x.unavailable); delete rec._r2; delete rec._r3;
  if (un) rec._unavailable = un.error || true;
  rec.prepare_ms = T.prepare_ms; rec.post_ms = T.post_ms || null;
  return rec;
}

// ---------- plan ----------
function plan() {
  const cases = [];
  for (const room of [2, 1]) {                                        // lab, kitchen (= mailroom sensor)
    const s = byRoom[room]; let k = 0;
    for (let i = 0; i < s.length; i++) {
      if (s[i].split !== "test") continue;
      for (const h of HORIZONS) {
        const j = i + h; if (j >= s.length || s[j].split !== "test" || s[j].temperature == null || s[j].humidity == null) continue;
        if (k % STRIDE === 0) for (let rep = 0; rep < REPS; rep++) cases.push({ part: "A", room, i, h, rep });
      }
      k++;
    }
  }
  const s = byRoom[2]; const test = s.map((r, i) => [r, i]).filter(([r]) => r.split === "test");
  for (let q = 0; q < FULL; q++) { const [, i] = test[Math.floor(q * (test.length - 2) / FULL)]; cases.push({ part: "B", room: q % 2 ? 1 : 2, i, h: 1, rep: 0 }); }
  return cases;
}
const keyOf = (c) => `${c.part}|${c.room}|${c.i}|${c.h}|${c.rep}`;

(async () => {
  const redo = arg("redo", "");                                     // --redo B: run the 30 full-pipeline cases again (e.g. after a workflow fix)
  if (redo && fs.existsSync(OUTF)) {
    const keep = fs.readFileSync(OUTF, "utf8").split("\n").filter(l => l.trim() && !redo.split(",").includes(JSON.parse(l).part));
    fs.copyFileSync(OUTF, OUTF + ".bak"); fs.writeFileSync(OUTF, keep.map(l => l + "\n").join(""));
    console.log(`Removed the saved part ${redo} cases (backup: ${path.basename(OUTF)}.bak); they will be run again.`);
  }
  const done = new Set(); if (fs.existsSync(OUTF)) for (const l of fs.readFileSync(OUTF, "utf8").split("\n")) if (l.trim()) done.add(JSON.parse(l).key);
  if (CHECK) {                                                       // quick test: one forecast call, nothing saved
    const c = plan()[0];
    try {
      const r = await request(c.room, c.i, c.h, false);
      if (r._unavailable) { console.log(`CHECK: the API is busy or rate-limited right now (${r._unavailable}). Try again in a few minutes.`); return; }
      console.log(`CHECK OK - ${PROVIDER} ${MODEL} answered in ${(r.f_ms / 1000).toFixed(1)} s, valid JSON: ${r.f_json ? "yes" : "NO"}, used by the workflow: ${r.source === "llm" ? "yes" : "NO"}`);
      console.log(`  tokens: input ${r.f_usage.promptTokenCount}, answer ${r.f_usage.candidatesTokenCount}, reasoning ${r.f_usage.thoughtsTokenCount || 0}`);
      console.log(`  temperature: ${SEND_TEMP ? "accepted (keep 0.2 / 0.2 / 0.3 in n8n)" : "NOT accepted by this model (remove it in the three n8n model nodes)"}`);
      console.log(`  forecast: ${r.llm_t} C / ${r.llm_h} % (anchor ${r.anchor_t} / ${r.anchor_h})`);
      console.log(`Now run the full evaluation: node run_llm_eval.js --model ${MODEL}`);
    } catch (e) { console.log(`CHECK FAILED: ${e.message}`); }
    return;
  }
  const cases = plan().filter(c => !done.has(keyOf(c)));
  console.log(`${PROVIDER} model ${MODEL}; ${cases.length} cases to run (${done.size} already done)`);
  let busyRun = 0;
  for (const [n, c] of cases.entries()) {
    try {
      const r = await request(c.room, c.i, c.h, c.part === "B");
      if (r._unavailable) {
        busyRun++; console.log(`Gemini unavailable (${r.f_error || r._unavailable}) - case not saved, it will be retried on the next run`);
        if (busyRun >= 3) { console.log("Gemini is overloaded or the free limit is reached. Stopping - run the same command again later; finished cases are kept."); break; }
        continue;
      }
      busyRun = 0;
      fs.appendFileSync(OUTF, JSON.stringify({ key: keyOf(c), part: c.part, rep: c.rep, provider: PROVIDER, model: MODEL, stub: IS_STUB, temperature_sent: SEND_TEMP, ...r }) + "\n");
      if (n % 10 === 0) console.log(`${n + 1}/${cases.length} ${c.part} room ${c.room} h=${c.h} source=${r.source} ${r.f_ms} ms`);
    } catch (e) {
      if (e instanceof Fatal) { console.log(`STOPPED - the API refused the request: ${e.message}\nNothing was saved for this case. Fix the key, billing or model name and run the same command again.`); return; }
      console.error("case failed", keyOf(c), e.message);
    }
  }
  const saved = new Set(); if (fs.existsSync(OUTF)) for (const l of fs.readFileSync(OUTF, "utf8").split("\n")) if (l.trim()) saved.add(JSON.parse(l).key);
  const left = plan().filter(c => !saved.has(keyOf(c))).length;
  if (left) { console.log(`${saved.size} cases done, ${left} still to run. Run the same command again later (finished cases are kept); llm_results.tex is written when all are done.`); return; }
  process.env.AERIS_STUB = IS_STUB ? "1" : ""; process.env.AERIS_RESULTS = OUTF;
  require("./summarise.js");
})();
