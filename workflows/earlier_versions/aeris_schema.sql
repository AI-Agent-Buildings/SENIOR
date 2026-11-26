-- =====================================================================
--  AERIS — shared database for the Home Assistant data and the 3 models
--  Run once on the MySQL server used by your n8n "MySQL account" credential.
--  (Your existing AgentLogs table is not touched.)
-- =====================================================================

-- 1) Sensor history: one row per room every 10 minutes (room 0 = corridor / shared devices)
CREATE TABLE IF NOT EXISTS sensor_readings (
  id                    BIGINT AUTO_INCREMENT PRIMARY KEY,
  ts                    DATETIME     NOT NULL,          -- local time (Asia/Dubai)
  room_id               TINYINT      NOT NULL,          -- 1 Kitchen, 2 Lab, 3 Mailroom, 0 shared
  temperature           DECIMAL(5,2) NULL,
  humidity              DECIMAL(5,2) NULL,
  pressure              DECIMAL(7,2) NULL,
  climate_source        VARCHAR(8)   NULL,              -- own | proxy (borrowed from the Kitchen sensor) | none
  occupied              TINYINT      NULL,
  occupied_changed_min  INT          NULL,              -- minutes since presence last changed
  light_on              TINYINT      NULL,
  light_changed_min     INT          NULL,
  door_open             TINYINT      NULL,
  door_changed_min      INT          NULL,
  ac_on                 TINYINT      NULL,
  ac_setpoint           DECIMAL(4,1) NULL,
  tv_on                 TINYINT      NULL,
  p_coffee              DECIMAL(8,2) NULL,              -- appliance power in W
  p_microwave           DECIMAL(8,2) NULL,
  p_water               DECIMAL(8,2) NULL,
  p_fridge              DECIMAL(8,2) NULL,
  p_kettle              DECIMAL(8,2) NULL,
  p_printer             DECIMAL(8,2) NULL,
  total_power_w         DECIMAL(9,2) NULL,
  unavailable           VARCHAR(255) NULL,              -- entities that were offline
  source                VARCHAR(10)  NOT NULL DEFAULT 'live',   -- live | backfill
  UNIQUE KEY uq_room_ts (room_id, ts),
  KEY idx_ts (ts)
);

-- 2) Every prediction of every model (Regression, LSTM, Agentic AI) — scored later against the real reading
CREATE TABLE IF NOT EXISTS model_predictions (
  id                  BIGINT AUTO_INCREMENT PRIMARY KEY,
  made_at             DATETIME     NOT NULL,
  target_at           DATETIME     NOT NULL,
  room_id             TINYINT      NOT NULL,
  model               VARCHAR(10)  NOT NULL,            -- ridge | lstm | agentic
  temperature         DECIMAL(5,2) NULL,
  humidity            DECIMAL(5,2) NULL,
  temperature_status  VARCHAR(20)  NULL,
  humidity_status     VARCHAR(20)  NULL,
  method              VARCHAR(80)  NULL,
  chosen              TINYINT      NOT NULL DEFAULT 0,  -- 1 = the Model Selector followed this model
  source              VARCHAR(12)  NOT NULL DEFAULT 'schedule',
  KEY idx_score (model, room_id, target_at)
);

-- 3) What the Model Selector chose, and why
CREATE TABLE IF NOT EXISTS model_selection (
  id              BIGINT AUTO_INCREMENT PRIMARY KEY,
  ts              DATETIME     NOT NULL,
  target_at       DATETIME     NOT NULL,
  room_id         TINYINT      NOT NULL,
  chosen_model    VARCHAR(10)  NOT NULL,
  confidence      DECIMAL(4,2) NULL,
  reason          VARCHAR(500) NULL,
  decided_by      VARCHAR(60)  NULL,                    -- selector agent | rules
  ridge_temp      DECIMAL(5,2) NULL,
  lstm_temp       DECIMAL(5,2) NULL,
  agentic_temp    DECIMAL(5,2) NULL,
  final_temp      DECIMAL(5,2) NULL,
  final_hum       DECIMAL(5,2) NULL,
  recommendation  VARCHAR(1000) NULL,
  KEY idx_ts (ts)
);

-- 4) Anomalies found (rules + Anomaly Agent)
CREATE TABLE IF NOT EXISTS anomalies (
  id            BIGINT AUTO_INCREMENT PRIMARY KEY,
  ts            DATETIME     NOT NULL,
  room_id       TINYINT      NULL,
  severity      VARCHAR(10)  NULL,
  title         VARCHAR(250) NULL,
  likely_cause  VARCHAR(60)  NULL,
  explanation   VARCHAR(1000) NULL,
  check_first   VARCHAR(250) NULL,
  detected_by   VARCHAR(20)  NULL,
  KEY idx_ts (ts)
);

-- 5) Every device decision and what the Safety Guard did with it
CREATE TABLE IF NOT EXISTS agent_decisions (
  id             BIGINT AUTO_INCREMENT PRIMARY KEY,
  ts             DATETIME     NOT NULL,
  room_id        TINYINT      NULL,
  entity_id      VARCHAR(100) NULL,
  action         VARCHAR(30)  NULL,
  value          DECIMAL(5,1) NULL,
  reason         VARCHAR(500) NULL,
  confidence     DECIMAL(4,2) NULL,
  decided_by     VARCHAR(20)  NULL,                     -- agent | rules
  approved       TINYINT      NOT NULL DEFAULT 0,
  reject_reason  VARCHAR(250) NULL,
  status         VARCHAR(40)  NULL,                     -- executed | blocked | recommended …
  KEY idx_ts (ts)
);
