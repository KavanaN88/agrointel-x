-- STEP 2 (pgAdmin): run this on the "agriagent" database as the postgres (superuser) user.
-- It enables PostGIS and creates every table the application needs. Safe to run more than once.
-- PostGIS must be installed first (Stack Builder > Spatial Extensions > PostGIS, or use the Docker database).
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
-- =====================================================================
-- AgriAgent Cloud: PostgreSQL + PostGIS schema
-- Everything the application stores lives in these tables, including
-- NDVI rasters (bytea), so the platform needs no separate file storage.
-- Safe to run more than once.
-- =====================================================================
CREATE EXTENSION IF NOT EXISTS postgis;

-- ---------- accounts and sessions ----------
CREATE TABLE IF NOT EXISTS users (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  full_name          text        NOT NULL,
  email              text        NOT NULL,
  mobile             text        NOT NULL,
  password_hash      text        NOT NULL,                       -- Argon2id
  preferred_language text        NOT NULL DEFAULT 'en' CHECK (preferred_language IN ('en','kn')),
  role               text        NOT NULL DEFAULT 'farmer' CHECK (role IN ('farmer','researcher','admin')),
  address            text,
  is_active          boolean     NOT NULL DEFAULT true,
  created_at         timestamptz NOT NULL DEFAULT now(),
  last_login_at      timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS users_email_lower_uq ON users (lower(email));

CREATE TABLE IF NOT EXISTS refresh_tokens (               -- one row per login session
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id     uuid        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash  text        NOT NULL UNIQUE,                  -- SHA-256 of the opaque refresh token
  user_agent  text,
  ip_address  text,
  created_at  timestamptz NOT NULL DEFAULT now(),
  last_used_at timestamptz NOT NULL DEFAULT now(),
  expires_at  timestamptz NOT NULL,
  revoked_at  timestamptz
);
CREATE INDEX IF NOT EXISTS refresh_tokens_user_idx ON refresh_tokens (user_id);

CREATE TABLE IF NOT EXISTS password_resets (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id     uuid        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  code_hash   text        NOT NULL,
  expires_at  timestamptz NOT NULL,
  used_at     timestamptz,
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- ---------- farms ----------
CREATE TABLE IF NOT EXISTS farms (
  id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id               uuid        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name                  text        NOT NULL,
  boundary              geometry(Polygon, 4326) NOT NULL,
  area_ha               double precision NOT NULL,
  crop_type             text        NOT NULL,
  planting_date         date        NOT NULL,
  expected_harvest_date date,
  irrigation_type       text        NOT NULL DEFAULT 'rainfed',
  soil_ph               double precision,
  organic_carbon_pct    double precision,
  nitrogen_kg_ha        double precision,
  phosphorus_kg_ha      double precision,
  potassium_kg_ha       double precision,
  sand_pct              double precision,
  silt_pct              double precision,
  clay_pct              double precision,
  soil_moisture_pct     double precision,
  healthy_threshold     double precision NOT NULL DEFAULT 0.80,   -- share of expected NDVI
  moderate_threshold    double precision NOT NULL DEFAULT 0.55,
  monitoring_status     text        NOT NULL DEFAULT 'draft' CHECK (monitoring_status IN ('draft','active','paused')),
  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now(),
  last_monitored_at     timestamptz
);
CREATE INDEX IF NOT EXISTS farms_user_idx     ON farms (user_id);
CREATE INDEX IF NOT EXISTS farms_boundary_gix ON farms USING GIST (boundary);

-- ---------- weather (Open-Meteo) ----------
CREATE TABLE IF NOT EXISTS weather_daily (
  farm_id    uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  obs_date   date NOT NULL,
  rain_mm    double precision,
  tmax_c     double precision,
  tmin_c     double precision,
  source     text NOT NULL DEFAULT 'open-meteo',
  fetched_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (farm_id, obs_date)
);

-- ---------- satellite observations and results ----------
CREATE TABLE IF NOT EXISTS satellite_observations (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  farm_id           uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  source            text NOT NULL CHECK (source IN ('sentinel-2','synthetic')),
  scene_id          text NOT NULL,
  acquired_at       timestamptz NOT NULL,
  cloud_cover_scene double precision,          -- percent, from the STAC catalogue
  cloud_cover_farm  double precision,          -- fraction 0-1 over the farm, from SCL
  observable_frac   double precision,          -- fraction of the farm with valid pixels
  quality_score     double precision,          -- 0-1
  usable            boolean NOT NULL DEFAULT false,
  unusable_reason   text,
  ndvi_mean double precision, ndvi_min double precision, ndvi_max double precision, ndvi_std double precision,
  ndre_mean double precision, ndmi_mean double precision, evi_mean double precision,
  pct_healthy double precision, pct_moderate double precision, pct_stress double precision,
  area_healthy_ha double precision, area_moderate_ha double precision, area_stress_ha double precision,
  expected_ndvi     double precision,
  ndvi_png          bytea,                     -- colour-mapped NDVI overlay
  ndvi_bounds       jsonb,                     -- [[south, west], [north, east]]
  geotiff           bytea,                     -- clipped bands as returned by Sentinel Hub
  stress_mask       bytea,                     -- packed bits, used to measure persistence
  meta              jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (farm_id, scene_id)
);
CREATE INDEX IF NOT EXISTS obs_farm_time_idx ON satellite_observations (farm_id, acquired_at DESC);

CREATE TABLE IF NOT EXISTS crop_health_results (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  observation_id      uuid NOT NULL UNIQUE REFERENCES satellite_observations(id) ON DELETE CASCADE,
  farm_id             uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  previous_ndvi       double precision,
  current_ndvi        double precision NOT NULL,
  change_pct          double precision,
  deviation_from_expected double precision,
  health_status       text NOT NULL CHECK (health_status IN ('healthy','moderate','stress')),
  meaningful          boolean NOT NULL DEFAULT false,
  anomaly_state       text NOT NULL,
  severity            integer NOT NULL DEFAULT 0 CHECK (severity BETWEEN 0 AND 4),
  stress_probability  double precision NOT NULL,
  evidence_confidence double precision NOT NULL,
  factors             jsonb NOT NULL DEFAULT '{}'::jsonb,      -- possible contributing factors, percent
  explanation         jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS results_farm_idx ON crop_health_results (farm_id, created_at DESC);

-- one row per farm: lets the system alert on state changes, not on every run
CREATE TABLE IF NOT EXISTS anomaly_states (
  farm_id             uuid PRIMARY KEY REFERENCES farms(id) ON DELETE CASCADE,
  state               text NOT NULL DEFAULT 'NONE' CHECK (state IN ('NONE','NEW','ONGOING','WORSENING','IMPROVING','RESOLVED')),
  severity            integer NOT NULL DEFAULT 0,
  last_score          double precision NOT NULL DEFAULT 0,
  streak              integer NOT NULL DEFAULT 0,
  calm_count          integer NOT NULL DEFAULT 0,
  alert_sent          boolean NOT NULL DEFAULT false,
  last_alert_severity integer,
  last_alert_at       timestamptz,
  since               timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now()
);

-- ---------- alerts and notifications ----------
CREATE TABLE IF NOT EXISTS alerts (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id        uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  farm_id        uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  observation_id uuid REFERENCES satellite_observations(id) ON DELETE SET NULL,
  alert_type     text NOT NULL,          -- anomaly | improving | resolved | digest | ground_info | early_risk
  severity       integer NOT NULL CHECK (severity BETWEEN 0 AND 4),   -- 0 INFORMATIONAL .. 4 CRITICAL
  anomaly_state  text,
  title          jsonb NOT NULL,         -- {"en": "...", "kn": "..."}
  message        jsonb NOT NULL,
  details        jsonb NOT NULL DEFAULT '{}'::jsonb,
  is_read        boolean NOT NULL DEFAULT false,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS alerts_user_idx ON alerts (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS notification_preferences (
  user_id      uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  inapp        boolean NOT NULL DEFAULT true,
  email        boolean NOT NULL DEFAULT true,
  sms          boolean NOT NULL DEFAULT true,
  push         boolean NOT NULL DEFAULT true,
  min_severity integer NOT NULL DEFAULT 0 CHECK (min_severity BETWEEN 0 AND 3),
  quiet_start  time,
  quiet_end    time,
  frequency    text NOT NULL DEFAULT 'instant' CHECK (frequency IN ('instant','daily')),
  updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS notifications (            -- delivery log, one row per channel
  id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  alert_id  uuid NOT NULL REFERENCES alerts(id) ON DELETE CASCADE,
  user_id   uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  channel   text NOT NULL CHECK (channel IN ('inapp','email','sms','push')),
  language  text NOT NULL,
  status    text NOT NULL,                              -- sent | not_configured | skipped | failed
  detail    text,
  sent_at   timestamptz NOT NULL DEFAULT now()
);

-- ---------- agent, early risk, field information ----------
CREATE TABLE IF NOT EXISTS agent_runs (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  farm_id        uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  agent          text NOT NULL,                         -- observation_planning | monitoring
  trigger        text NOT NULL,                         -- manual | scheduler
  steps          jsonb NOT NULL DEFAULT '[]'::jsonb,
  decision       text,
  observation_id uuid REFERENCES satellite_observations(id) ON DELETE SET NULL,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS agent_runs_farm_idx ON agent_runs (farm_id, created_at DESC);

CREATE TABLE IF NOT EXISTS early_risk_assessments (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  farm_id    uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  inputs     jsonb NOT NULL,
  results    jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ground_reports (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  farm_id    uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  user_id    uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  answers    jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ground_farm_idx ON ground_reports (farm_id, created_at DESC);

-- ---------------------------------------------------------------------------------------------
-- AGROINTEL-X additions (all idempotent, safe to run on an existing database)
-- ---------------------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS anomaly_events (            -- history of every anomaly state change / alert decision
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  farm_id             uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  observation_id      uuid REFERENCES satellite_observations(id) ON DELETE SET NULL,
  from_state          text,
  to_state            text NOT NULL,
  severity            integer NOT NULL DEFAULT 0,
  stress_probability  double precision,
  evidence_confidence double precision,
  alert_kind          text,                              -- anomaly | escalation | ask_farmer | improving | resolved | NULL (suppressed)
  alert_id            uuid REFERENCES alerts(id) ON DELETE SET NULL,
  detail              jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS anomaly_events_farm_idx ON anomaly_events (farm_id, created_at DESC);

CREATE TABLE IF NOT EXISTS audit_logs (                -- security and data-change trail
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id    uuid REFERENCES users(id) ON DELETE SET NULL,
  event      text NOT NULL,                              -- register | login | login_failed | logout | password_changed | farm_created ...
  ip_address text,
  user_agent text,
  detail     jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_user_idx ON audit_logs (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS what_if_scenarios (         -- model-based scenarios (not forecasts)
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  farm_id     uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  label       text NOT NULL,
  assumptions jsonb NOT NULL,
  baseline    jsonb NOT NULL,
  scenario    jsonb NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS whatif_farm_idx ON what_if_scenarios (farm_id, created_at DESC);

-- ================= AGROINTEL-X agent layer (idempotent) =================
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'succeeded';
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS error text;
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS finished_at timestamptz;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS acknowledged_at timestamptz;

-- Durable task queue (PostgreSQL based; workers claim rows with FOR UPDATE SKIP LOCKED)
CREATE TABLE IF NOT EXISTS monitor_jobs (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  farm_id         uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  user_id         uuid REFERENCES users(id) ON DELETE SET NULL,
  mode            text NOT NULL DEFAULT 'live' CHECK (mode IN ('live','synthetic')),
  scenario        text,
  trigger         text NOT NULL DEFAULT 'manual',
  status          text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','succeeded','failed','dead')),
  attempts        int  NOT NULL DEFAULT 0,
  max_attempts    int  NOT NULL DEFAULT 3,
  run_after       timestamptz NOT NULL DEFAULT now(),
  locked_at       timestamptz,
  idempotency_key text UNIQUE,
  error           text,
  result          jsonb,
  run_id          uuid REFERENCES agent_runs(id) ON DELETE SET NULL,
  created_at      timestamptz NOT NULL DEFAULT now(),
  started_at      timestamptz,
  finished_at     timestamptz
);
CREATE INDEX IF NOT EXISTS monitor_jobs_queue_idx ON monitor_jobs (status, run_after);
CREATE INDEX IF NOT EXISTS monitor_jobs_farm_idx  ON monitor_jobs (farm_id, created_at DESC);

-- One row per agent action inside a workflow run (traceable decisions)
CREATE TABLE IF NOT EXISTS agent_events (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id      uuid REFERENCES agent_runs(id) ON DELETE CASCADE,
  farm_id     uuid REFERENCES farms(id) ON DELETE CASCADE,
  agent       text NOT NULL,
  event       text NOT NULL,
  status      text NOT NULL CHECK (status IN ('ok','warning','error','skipped','not_configured')),
  detail      jsonb NOT NULL DEFAULT '{}'::jsonb,
  duration_ms int,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS agent_events_run_idx  ON agent_events (run_id, created_at);
CREATE INDEX IF NOT EXISTS agent_events_farm_idx ON agent_events (farm_id, agent, created_at DESC);

-- Soil context with provenance (modelled SoilGrids values are labelled as modelled)
CREATE TABLE IF NOT EXISTS soil_profiles (
  farm_id    uuid PRIMARY KEY REFERENCES farms(id) ON DELETE CASCADE,
  source     text NOT NULL,
  properties jsonb NOT NULL DEFAULT '{}'::jsonb,
  status     text NOT NULL,
  detail     text,
  fetched_at timestamptz NOT NULL DEFAULT now()
);

-- Investigation: hypotheses with evidence for/against, uncertainty and the assessment status
CREATE TABLE IF NOT EXISTS investigations (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  farm_id             uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  observation_id      uuid NOT NULL UNIQUE REFERENCES satellite_observations(id) ON DELETE CASCADE,
  run_id              uuid REFERENCES agent_runs(id) ON DELETE SET NULL,
  assessment_status   text NOT NULL CHECK (assessment_status IN ('ASSESSED','INSUFFICIENT_EVIDENCE')),
  anomaly_state       text,
  severity            int,
  stress_likelihood   double precision,
  evidence_confidence double precision,
  limiting_factors    jsonb NOT NULL DEFAULT '[]'::jsonb,
  hypotheses          jsonb NOT NULL DEFAULT '[]'::jsonb,
  context             jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS investigations_farm_idx ON investigations (farm_id, created_at DESC);

CREATE TABLE IF NOT EXISTS recommendations (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  farm_id          uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  investigation_id uuid REFERENCES investigations(id) ON DELETE CASCADE,
  priority         int  NOT NULL,
  kind             text NOT NULL,                      -- inspect | verify | provide_info | monitor | irrigation_review
  action           jsonb NOT NULL,                     -- {en, kn}
  rationale        jsonb,
  needs_confirmation boolean NOT NULL DEFAULT true,    -- nothing is executed automatically
  created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS recommendations_farm_idx ON recommendations (farm_id, created_at DESC);

CREATE TABLE IF NOT EXISTS farmer_feedback (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  farm_id          uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  user_id          uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  investigation_id uuid REFERENCES investigations(id) ON DELETE SET NULL,
  hypothesis       text,
  verdict          text NOT NULL CHECK (verdict IN ('confirmed','not_observed','unsure')),
  note             text,
  created_at       timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------------------------
-- Platform pages: soil test results (with provenance) and recorded yields (idempotent)
-- ---------------------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS soil_tests (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  farm_id     uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  tested_on   date NOT NULL,
  source_type text NOT NULL CHECK (source_type IN ('laboratory','sensor','field_observation')),
  lab_name    text,
  ph                 double precision CHECK (ph BETWEEN 3 AND 10),
  organic_carbon_pct double precision CHECK (organic_carbon_pct BETWEEN 0 AND 100),
  nitrogen_kg_ha     double precision CHECK (nitrogen_kg_ha BETWEEN 0 AND 5000),
  phosphorus_kg_ha   double precision CHECK (phosphorus_kg_ha BETWEEN 0 AND 5000),
  potassium_kg_ha    double precision CHECK (potassium_kg_ha BETWEEN 0 AND 5000),
  sand_pct           double precision CHECK (sand_pct BETWEEN 0 AND 100),
  silt_pct           double precision CHECK (silt_pct BETWEEN 0 AND 100),
  clay_pct           double precision CHECK (clay_pct BETWEEN 0 AND 100),
  moisture_pct       double precision CHECK (moisture_pct BETWEEN 0 AND 100),
  soil_temp_c        double precision CHECK (soil_temp_c BETWEEN -20 AND 70),
  notes       text,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS soil_tests_farm_idx ON soil_tests (farm_id, tested_on DESC);

CREATE TABLE IF NOT EXISTS yield_records (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  farm_id       uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  user_id       uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  crop_type     text NOT NULL,
  season        text NOT NULL,
  harvest_date  date NOT NULL,
  area_ha       double precision NOT NULL CHECK (area_ha > 0 AND area_ha <= 5000),
  production_kg double precision NOT NULL CHECK (production_kg >= 0),
  notes         text,
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS yield_farm_idx ON yield_records (farm_id, harvest_date DESC);

-- AgriAgent AI chat history (per user; deleted with the user)
CREATE TABLE IF NOT EXISTS chat_conversations (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title       text NOT NULL DEFAULT 'New conversation' CHECK (char_length(title) <= 120),
  farm_id     uuid REFERENCES farms(id) ON DELETE SET NULL,
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS chat_conv_user_idx ON chat_conversations (user_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS chat_messages (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  conversation_id uuid NOT NULL REFERENCES chat_conversations(id) ON DELETE CASCADE,
  role            text NOT NULL CHECK (role IN ('user','assistant')),
  content         text NOT NULL CHECK (char_length(content) <= 6000),
  meta            jsonb NOT NULL DEFAULT '{}'::jsonb,
  feedback        smallint CHECK (feedback IN (-1,1)),
  created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS chat_msg_conv_idx ON chat_messages (conversation_id, created_at);

-- AI Assistant additions (additive). Raw photos and raw audio are NOT stored: only the analysis summary and a SHA-256 of a photo.
CREATE TABLE IF NOT EXISTS chat_attachments (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  message_id  uuid NOT NULL REFERENCES chat_messages(id) ON DELETE CASCADE,
  kind        text NOT NULL DEFAULT 'crop',
  mime        text NOT NULL,
  size_bytes  integer NOT NULL,
  sha256      text NOT NULL,
  analysis    jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS chat_att_msg_idx ON chat_attachments (message_id);
CREATE TABLE IF NOT EXISTS assistant_prefs (
  user_id        uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  speak_replies  boolean NOT NULL DEFAULT false,
  voice_name     text CHECK (voice_name IS NULL OR char_length(voice_name) <= 120),
  updated_at     timestamptz NOT NULL DEFAULT now()
);

-- ---------- cloud artifact storage (additive; bytea columns above remain for STORAGE_BACKEND=database) ----------
-- When artifacts live in S3 / local storage, only the object key is kept here and the bytea column stays NULL.
ALTER TABLE satellite_observations ADD COLUMN IF NOT EXISTS ndvi_png_key   text;
ALTER TABLE satellite_observations ADD COLUMN IF NOT EXISTS geotiff_key    text;
ALTER TABLE satellite_observations ADD COLUMN IF NOT EXISTS storage_backend text;   -- database | local | s3
ALTER TABLE satellite_observations ADD COLUMN IF NOT EXISTS artifact_bytes bigint;
CREATE INDEX IF NOT EXISTS obs_scene_idx ON satellite_observations (scene_id);

-- ---------------------------------------------------------------------------------------------
-- Soil colour & crop recommendation. Everything the feature produces is stored here, per user.
-- ---------------------------------------------------------------------------------------------
-- Versioned agronomic rule sets. The full rule set used for a recommendation is kept so old results stay explainable.
CREATE TABLE IF NOT EXISTS agronomic_rule_versions (
  version        text PRIMARY KEY,
  title          text NOT NULL,
  review_status  text NOT NULL,                   -- e.g. 'unreviewed_starter_dataset'
  rules          jsonb NOT NULL,
  sha256         text NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS soil_samples (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id          uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  farm_id          uuid REFERENCES farms(id) ON DELETE SET NULL,
  sample_date      date NOT NULL,
  location         jsonb,                          -- {lat, lng, label, source}
  notes            text,
  has_image        boolean NOT NULL DEFAULT false,
  image_mime       text,
  image_bytes      integer,
  image_width      integer,
  image_height     integer,
  image_sha256     text,
  storage_backend  text,                           -- database | local | s3
  image_key        text,                           -- object key when not stored in PostgreSQL
  detected_color   jsonb,                          -- category, swatch hex, rgb/hsv/lab, interpretation
  color_features   jsonb,                          -- clusters, brightness, saturation
  image_quality    jsonb,                          -- score, warnings, reliable flag
  analysis_method  text,
  analysis_version text,
  analysis_region  jsonb,                          -- crop rectangle used (fractions)
  created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS soil_samples_user_idx ON soil_samples (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS soil_samples_farm_idx ON soil_samples (farm_id);

CREATE TABLE IF NOT EXISTS soil_sample_images (  -- image bytes kept apart so list queries stay light
  sample_id  uuid PRIMARY KEY REFERENCES soil_samples(id) ON DELETE CASCADE,
  image      bytea,                -- NULL when the image lives in object storage (see soil_samples.image_key)
  thumbnail  bytea
);

CREATE TABLE IF NOT EXISTS soil_measurements (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  soil_sample_id   uuid NOT NULL REFERENCES soil_samples(id) ON DELETE CASCADE,
  property_name    text NOT NULL,
  property_value   double precision,               -- canonical value (NULL when text-valued or unknown)
  text_value       text,                           -- texture class, drainage class
  unit             text,                           -- canonical unit
  original_value   double precision,               -- as the user entered it
  original_unit    text,
  measurement_source text NOT NULL CHECK (measurement_source IN
                     ('lab_tested','sensor_measured','verified_dataset','user_entered','model_estimated','unknown')),
  measurement_date date,
  note             text,
  created_at       timestamptz NOT NULL DEFAULT now(),
  UNIQUE (soil_sample_id, property_name)
);

CREATE TABLE IF NOT EXISTS crop_recommendations (
  id                     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id                uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  soil_sample_id         uuid NOT NULL REFERENCES soil_samples(id) ON DELETE CASCADE,
  farm_id                uuid REFERENCES farms(id) ON DELETE SET NULL,
  season                 text,
  context                jsonb NOT NULL DEFAULT '{}'::jsonb,   -- irrigation, rainfall, temperature and where each came from
  recommendation_data    jsonb NOT NULL,                       -- ranked crops, factors, guidance, missing information
  agronomic_rule_version text NOT NULL REFERENCES agronomic_rule_versions(version),
  engine_version         text NOT NULL,
  created_at             timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS crop_reco_user_idx ON crop_recommendations (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS crop_reco_sample_idx ON crop_recommendations (soil_sample_id);

-- ---------- AI soil analysis (photo + laboratory report scanning). Additive: nothing above is changed or dropped. ----------
-- One row per upload that was analysed. The analysis JSON is exactly what the farmer was shown. Files are kept only when the
-- farmer asked for that (keep_file); otherwise only a hash is stored. Unconfirmed analyses are purged after SOIL_ANALYSIS_RETENTION_DAYS.
CREATE TABLE IF NOT EXISTS soil_analyses (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id          uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  farm_id          uuid REFERENCES farms(id) ON DELETE SET NULL,
  kind             text NOT NULL CHECK (kind IN ('image','report')),
  status           text NOT NULL DEFAULT 'analysed' CHECK (status IN ('analysed','confirmed','discarded')),
  file_mime        text,
  file_bytes       integer,
  file_sha256      text,
  file_pages       integer,
  storage_backend  text,                           -- database | local | s3 | NULL when the file was not kept
  file_key         text,
  file_data        bytea,                          -- only when kept and STORAGE_BACKEND=database
  analysis         jsonb NOT NULL,                 -- structured result shown to the farmer (values, sources, confidence, warnings)
  ocr_meta         jsonb,                          -- engine, engine version, page count, mean word confidence, text-layer vs OCR
  model_version    text,                           -- NULL: no ML model was used
  soil_sample_id   uuid REFERENCES soil_samples(id) ON DELETE SET NULL,
  soil_test_id     uuid REFERENCES soil_tests(id) ON DELETE SET NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  confirmed_at     timestamptz
);
CREATE INDEX IF NOT EXISTS soil_analyses_user_idx ON soil_analyses (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS soil_analyses_farm_idx ON soil_analyses (farm_id);

-- Every parameter: what was extracted, what the farmer changed it to, and what was finally saved.
CREATE TABLE IF NOT EXISTS soil_analysis_values (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  analysis_id        uuid NOT NULL REFERENCES soil_analyses(id) ON DELETE CASCADE,
  parameter          text NOT NULL,
  extracted_value    double precision,
  extracted_text     text,
  extracted_unit     text,
  extracted_raw      text,                          -- the OCR text the value came from
  source             text NOT NULL,                 -- laboratory_report | calibrated_sensor | validated_ml_prediction | preliminary_image_analysis | external_database | manual_entry | unknown
  method             text,                          -- e.g. Olsen, Walkley-Black
  confidence         double precision CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
  status             text NOT NULL,
  needs_review       boolean NOT NULL DEFAULT false,
  final_value        double precision,              -- value saved after farmer confirmation (canonical unit); NULL = unknown
  final_text         text,
  final_unit         text,
  farmer_corrected   boolean NOT NULL DEFAULT false,
  confirmed          boolean NOT NULL DEFAULT false,
  UNIQUE (analysis_id, parameter)
);

ALTER TABLE soil_tests ADD COLUMN IF NOT EXISTS ec_ds_m          double precision CHECK (ec_ds_m IS NULL OR ec_ds_m BETWEEN 0 AND 40);
ALTER TABLE soil_tests ADD COLUMN IF NOT EXISTS texture_class    text;
ALTER TABLE soil_tests ADD COLUMN IF NOT EXISTS drainage_class   text;
ALTER TABLE soil_tests ADD COLUMN IF NOT EXISTS provenance       jsonb;       -- per parameter: source, method, original value and unit
ALTER TABLE soil_tests ADD COLUMN IF NOT EXISTS analysis_id      uuid REFERENCES soil_analyses(id) ON DELETE SET NULL;
ALTER TABLE soil_tests ADD COLUMN IF NOT EXISTS sample_identifier text;      -- laboratory sample number
ALTER TABLE soil_tests ADD COLUMN IF NOT EXISTS sampling_date    date;

-- ---------- Farm Advisor upgrade: sensors, crop photos, alert de-duplication ----------
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS dedupe_key  text;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS resolved_at timestamptz;
CREATE INDEX IF NOT EXISTS alerts_dedupe_idx ON alerts (farm_id, dedupe_key) WHERE dedupe_key IS NOT NULL;

CREATE TABLE IF NOT EXISTS sensor_devices (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  farm_id      uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  name         text NOT NULL,
  token_hash   text NOT NULL UNIQUE,          -- SHA-256 of the device token; the token itself is shown once and never stored
  last_seen_at timestamptz,
  created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS sensor_devices_farm_idx ON sensor_devices (farm_id);

CREATE TABLE IF NOT EXISTS sensor_readings (
  id               bigserial PRIMARY KEY,
  device_id        uuid NOT NULL REFERENCES sensor_devices(id) ON DELETE CASCADE,
  farm_id          uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  recorded_at      timestamptz NOT NULL DEFAULT now(),
  soil_moisture_pct double precision,
  soil_temp_c      double precision,
  air_temp_c       double precision,
  humidity_pct     double precision,
  ph               double precision
);
CREATE INDEX IF NOT EXISTS sensor_readings_farm_idx ON sensor_readings (farm_id, recorded_at DESC);

CREATE TABLE IF NOT EXISTS crop_photo_checks (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  farm_id    uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  user_id    uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  indicators jsonb NOT NULL,
  note       text,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS crop_photo_farm_idx ON crop_photo_checks (farm_id, created_at DESC);

-- Farmer reports: workflow status (submitted -> under_review -> expert_response -> resolved)
ALTER TABLE ground_reports ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'submitted';

-- ---------- Soil Intelligence 2.0: soil observation history (photo scans and farmer field questions). Additive. ----------
-- One row per saved observation. `analysis` is exactly what the farmer was shown. The thumbnail is a small re-encoded JPEG (EXIF/GPS
-- removed); full photos are not kept here. model_version stays NULL: no trained model is used.
CREATE TABLE IF NOT EXISTS soil_observations (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id       uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  farm_id       uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  kind          text NOT NULL CHECK (kind IN ('photo','field_questions')),
  observed_on   date NOT NULL,
  sampling_spot text,
  notes         text,
  analysis      jsonb NOT NULL,
  quality_level text,
  model_version text,
  image_sha256  text,
  thumbnail     bytea,
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS soil_obs_farm_idx ON soil_observations (farm_id, observed_on DESC, created_at DESC);
CREATE INDEX IF NOT EXISTS soil_obs_user_idx ON soil_observations (user_id);

-- ---------- Harvest & Yield Intelligence: keep the unit the farmer typed (production_kg stays the normalised base). Additive. ----------
ALTER TABLE yield_records ADD COLUMN IF NOT EXISTS entered_quantity double precision CHECK (entered_quantity IS NULL OR entered_quantity > 0);
ALTER TABLE yield_records ADD COLUMN IF NOT EXISTS entered_unit text CHECK (entered_unit IS NULL OR entered_unit IN ('kg','quintal','tonne'));

-- ---------------------------------------------------------------------------------------------
-- Farm Intelligence: what the farmer did with each recommendation. Recommendations themselves are recomputed from current
-- evidence on every request; only the farmer's response is stored. "completed" is the farmer's own statement and is NOT verified.
CREATE TABLE IF NOT EXISTS farm_actions (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  farm_id       uuid NOT NULL REFERENCES farms(id) ON DELETE CASCADE,
  user_id       uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  action_key    text NOT NULL,                       -- e.g. crop_stress:2026-11-23, irrigation_check:2026-12-05
  code          text NOT NULL,
  title         jsonb NOT NULL,                      -- {en, kn} snapshot, so history stays readable after the condition changes
  status        text NOT NULL CHECK (status IN ('completed','snoozed','dismissed')),
  snoozed_until timestamptz,
  note          text,
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (farm_id, action_key)
);
CREATE INDEX IF NOT EXISTS farm_actions_farm_idx ON farm_actions (farm_id, updated_at DESC);

-- ---------- Cloud Control Center (local-first infrastructure; additive) ----------
-- Managed files (uploads and generated reports). Bytes live in the storage backend (local volume or S3/MinIO); only metadata is here.
CREATE TABLE IF NOT EXISTS cloud_files (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id        uuid REFERENCES users(id) ON DELETE SET NULL,
  farm_id        uuid REFERENCES farms(id) ON DELETE SET NULL,
  category       text NOT NULL CHECK (category IN ('farm_documents','farm_photos','crop_photos','satellite_imagery','soil_reports','weather_data',
                                                   'sensor_data','ai_reports','pdf_reports','agent_records','backups')),
  filename       text NOT NULL,
  storage_key    text NOT NULL UNIQUE,
  content_type   text NOT NULL,
  size_bytes     bigint NOT NULL CHECK (size_bytes >= 0),
  sha256         text NOT NULL,
  source         text NOT NULL DEFAULT 'upload' CHECK (source IN ('upload','generated')),
  status         text NOT NULL DEFAULT 'active' CHECK (status IN ('active','trashed')),
  trashed_at     timestamptz,
  integrity_ok   boolean,
  verified_at    timestamptz,
  meta           jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS cloud_files_user_idx  ON cloud_files (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS cloud_files_farm_idx  ON cloud_files (farm_id, created_at DESC);
CREATE INDEX IF NOT EXISTS cloud_files_sha_idx   ON cloud_files (sha256);
CREATE INDEX IF NOT EXISTS cloud_files_cat_idx   ON cloud_files (category, status);

-- Backup / restore history. Deliberately NO foreign keys and excluded from the backup dump, so a restore never erases this history.
CREATE TABLE IF NOT EXISTS cloud_backups (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  kind          text NOT NULL CHECK (kind IN ('database','files','full')),
  trigger       text NOT NULL DEFAULT 'manual' CHECK (trigger IN ('manual','scheduled','pre_restore')),
  status        text NOT NULL DEFAULT 'running' CHECK (status IN ('running','completed','failed')),
  filename      text,
  size_bytes    bigint,
  sha256        text,
  location      text,
  verified_at   timestamptz,
  verified_ok   boolean,
  error         text,
  log           jsonb NOT NULL DEFAULT '[]'::jsonb,
  created_by    uuid,
  created_at    timestamptz NOT NULL DEFAULT now(),
  finished_at   timestamptz
);
CREATE INDEX IF NOT EXISTS cloud_backups_idx ON cloud_backups (created_at DESC);
CREATE TABLE IF NOT EXISTS cloud_restores (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  backup_id     uuid,
  status        text NOT NULL DEFAULT 'running' CHECK (status IN ('running','completed','failed')),
  target        text,
  safety_backup uuid,
  log           jsonb NOT NULL DEFAULT '[]'::jsonb,
  error         text,
  started_by    uuid,
  started_at    timestamptz NOT NULL DEFAULT now(),
  finished_at   timestamptz
);
-- Infrastructure event history and real resource samples (also excluded from the dump)
CREATE TABLE IF NOT EXISTS cloud_events (
  id        bigserial PRIMARY KEY,
  ts        timestamptz NOT NULL DEFAULT now(),
  level     text NOT NULL DEFAULT 'info' CHECK (level IN ('info','warning','error')),
  source    text NOT NULL,
  message   text NOT NULL,
  detail    jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS cloud_events_ts_idx ON cloud_events (ts DESC);
CREATE TABLE IF NOT EXISTS cloud_metrics (
  ts              timestamptz PRIMARY KEY DEFAULT now(),
  cpu_pct         real, mem_pct real, disk_pct real,
  db_connections  int,  queue_depth int
);
CREATE TABLE IF NOT EXISTS cloud_heartbeats (          -- written by the worker / scheduler so the API can say whether they are really running
  service  text PRIMARY KEY,
  beat_at  timestamptz NOT NULL DEFAULT now(),
  info     jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE TABLE IF NOT EXISTS cloud_settings (
  key         text PRIMARY KEY,
  value       jsonb NOT NULL,
  updated_by  uuid,
  updated_at  timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE monitor_jobs DROP CONSTRAINT IF EXISTS monitor_jobs_status_check;
ALTER TABLE monitor_jobs ADD CONSTRAINT monitor_jobs_status_check CHECK (status IN ('queued','running','succeeded','failed','dead','cancelled'));
