// Fake OpenAI Chat Completions API (plain and streaming) for fault-injection tests of the agentic workflow.
// Extra mode for the evaluation script: "notemp" rejects a temperature parameter like reasoning models do.
// POST /mode {"mode": "ok" | "fail503" | "invalid" | "outofband"}; GET /stats.
// Also serves the test sheet at GET /data.json.
const http = require("http"), fs = require("fs");
let mode = "ok"; const stats = { calls: 0, byAgent: {} };
const DATA = process.argv[2] ? fs.readFileSync(process.argv[2]) : Buffer.from("[]");
function reply(agent, user) {
  if (agent === "forecast") {
    const m = user.match(/Temperature (-?[\d.]+)°C, humidity (-?[\d.]+)%/);
    const t = m ? +m[1] : 22, h = m ? +m[2] : 60;
    const dt = mode === "outofband" ? 10 : 0.1;
    return JSON.stringify({ temperature: +(t + dt).toFixed(1), humidity: +(h - 0.5).toFixed(1), confidence: "medium", reasoning: "Kept close to the anchor." });
  }
  if (agent === "anomaly") {
    const ts = (user.match(/temperature_status: (\w+ ?\w*)/) || [])[1] || "Normal";
    const hs = (user.match(/humidity_status: (\w+ ?\w*)/) || [])[1] || "Normal";
    const ids = [...user.matchAll(/id "([^"]+)"/g)].map(x => x[1]);
    return "```json\n" + JSON.stringify({ temperature_status: ts.trim(), humidity_status: hs.trim(), likely_cause: "seasonal outdoor humidity", summary: "Test summary.", confirmed_device_issues: ids }) + "\n```";
  }
  const t = user.match(/recommended_temperature = (null|[\d.]+), recommended_humidity = (null|[\d.]+)/);
  return JSON.stringify({ recommendation: "Keep the current settings and monitor the room.", recommended_temperature: t && t[1] !== "null" ? +t[1] : null, recommended_humidity: t && t[2] !== "null" ? +t[2] : null });
}
http.createServer((req, res) => {
  let body = ""; req.on("data", c => body += c);
  req.on("end", () => {
    const send = (code, obj, type = "application/json") => { res.writeHead(code, { "Content-Type": type }); res.end(typeof obj === "string" || Buffer.isBuffer(obj) ? obj : JSON.stringify(obj)); };
    if (req.url.startsWith("/data.json")) return send(200, DATA);
    if (req.url.startsWith("/mode")) { mode = JSON.parse(body).mode; stats.calls = 0; stats.byAgent = {}; stats.temps = []; return send(200, { mode }); }
    if (req.url.startsWith("/stats")) return send(200, stats);
    if (/\/models$/.test(req.url)) return send(200, { object: "list", data: [{ id: "gpt-5.6-luna", object: "model" }] });
    if (!/chat\/completions/.test(req.url)) return send(404, { error: { message: "not found: " + req.url } });
    if ((req.headers.authorization || "") !== "Bearer test-key") return send(401, { error: { message: "Incorrect API key provided", type: "invalid_request_error", code: "invalid_api_key" } });
    let j = {}; try { j = JSON.parse(body); } catch (e) {}
    const msgs = j.messages || [];
    const sys = msgs.filter(m => m.role === "system" || m.role === "developer").map(m => typeof m.content === "string" ? m.content : JSON.stringify(m.content)).join("\n");
    const um = msgs.filter(m => m.role === "user").pop();
    const user = um ? (typeof um.content === "string" ? um.content : (um.content || []).map(p => p.text || "").join("\n")) : "";
    const agent = /Forecast Agent/.test(sys) ? "forecast" : /Anomaly Detection Agent/.test(sys) ? "anomaly" : "decision";
    stats.calls++; stats.byAgent[agent] = (stats.byAgent[agent] || 0) + 1; (stats.temps = stats.temps || []).push(j.temperature === undefined ? null : j.temperature);
    if (mode === "fail503") return send(503, { error: { message: "The server is overloaded or not ready yet.", type: "server_error" } });
    if (mode === "notemp" && j.temperature !== undefined && j.temperature !== 1)
      return send(400, { error: { message: "Unsupported value: 'temperature' does not support 0.2 with this model. Only the default (1) value is supported.", type: "invalid_request_error", param: "temperature", code: "unsupported_value" } });
    const text = mode === "invalid" ? "Sure! Based on the data the room will be comfortable." : reply(agent, user);
    const pt = Math.round((sys.length + user.length) / 4), ct = Math.round(text.length / 4), rt = mode === "notemp" ? 300 : 0;
    const usage = { prompt_tokens: pt, completion_tokens: ct + rt, total_tokens: pt + ct + rt, completion_tokens_details: { reasoning_tokens: rt } };
    const id = "chatcmpl-test" + stats.calls, created = Math.floor(Date.now() / 1000);
    if (j.stream) {
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      const chunk = (delta, fin, u) => "data: " + JSON.stringify({ id, object: "chat.completion.chunk", created, model: j.model, choices: u ? [] : [{ index: 0, delta, finish_reason: fin }], ...(u ? { usage: u } : {}) }) + "\n\n";
      res.write(chunk({ role: "assistant", content: "" }, null));
      res.write(chunk({ content: text }, null));
      res.write(chunk({}, "stop"));
      if (j.stream_options && j.stream_options.include_usage) res.write(chunk(null, null, usage));
      return res.end("data: [DONE]\n\n");
    }
    send(200, { id, object: "chat.completion", created, model: j.model, choices: [{ index: 0, message: { role: "assistant", content: text }, finish_reason: "stop" }], usage });
  });
}).listen(+(process.argv[3] || 8126), () => console.log("mock openai + data on " + (process.argv[3] || 8126)));
