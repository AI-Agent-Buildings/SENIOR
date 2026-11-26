# AERIS – revision package (reproducibility)

Everything needed to reproduce the numbers in the revised paper.

```
repro/
  workflows/Agentic_AI_v3.1.json        analytical agentic workflow described in the paper (import into n8n)
  workflows/Home_Assistant.json         real-time path: live HA states, light/TV switching, MQTT to the digital twin
  workflows/AERIS_Voice_Assistant.json  voice assistant: deterministic parser, allow-list, access key, occupancy confirmation
  data/m5_native.json      measured M5 data (Oulefki et al. 2024, CC BY 4.0, doi:10.5281/zenodo.12750891), 11.4 h means
  eval/                    Python evaluation (forecasting, LSTM, adaptive anchor, anomalies, energy, tables)
  llm_eval/                real-LLM evaluation (runs the workflow's own node code against the real LLM API)
  wf_v31/                  JS adaptive anchor, parity test vs. Python, fault-injection benchmark (mock_openai.js, bench.py)
```

## 1. Deterministic results (already in the paper)
Requires Python 3.11+ with numpy, pandas, matplotlib. Download the M5 dataset
(`git clone https://github.com/adel8641/Dataset-of-IoT-Based-Energy-and-Environmental-Parameters-in-a-Smart-Building-Infrastructure`)
and set the `M5` path in `eval/common.py`. Then:
```
cd eval
python3 forecast_eval.py      # 6 forecasters, rolling origin, test = 1 May - 20 Jun 2024
python3 lstm_eval.py          # LSTM, 5 seeds (NumPy, gradient-checked)
python3 adaptive_eval.py      # adaptive anchor
python3 anomaly_eval.py       # injected-fault benchmark, 30 replicates
python3 energy_eval.py        # metered energy, demand, comfort
python3 make_tables.py        # writes ../paper/tables/*.tex
```

### Hourly validation on real Home Assistant data
`data/ha_hourly_climate.csv` holds hourly means from Home Assistant's long-term statistics (kitchen sensor 13 May 2025 -
4 Nov 2026, lab sensor 13 May - 31 Jul 2025, UTC hour starts), exported read-only. Then:
```
cd eval
python3 hourly_eval.py prepare
node ../wf_v31/hourly_anchor.js out/hourly_items_kitchen.json out/hourly_tasks_kitchen.json out/hourly_anchor_kitchen.json
node ../wf_v31/hourly_anchor.js out/hourly_items_lab.json out/hourly_tasks_lab.json out/hourly_anchor_lab.json
python3 hourly_eval.py lstm      # deployed LSTM architecture, 5 seeds
python3 hourly_eval.py report    # out/hourly_metrics.csv; make_tables.py adds it to the robustness table
```
The anchor and its five candidates are computed by the workflow's own JavaScript, with the deployed settings.

## 2. Real-LLM numbers (Table VIII, latency, tokens, cost) – RUN THIS ONCE
These cells are red placeholders in the PDF until you run (Node.js 18+, no packages needed):
```
cd llm_eval
# Windows PowerShell:  $env:OPENAI_API_KEY="sk-..."      macOS/Linux:  export OPENAI_API_KEY=sk-...
node run_llm_eval.js --check                              # one test call: model, JSON, temperature, tokens
node run_llm_eval.js                                      # the full evaluation (resumable)
```
- Defaults: OpenAI `gpt-5.6-luna` via Chat Completions (`--model` to change; `--provider gemini` with GEMINI_API_KEY
  for Gemini), 3 repetitions, every test origin (--stride 1), horizons 11.4/22.8 h, 30 full 3-agent requests: about 1,400 calls (~2.5 h).
- Temperatures 0.2/0.2/0.3 as in the workflow; if the model rejects a temperature (reasoning models), the script
  continues with the model default and the paper text says so. Remove the temperature option in the n8n model nodes then.
- Overloaded / rate-limited calls are retried and, if they still fail, not saved; billing, key or model errors stop
  the run. Results go to `results-<model>.jsonl`; run the same command again to continue.
- When every case is done it writes `llm_eval/llm_results.tex`. Upload that file next to `main.tex` in Overleaf and
  recompile. Prices per model are in `summarise.js`; override with `AERIS_PRICE="input,output"` and `node summarise.js`.
- Test runs against a local stub (`--base http://127.0.0.1:...`) never write paper numbers.
- `--redo B` re-runs only the 30 full-pipeline cases (e.g. after a workflow change); the forecast cases are kept.
- `node check_explanations.js` checks every full-pipeline recommendation against the facts the agent received
  (numbers, devices, statuses, forbidden claims, length) and writes `explanations.json`.

## 4. Live measurement of the real-time path
`live_eval/measure_live.js` (Node.js 18+, no packages) times real requests through the deployed system:
live sensor readings and device switching through the voice webhook (n8n -> Home Assistant), and optionally the
deployed agentic workflow with the real LLM. Run it from any computer, ideally when the switched room is empty:
```
cd live_eval
node measure_live.js --voice https://<n8n>/webhook/voice --voice-key <voice key> --device "lab light" \
                     --agentic https://<n8n>/webhook/agenticAI --agentic-key <dashboard key>
```
It writes `live_results.json` / `.csv` (median, 95th percentile and success rate per test). The device is switched
on and off 10 times and left off; if someone is detected in the room, switching stops instead of asking to override.

## 3. Workflow v3.1
Import `workflows/Agentic_AI_v3.1.json` into n8n, select your Google Sheets and OpenAI credentials in the nodes, activate it.
Access key: the webhook node uses Header Auth. Create an n8n credential of type **Header Auth** named `AERIS dashboard key`
with Name `X-AERIS-Key` and a secret Value, and select it in the "Prediction API Webhook" node. The dashboard sends the
key (typed once on its login page); requests without it get HTTP 403 before any LLM call.
Changes vs. v3 (only the agentic workflow; Ridge/LSTM workflows untouched):
- Generate Prediction Prompt: adaptive anchor (online back-test of 5 forecasters) replaces the fixed baseline;
  the LLM band is 3 x the anchor's recent MAE.
- Generate Anomaly Prompt: room limits (L1, same values as the Ridge/LSTM workflows) override the comfort band, also
  for the latest reading; consecutive-reading rate test (L3) and a 30 h flatline / stuck-sensor test (L4).
- Parse Anomaly Output: the agent can mark, but no longer remove, rule-detected device issues.
- Generate Recommendation Prompt: targets stay inside the comfort band and the room limits (0.5 C / 3 % RH margin).
- All code nodes ignore sheet rows after the requested time (causal context), also for past-date requests.
- The three model nodes are OpenAI Chat Model nodes pinned to `gpt-5.6-luna` (Chat Completions API, 60 s timeout,
  1 retry, so an API outage falls back within seconds). Change the model there and in `--model` together.
  `wf_v31/to_openai.py` converts a Gemini version of the workflow.
`wf_v31/parity.js` shows the JS anchor and the Python evaluation agree on all 624 test cases.
