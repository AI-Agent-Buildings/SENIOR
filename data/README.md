# Data

All times are Asia/Dubai (UTC+4). Rooms: 1 = kitchen, 2 = data lab, 3 = mailroom (the mailroom has no climate
sensor of its own; it uses the kitchen sensor's readings).

| File | Rows | Period | Used for |
|---|---|---|---|
| `sensor_data_google_sheet.csv` | 24,720 hourly rows | 1 Jan 2024 – 26 Oct 2026 | The Google Sheet the n8n workflows read ("Load Historical Dataset"). One column per room/device. |
| `combined_sensor_data_2024_2026.csv` | 26,304 hourly rows | 1 Jan 2024 – 31 Dec 2026 | Earlier combined version of the same sheet. |
| `AERIS_Sharjah_Indoor_Climate_2024-2026.csv` | 6,312 rows | 2024 – Sep 2026 | Long format (timestamp, room_id, temperature, humidity, data_source). |
| `anomaly_lab_demo_scenarios.json` | 7 scenarios | – | Simulated scenarios shown in the dashboard's Anomaly Lab (never written to the dataset or to devices). |

## Measured vs. synthetic – please read

The hourly sheets are **mostly synthetic**: they are interpolated and extended by simulation so the workflows always
have a continuous hourly history. Each row says what is real:

- `real_climate` = 1 marks measured temperature/humidity (3,695 of 24,720 rows in `sensor_data_google_sheet.csv`);
- `real_<device>` = 1 marks measured device values (lights, plugs, PC, occupancy).

The synthetic rows were used **only for reliability tests**, never for accuracy results. All accuracy results in the
report and the papers use measured data only:

- `evaluation/data/m5_native.json` – measured 2024 testbed data (11.4-hour means, Oulefki et al. 2024, CC BY 4.0);
- `evaluation/data/ha_hourly_climate.csv` – measured hourly Home Assistant climate data
  (kitchen 13 May 2025 – 4 Nov 2026, lab 13 May – 24 Jul 2025; 12,489 hours after removing stuck runs).
