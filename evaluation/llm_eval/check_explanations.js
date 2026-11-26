#!/usr/bin/env node
/* Automatic faithfulness check of the Recommendation agent's texts (Part B of run_llm_eval.js).
 *
 *   node check_explanations.js [results-<model>.jsonl]
 *
 * The facts each agent received are deterministic, so they are rebuilt here with the workflow's own node code
 * (../workflows/Agentic_AI_v3.1.json) from the saved forecast values. Each recommendation is then checked for
 *   - numbers that do not occur in the facts (dates and clock times excluded),
 *   - devices that the facts do not mention,
 *   - consistency with the computed statuses (normal vs. anomaly, the right corrective action),
 *   - claims the prompt forbids (kWh/AED savings, actions said to be performed),
 *   - length (at most three sentences) and setpoint = planned target.
 * Writes explanations.json and prints a summary.
 */
const fs = require("fs"), path = require("path");
const HERE = __dirname;
const RES = process.argv[2] || fs.readdirSync(HERE).filter(f => /^results-.*\.jsonl$/.test(f)).map(f => path.join(HERE, f))
  .sort((a, b) => fs.statSync(b).mtimeMs - fs.statSync(a).mtimeMs)[0];
const WF = JSON.parse(fs.readFileSync(path.join(HERE, "..", "workflows", "Agentic_AI_v3.1.json"), "utf8"));
const code = (name) => WF.nodes.find(n => n.name === name).parameters.jsCode;
function runNode(name, ctx) {
  const items = ctx.items || [], refs = ctx.refs || {};
  const $input = { all: () => items, first: () => items[0], item: items[0] };
  const $ = (n) => { const r = refs[n]; if (!r) throw new Error("no ref " + n); return { all: () => r, first: () => r[0], item: r[0] }; };
  const out = new Function("$input", "$", "$json", "$getWorkflowStaticData", code(name))($input, $, items[0] ? items[0].json : {}, () => ({}));
  return Array.isArray(out) ? out : [out];
}
const DATA = JSON.parse(fs.readFileSync(path.join(HERE, "..", "data", "m5_native.json"), "utf8"));

function facts(r) {
  const asOf = new Date(r.origin);
  const items = DATA.filter(x => new Date(x.timestamp) <= asOf && x.temperature != null && x.humidity != null).map(x => ({ json: x }));
  const ctx = runNode("Build Statistical Context", { items });
  const pred = runNode("Generate Prediction Prompt", { items: [{ json: { date: r.target, room_id: r.room, model: ctx[0].json.model } }], refs: { "Load Historical Dataset": items } });
  const pf = runNode("Parse Forecast Output", { items: [{ json: { output: JSON.stringify({ temperature: r.llm_t, humidity: r.llm_h, confidence: "medium", reasoning: "-" }) } }], refs: { "Generate Prediction Prompt": pred } });
  const an = runNode("Generate Anomaly Prompt", { items: pf, refs: { "Load Historical Dataset": items, "Build Statistical Context": ctx } });
  const pa = runNode("Parse Anomaly Output", { items: [{ json: { output: "" } }], refs: { "Generate Anomaly Prompt": an } });
  const gr = runNode("Generate Recommendation Prompt", { items: pa });
  return { text: gr[0].json.chatInput, p: gr[0].json.prediction };
}

const nums = (s) => (s.replace(/\d{4}-\d{2}-\d{2}/g, " ").replace(/\b\d{1,2}:\d{2}\b/g, " ").match(/(?<![\d.])-?\d+(?:\.\d+)?/g) || []).map(Number);
const DEVICES = { printer: /printer/i, kettle: /kettle/i, microwave: /microwave/i, "coffee machine": /coffee/i, TV: /\bTV\b|television/i,
  light: /\blights?\b/i, "lab PC": /\bPC\b|desktop|computer/i, fridge: /fridge|refrigerator/i, "water dispenser": /dispenser/i };
const FORBIDDEN = /\bkWh\b|\bAED\b|\bsaving|\bsaved\b|(?:has|have|was|were) (?:been )?(?:switched|turned) (?:off|on)/i;

const rows = fs.readFileSync(RES, "utf8").split("\n").filter(Boolean).map(JSON.parse).filter(r => r.part === "B" && r.recommendation);
const out = [];
for (const r of rows) {
  const f = facts(r), rec = r.recommendation;
  const factNums = nums(f.text);
  const bad = nums(rec).filter(x => !factNums.some(y => Math.abs(x - y) <= 0.051 || Math.abs(Math.round(y) - x) < 1e-9));
  const devs = Object.entries(DEVICES).filter(([, re]) => re.test(rec) && !re.test(f.text)).map(([d]) => d);
  const normal = f.p.conditions_normal;
  const statusOk = (normal ? !/anomal|too (?:hot|cold|humid)|over-?cool/i.test(rec) || /normal/i.test(rec) : true)
    && (r.h_status !== "High Anomaly" || /humid/i.test(rec) && /dry|dehumid|ventilat/i.test(rec))
    && (r.t_status !== "High Anomaly" || /lower|reduce|setpoint/i.test(rec))
    && (r.t_status !== "Low Anomaly" || /raise|increase|less cooling|setpoint/i.test(rec));
  const sentences = rec.split(/(?<=[.!?])\s+(?=[A-Z])/).filter(s => s.trim()).length;
  const statusesMatch = f.p.temperature_status === r.t_status && f.p.humidity_status === r.h_status;
  out.push({ key: r.key, room: r.room, statusesMatch, unsupportedNumbers: bad, unsupportedDevices: devs, statusOk,
    forbidden: FORBIDDEN.test(rec), sentences, setpointOk: r.rec_T === r.plan_T, recommendation: rec });
}
const n = out.length, share = (fn) => out.filter(fn).length;
const summary = {
  cases: n, facts_rebuilt_ok: share(o => o.statusesMatch),
  numbers_checked: out.reduce((s, o) => s + nums(o.recommendation).length, 0),
  numbers_unsupported: out.reduce((s, o) => s + o.unsupportedNumbers.length, 0),
  texts_all_numbers_supported: share(o => !o.unsupportedNumbers.length),
  texts_no_invented_device: share(o => !o.unsupportedDevices.length),
  texts_status_consistent: share(o => o.statusOk), texts_no_forbidden_claim: share(o => !o.forbidden),
  texts_max_three_sentences: share(o => o.sentences <= 3), setpoint_equals_plan: share(o => o.setpointOk),
  texts_pass_all: share(o => o.statusesMatch && !o.unsupportedNumbers.length && !o.unsupportedDevices.length && o.statusOk && !o.forbidden && o.sentences <= 3 && o.setpointOk),
};
fs.writeFileSync(path.join(HERE, "explanations.json"), JSON.stringify({ summary, cases: out }, null, 1));
console.log(JSON.stringify(summary, null, 1));
for (const o of out) if (o.unsupportedNumbers.length || o.unsupportedDevices.length || !o.statusOk || o.forbidden || o.sentences > 3)
  console.log(`- ${o.key}: numbers ${JSON.stringify(o.unsupportedNumbers)} devices ${JSON.stringify(o.unsupportedDevices)} status ${o.statusOk} forbidden ${o.forbidden} sentences ${o.sentences}\n  ${o.recommendation}`);
