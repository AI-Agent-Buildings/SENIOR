# AERIS – Agentic AI for Real-Time Energy Efficiency in Smart Buildings

**Code decides, the LLM explains.** AERIS monitors three rooms of a university building (kitchen, data lab, mailroom)
live through Home Assistant, forecasts temperature and humidity, detects anomalies with deterministic checks, uses
LLM agents only to explain the results, and runs an autonomous agent that switches idle lights and plugs off within
strict safety rules.

Senior Design Project, Department of Computer Science, College of Computing and Informatics, University of Sharjah
(Fall 2026/2027).

| | |
|---|---|
| **Team** | Amina Aldarwish · Hanane El Tannir · Lilian Karrum |
| **Supervisors** | Prof. Fatih Kurugollu · Dr. Ayad Turky · Prof. Abbes Amira |
| **Mentor** | Dr. Ahcene Bounceur |
| **Publications** | IEEE DeSE 2026 (Selangor, Malaysia, 16–18 Dec 2026) · SEPS 2026 (University of Sharjah) |

## Repository structure

```
workflows/            the seven n8n workflows of the deployed system (import into n8n)
  earlier_versions/   junior Gemini workflow, October 2026 iterations (incl. MySQL logging and schema)
dashboard/            web dashboard (single HTML file): predictions, Anomaly Lab, equipment insights,
                      model insights, autonomous-agent panel
voice-app/            voice assistant web app (English / Arabic), hosted on GitHub Pages
data/                 hourly sensor sheets used by the workflows (see data/README.md)
code/                 adaptive anchor (the five forecasters and the back-test that picks one)
evaluation/           reproducibility package: Python evaluation, real-LLM evaluation, fault-injection
                      benchmark, live latency measurements (see evaluation/README.md)
docs/
  report/             final report (Word and PDF)
  papers/             IEEE DeSE 2026 paper (PDF + Overleaf source, response to reviewers), SEPS 2026 paper
  poster/             A0 poster (PDF + PowerPoint)
  presentations/      committee presentation, SEPS 2026 presentation
  setup/              setup guides for the autonomous agent and the voice assistant
  figures/            use-case diagrams, deployment view
  project-management/ Gantt chart, progress report
```

## The seven workflows

| # | File | Webhook | What it does |
|---|---|---|---|
| 1 | `01_Regression.json` | `/webhook/pred` | Ridge regression on Fourier time features; anomaly thresholds and recommendations |
| 2 | `02_LSTM.json` | `/webhook/LSTM` | LSTM trained in Python (TensorFlow/Keras), weights run in a JavaScript Code node |
| 3 | `03_Agentic_AI_v3.1.json` | `/webhook/agenticAI` | Adaptive anchor over five forecasters, layered anomaly checks L1–L4, three bounded LLM agents with validators and fallbacks |
| 4 | `04_Equipment_Insights.json` | `/webhook/equipment` | Usage baselines and anomalies for the metered devices |
| 5 | `05_Home_Assistant_Bridge.json` | `/webhook/homeassistant` | Live states from Home Assistant, light/plug switching, light states to the digital twin over MQTT |
| 6 | `06_Voice_Assistant.json` | `/webhook/voice` | Rule-based command parser (EN/AR), allow-list, occupancy confirmation; Gemini speech-to-text fallback |
| 7 | `07_Autonomous_Agent.json` | `/webhook/autonomous` + every 15 min | Observes, scores the forecasting workflows, picks a model per room and regime, switches idle devices off within guardrails, logs every decision |

## Setup (summary)

1. Self-host **n8n** (tested with 2.45.7) and import the files in `workflows/`.
2. Create these n8n credentials and select them in the nodes that ask for them:
   - **Home Assistant** (URL + long-lived access token)
   - **Header Auth** named *AERIS dashboard key* (header `X-AERIS-Key`) – the access key for the dashboard, the Agentic AI and the autonomous agent
   - **OpenAI** (Agentic AI agents), **Google Gemini** (speech-to-text), **Google Sheets** (history), **MQTT** (digital twin), **MySQL** (optional logging)
3. In `06_Voice_Assistant.json` set `ACCESS_KEY` in the *Parse Command* node (it ships as `CHANGE_ME_BEFORE_USE`).
4. Check the Home Assistant entity IDs in the settings nodes (*Agent Settings*, *Parse Command*) against your own installation.
5. Open `dashboard/index.html` and `voice-app/index.html` in a browser and enter the n8n URL and access key.

Detailed guides: `docs/setup/AUTONOMOUS_AGENT_SETUP.md`, `docs/setup/VOICE_ASSISTANT_SETUP.md`.

No API keys, tokens or passwords are stored in this repository; every secret lives in n8n credentials.

## Key results

| Result | Value |
|---|---|
| Adaptive anchor, worst-case excess error over the best model | 14 % (fixed models: 22–214 %) |
| Layered anomaly detector, F1 on injected faults | 0.64 (junior rule baseline: 0.49) |
| Valid JSON from the LLM (1,266 cases, gpt-5.6-luna) | 99.9 % |
| Change in forecast error from the bounded LLM adjustment | ≤ 0.02 °C |
| Explanations consistent with the facts | 30 / 30 (81 numbers checked) |
| Voice command to switched device (median / p95) | 2.3 s / 2.7 s |
| Full analytical request | ≈ 17 s (7.1 s workflow + 9.9 s LLM) |
| LLM cost | USD 1.30 per 1,000 requests (≈ AED 120 per year, hourly, three rooms) |

Details and the full evaluation are in `docs/report/AERIS_Final_Report.pdf` (Chapter 6).

## Data sources

The 2024 testbed measurements come from Oulefki, Amira, Kurugollu & Soudan (2024), *Dataset of IoT-based energy and
environmental parameters in a smart building infrastructure*, Data in Brief 56, 110769 (CC BY 4.0,
doi:10.5281/zenodo.12750891). The hourly Home Assistant climate data (May 2025 – Nov 2026) was exported read-only
from the building's Home Assistant. See `data/README.md` for what is measured and what is synthetic.
