"""Repeated-request benchmark and fault injection for the agentic workflow running in a local n8n.
Usage: python3 bench.py <webhook_path> <mode> <n> <out.json>
mode is sent to the fake LLM: ok | fail503 | invalid | outofband"""
import json, sys, time, random, statistics, urllib.request, subprocess, os

path, mode, n, out = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
KEY = os.environ.get("AERIS_KEY", "")   # access key of the agentic webhook (X-AERIS-Key header)
def post(url, obj, timeout=300):
    h = {"Content-Type": "application/json", **({"X-AERIS-Key": KEY} if KEY and "/webhook/" in url else {})}
    r = op.open(urllib.request.Request(url, json.dumps(obj).encode(), h), timeout=timeout)
    return json.loads(r.read() or b"{}")
post("http://127.0.0.1:8126/mode", {"mode": mode})
rng = random.Random(42)
res = []
for i in range(n):
    # random target hour inside the sheet period (the data end is 2026-10-26)
    day = rng.randrange(0, 1000)
    t = time.strftime("%Y-%m-%dT%H:00", time.gmtime(time.mktime((2024, 1, 15, 0, 0, 0, 0, 0, 0)) + day * 86400 + rng.randrange(24) * 3600))
    room = rng.choice([1, 2, 3])
    t0 = time.perf_counter()
    try:
        j = post(f"http://127.0.0.1:5678/webhook/{path}", {"date": t, "room_id": room}); ok = True
    except Exception as e:
        j = {"error": str(e)}; ok = False
    dt = time.perf_counter() - t0
    valid = ok and isinstance(j.get("temperature"), (int, float)) and isinstance(j.get("humidity"), (int, float)) and bool(j.get("recommendation"))
    res.append({"i": i, "date": t, "room": room, "latency_s": dt, "http_ok": ok, "valid_response": valid,
                "temperature": j.get("temperature"), "humidity": j.get("humidity"), "baseline_t": j.get("baseline_temperature"),
                "baseline_h": j.get("baseline_humidity"), "t_status": j.get("temperature_status"), "h_status": j.get("humidity_status"),
                "reasoning": (j.get("reasoning") or "")[:160], "recommendation": (j.get("recommendation") or "")[:200], "error": j.get("error")})
stats = json.loads(op.open("http://127.0.0.1:8126/stats").read())
lat = [r["latency_s"] for r in res]
summary = {"path": path, "mode": mode, "n": n, "valid_rate": sum(r["valid_response"] for r in res) / n,
           "latency_median_s": statistics.median(lat), "latency_p95_s": sorted(lat)[max(0, int(0.95 * n) - 1)],
           "latency_mean_s": statistics.mean(lat), "latency_sd_s": statistics.pstdev(lat), "llm_calls": stats}
json.dump({"summary": summary, "runs": res}, open(out, "w"), indent=1)
print(json.dumps(summary))
