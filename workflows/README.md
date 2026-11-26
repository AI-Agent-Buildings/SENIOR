# n8n workflows

Import each file in n8n with **Workflows → Import from file**, then select your own credentials in the nodes that
use them (Home Assistant, AERIS dashboard key, OpenAI, Google Gemini, Google Sheets, MQTT, MySQL). The exported files
contain only credential names and IDs, never their values.

| File | Role |
|---|---|
| `01_Regression.json` | Forecasting tool 1: Ridge regression (also logs each result to the MySQL table `AgentLogs`) |
| `02_LSTM.json` | Forecasting tool 2: LSTM (also logs to `AgentLogs`) |
| `03_Agentic_AI_v3.1.json` | Main analysis: adaptive anchor, L1–L4 anomaly checks, three bounded LLM agents, validators |
| `04_Equipment_Insights.json` | Equipment baselines and device anomalies |
| `05_Home_Assistant_Bridge.json` | Live states, switching, MQTT to the digital twin |
| `06_Voice_Assistant.json` | Voice commands (set `ACCESS_KEY` in *Parse Command* before use) |
| `07_Autonomous_Agent.json` | Autonomous agent (every 15 min); settings are in its *Agent Settings* node |

## earlier_versions/

| File | What it was |
|---|---|
| `Agentic_AI_Junior_Gemini.json` | Junior Project agentic workflow (three Gemini agents, no validation) |
| `AI_Energy_Agent_Oct2026.json` | First senior iteration: building snapshot every 10 min, Gemini agents behind a safety guard |
| `Unified_Agentic_Workflow_Oct2026_MySQL.json` | Second iteration: logs snapshots, forecasts, decisions (`agent_actions`) and recommendations to MySQL |
| `Create_Database_Tables.json`, `aeris_schema.sql` | Creates the MySQL tables used by the October iteration |

These iterations showed that calling an LLM on every cycle is costly and that safety rules must be deterministic,
which led to the final autonomous agent (no LLM inside; the forecasting workflows are its tools).
