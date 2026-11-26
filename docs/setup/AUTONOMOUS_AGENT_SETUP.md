# AERIS Autonomous Agent: setup

`AERIS_Autonomous_Agent.json` is a new n8n workflow. It runs alongside the Regression, LSTM, Agentic AI and Voice workflows and does not change any of them. It also leaves the Home Assistant configuration and the digital twin untouched: its only writes are the standard `turn_off` and `turn_on` service calls on the devices listed in its settings.

## What it does, every 15 minutes, with nobody in the loop

1. **Observe.** Reads every Home Assistant state, including the kitchen climate sensor (`sensor.lumi_lumi_sensor_ht_kitchen_temperature_2` / `_humidity_2`), the lab sensor if it is online, and the presence, motion, power and switch states.
2. **Score the models.** Checks the forecasts made one hour earlier against the reading actually measured, and keeps a rolling error for each model, room and type of reading.
3. **Forecast.** Once an hour, asks all three forecasting workflows for the next hour: `/webhook/pred` (Regression), `/webhook/LSTM` and `/webhook/agenticAI`.
4. **Choose the model.** For each room, and separately for temperature and humidity, the agent picks the model with the lowest recent error for the *kind of reading the room shows now*:
   - **steady**: the reading changed by less than 0.5 °C and 3 % RH in the last hour;
   - **changing**: it changed by more than that;
   - **near a limit**: it is within 1 °C or 5 % RH of the room limits.

   It falls back step by step: this room and this regime → this room, all readings → all rooms, this regime → default order. The default order (Agentic → Regression → LSTM) is used only until 6 forecasts have been checked. When two models score within 5 % of each other, the cheaper one wins. A model that keeps failing (for example, the LLM is down) is skipped until it answers again.
5. **Alert.** Logs an alert when the chosen forecast leaves the room limits, or when the chosen model flags an anomaly. It does not control the air conditioning.
6. **Act.**
   - **Lights** (kitchen, lab, mailroom) are switched off once the room has been empty for 30 min (kitchen) or 20 min (lab, mailroom).
   - **Corridor TV, coffee machine, microwave, kettle and printer** are switched off outside working hours, if the room is empty and the device is not in use (power below 50 W, or 30 W for the printer).
   - The **TV, coffee machine, printer and microwave** are switched back on at the start of the next working day, but only if the agent itself switched them off.

### Guardrails

- It never touches the fridge, the water dispenser or the air conditioning.
- A device someone has just switched on is left alone for at least 15 minutes.
- After switching a device, the agent waits 60 minutes before touching it again.
- No more than 4 actions per run, and 8 per device per day.
- If someone switches a device back on within 30 minutes of the agent switching it off, and the presence sensor does not see them, the agent treats it as a human override and leaves that device alone for 3 hours.
- If Home Assistant can't be reached, it does nothing.
- Every decision is recorded in the log shown on the dashboard.

## Install (about 5 minutes)

1. In n8n, go to **Workflows → Import from file** and choose `AERIS_Autonomous_Agent.json`.
2. Open the nodes **Get HA States** and **Switch Device (HA)** and select your existing **Home Assistant account** credential.
3. Open the nodes **Agent Control Webhook** and **Ask Forecast Models** and select the **AERIS dashboard key** credential. This is the same one the Agentic AI webhook uses, so the dashboard key works here too.
4. Open **Agent Settings** and check the following:
   - `WORK`: the default is Monday–Friday, 07:30–18:00. If the university runs a Monday–Thursday week, set `days: [1, 2, 3, 4]`. Add holidays as `"YYYY-MM-DD"`.
   - `DEVICES`: check that the entity IDs match Home Assistant (*Settings → Entities*). They are the same ones the Voice workflow uses.
   - `DEFAULT_MODE`: `"live"` acts immediately. Use `"dry_run"` if you want to watch its decisions for a day first.
5. Save and switch the workflow to **Active**. The schedule only runs while the workflow is active, and the agent's memory (scores, log) is kept only for active runs, not for manual test runs.
6. Use the updated `AERIS.html`. Log in with the dashboard access key; the new **Autonomous agent** section shows the chosen models, the error table, the devices and everything the agent did. It also has the **Live / Dry run / Off** switch, which works as a kill switch.

## Control without the dashboard

Send a `POST` to `https://n8n.srv1380314.hstgr.cloud/webhook/autonomous` with the header `X-AERIS-Key: <dashboard key>` and one of these bodies:

| Body | Effect |
|---|---|
| `{"action":"status"}` | Mode, readings, chosen models and errors, devices and log |
| `{"action":"set_mode","mode":"live"}` | Switch mode: `live`, `dry_run` or `off` |
| `{"action":"run"}` | Run one cycle now |
| `{"action":"reset_scores"}` | Forget model errors and start learning again |
| `{"action":"reset_all"}` | Clear all agent memory (scores, log, overrides) |

Deactivating the workflow in n8n stops the agent completely.

## Things to know

- **Cost.** With only the kitchen sensor live, the agent makes 24 Agentic AI requests a day (three LLM calls each). Set `MODELS.agentic.enabled: false` in Agent Settings to stop calling the LLM.
- **Database rows.** If the Regression or Agentic workflows write each prediction to MySQL, the agent's hourly requests will add rows there too.
- **Rooms without a sensor.** The mailroom has no climate sensor, so the agent forecasts only the kitchen and the lab (the lab only while its sensor is online). Device control works in all rooms.
- **Testing.** The agent was tested on a local n8n 2.45.4 with a simulated Home Assistant and simulated models over 3 days at the 15-minute cadence (288 runs). The test covered:
  - lights in empty rooms switched off;
  - a busy coffee machine left on until it finished;
  - the morning restore;
  - a human override;
  - an LLM outage;
  - Home Assistant going down;
  - dry-run and off modes.

  It never switched on anything it had not switched off itself, and never touched a protected device. The model accuracy in that test comes from synthetic data, so it is not a result to report.
- **The paper.** The paper describes the deployed analytical workflow as advisory. This agent is a separate add-on that acts on lights and plugs only. If you present it, describe it as an extension.
