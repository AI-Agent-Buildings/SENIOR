// Fake Gemini (generateContent / streamGenerateContent) for fault-injection tests of the agentic workflow.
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
    if (req.url.startsWith("/mode")) { mode = JSON.parse(body).mode; stats.calls = 0; stats.byAgent = {}; return send(200, { mode }); }
    if (req.url.startsWith("/stats")) return send(200, stats);
    if (!/generateContent/i.test(req.url)) return send(404, { error: { message: "not found" } });
    let j = {}; try { j = JSON.parse(body); } catch (e) {}
    const sys = JSON.stringify(j.systemInstruction || "");
    const contents = j.contents || [];
    const user = contents.length ? contents[contents.length - 1].parts.map(p => p.text || "").join("\n") : "";
    const agent = /Forecast Agent/.test(sys) ? "forecast" : /Anomaly Detection Agent/.test(sys) ? "anomaly" : "decision";
    stats.calls++; stats.byAgent[agent] = (stats.byAgent[agent] || 0) + 1;
    if (mode === "fail503") return send(503, { error: { code: 503, message: "The model is overloaded. Please try again later.", status: "UNAVAILABLE" } });
    const text = mode === "invalid" ? "Sure! Based on the data the room will be comfortable." : reply(agent, user);
    const payload = { candidates: [{ content: { role: "model", parts: [{ text }] }, finishReason: "STOP", index: 0 }],
      usageMetadata: { promptTokenCount: Math.round((sys.length + user.length) / 4), candidatesTokenCount: Math.round(text.length / 4), totalTokenCount: Math.round((sys.length + user.length + text.length) / 4) } };
    if (/streamGenerateContent/.test(req.url)) {
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      res.end("data: " + JSON.stringify(payload) + "\n\n");
      return;
    }
    send(200, payload);
  });
}).listen(8126, () => console.log("mock llm + data on 8126"));
