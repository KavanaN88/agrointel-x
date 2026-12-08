# AGROINTEL-X (AgriAgent Cloud) — Satellite Crop Health Monitoring

AI-assisted crop health monitoring and farmer advisory platform. Mini project, Dept. of CSE, SVCE (2026-2027).

## Technology used
| Layer | Tools |
|---|---|
| Back end | Python 3.12, FastAPI, Uvicorn, psycopg 3, Pydantic, Argon2 (argon2-cffi), PyJWT, httpx |
| Image and geo | NumPy, rasterio, Shapely, OpenCV, Pillow, pytesseract (OCR), pypdf, pypdfium2, ReportLab (PDF report) |
| Database | PostgreSQL 16 + PostGIS (48 tables); the job queue is a PostgreSQL table, no Redis |
| Front end | React 18, TypeScript, Vite, React Router, Leaflet / react-leaflet (maps), Three.js (3D field view) |
| Data sources | Open-Meteo (weather), Sentinel-2 via Copernicus Data Space or Earth Search (live mode, not tested), ISRIC SoilGrids (soil) |
| AI | Rule-based by default; optional LLM provider (Gemini or Anthropic) when a key is set |
| Run and deploy | Docker Compose (db, api, worker, Nginx front end, optional MinIO), Terraform for AWS (written, never applied) |
| Tests | pytest (289 tests) |

Everything is stored in PostgreSQL: farmer accounts, sessions, farm boundaries (PostGIS polygons), weather,
satellite observations (NDVI images and GeoTIFFs as `bytea`), crop-health results, alerts, delivery logs,
agent runs, early-risk assessments and ground reports.

## What is in the project
| Area | What it does | More |
|---|---|---|
| Farms, maps, satellite monitoring | PostGIS boundaries, NDVI/NDRE/NDMI/EVI, stress detection, alerts (EN/ಕನ್ನಡ) | this file |
| Farm Advisor, Weather, Crop Health, Yield, Soil | Advice, forecast + weather alerts, crop photo check, yield estimate, soil analysis | `ADVISOR.md`, `YIELD_2.md`, `SOIL_2.md`, `SOIL_AI.md`, `INTEL_2.md` |
| AI Assistant | Chat/voice assistant; rule-based unless an LLM key is set | `ASSISTANT_AI.md` |
| **Cloud Control Center** (Manage → Cloud) | Storage Explorer, jobs, backup & restore, monitoring, AI pipeline, farm data explorer, integrations, database overview, security & audit, settings | `CLOUD_CENTER.md` |
| Docker local stack | db, api, worker, frontend (+ optional MinIO), healthchecks, persistent volumes | `docker-compose.yml`, `.env.example` |
| AWS (optional, not deployed) | Terraform written, never applied | `DEPLOY.md`, `infra/terraform/` |

```
agriagent-cloud/
  database/schema.sql      PostgreSQL + PostGIS schema (idempotent); 02_schema_complete.sql = full copy
  backend/                 FastAPI app (app/), scripts/ (init_db, make_admin, healthcheck), tests/
  frontend/                React + TypeScript + Vite
  docker-compose.yml       db + api + worker + frontend (+ optional MinIO: --profile s3)
  .env.example             settings for docker compose (copy to .env)
  scripts/                 backup.sh/.ps1, restore.sh/.ps1 (Docker)
  hardware/                ESP32 soil-sensor sketch
  infra/terraform/         AWS infrastructure (written, not deployed - see DEPLOY.md)
  *.md                     feature guides listed above
```

Everything runs on your own computer. No AWS account, no Redis: background jobs are queued in PostgreSQL.

## Quick start with Docker (recommended)
```powershell
copy .env.example .env        # optional: set JWT_SECRET and BOOTSTRAP_ADMIN_EMAIL
docker compose up -d --build  # site http://localhost:8080 , API http://localhost:8000
docker compose down           # your data stays (named volumes)
```
Register in the site; to open the admin pages of the Cloud Control Center set `BOOTSTRAP_ADMIN_EMAIL` to your e-mail and restart the api, or run
`docker compose exec api python scripts/make_admin.py you@example.com`. Backups: `scripts\backup.ps1`, restore from the Cloud page.
The Docker stack was built and started on a Windows computer (db, api and worker reported healthy). It was not run on Linux or macOS.

## 1. Start the database (pick one)

**A. Docker Desktop (easiest)** — in the project folder:
```powershell
docker compose up -d db
```
The schema is applied automatically on first start. The database is published on **localhost:5433** (so it does not clash with a PostgreSQL already on 5432); use `postgresql://agriagent:agriagent@localhost:5433/agriagent` in `backend/.env`.

**B. Local PostgreSQL** — install PostgreSQL (16+; the Docker image uses 16) and tick PostGIS in Stack Builder, create a database and user
(`agriagent` / `agriagent`), then run step 2 and `python scripts/init_db.py`.

## 2. Backend (PowerShell, VS Code terminal 1)
```powershell
cd agriagent-cloud\backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python scripts\init_db.py          # safe to re-run; run it again after every update (adds new tables)
uvicorn app.main:app --reload --port 8000
```
Check http://localhost:8000/api/health and the API docs at http://localhost:8000/docs.

## 3. Frontend (terminal 2)
```powershell
cd agriagent-cloud\frontend
npm install
npm run dev
```
Open http://localhost:5173 — welcome page (3-photo animated slideshow), then **Create free account**.

## Try it without satellite credentials
1. Register, add a farm (draw it on the map), open it.
2. Click **Create demo history**, then run monitoring with **Synthetic demo data** and scenarios
   (healthy → new stress patch → stress getting worse → recovered). Alerts appear in English/Kannada.
Synthetic data is always labelled `synthetic`; it is not a real satellite image.

## Satellite data sources (live mode)
The platform can fetch real Sentinel-2 L2A imagery from two public sources. Which one is used is set by `SATELLITE_PROVIDER` in `backend/.env`
(`auto`, `earth_search`, `cdse` or `none`). In `auto` mode Earth Search is used, or Copernicus Data Space when its credentials are set.

| | Option 1: Earth Search | Option 2: Copernicus Data Space (CDSE) |
|---|---|---|
| Account | None needed | Free account and an OAuth client |
| Scene search | STAC API: https://earth-search.aws.element84.com/v1 (run by Element 84) | STAC API: https://stac.dataspace.copernicus.eu/v1 |
| Login | Not needed | Token: https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token |
| Pixels | Cloud Optimized GeoTIFFs on AWS; only the needed bands are read, clipped to the farm | Sentinel Hub Process API: https://sh.dataspace.copernicus.eu/api/v1/process |
| Bands | B02, B04, B05, B08, B11 and the Scene Classification Layer (SCL) | B02, B04, B05, B08, B11 and SCL, clipped to the farm polygon |
| Settings | `SATELLITE_PROVIDER=earth_search` | `CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET` |
| Code | `backend/app/services/earthsearch.py` | `backend/app/services/cdse.py` |

Both read the `sentinel-2-l2a` collection, skip scenes that are too cloudy, and mask clouds with the Scene Classification Layer.

**Status: both are implemented from the public documentation but have not been run against live data.** All results, screenshots and the report use
**SYNTHETIC DEMO** data. To try live mode, set `SATELLITE_PROVIDER=earth_search` (no account), restart the backend and choose **Live Sentinel-2** on a farm.

## What is real and what is not (please read)
| Part | Status |
|---|---|
| Accounts, Argon2id hashing, JWT access + rotating refresh tokens, sessions, password reset | Working, tested |
| Farms, PostGIS boundaries, area, map drawing | Working, tested |
| NDVI/NDRE/NDMI/EVI, cloud masking, stress areas, NDVI overlay stored in DB | Working, tested with synthetic imagery |
| **Live CDSE download** | Written to the documented APIs but **not tested** (no credentials/network when built). Test with your credentials. |
| Weather (Open-Meteo) | Implemented; live call could not be reached from the build sandbox |
| Anomaly states, stress probability, confidence, severity, alert de-duplication | Working rule/score model with configurable assumptions — **not a trained ML model** |
| Observation planning "agent" | Rule-based with fixed tools and a logged step list — **not an LLM** |
| Alerts | Stored in-app (EN/KN). Email only if `SMTP_*` set. **SMS and push are not connected**; they are logged as `not_configured`. |
| Scheduler | Runs inside the API every `MONITOR_INTERVAL_MINUTES`, only when CDSE credentials exist. |
| Daily-digest frequency, trained predictive models | Not implemented |

Estimates may be wrong; thresholds depend on crop, stage, season and sensor, and can be tuned per farm.

## Tests
```powershell
cd backend ; pytest      # ~289 tests; the database ones skip if PostgreSQL is unreachable
```
Stop the running API/worker before testing: they would pick up the test jobs from the shared queue.
Backup/restore tests need `pg_dump`/`pg_restore` on PATH (or `PG_BIN_DIR`).

## Windows troubleshooting
- **Run now returns 500 with "proj.db contains DATABASE.LAYOUT.VERSION.MINOR"**: PostGIS from Stack Builder sets
  PROJ_LIB/PROJ_DATA to its own older PROJ data. `backend/app/__init__.py` now points rasterio at its bundled data.


## AGROINTEL-X agent system

AGROINTEL-X and AgriAgent Cloud are the same project. The database is still named `agriagent`.

### How monitoring runs
1. **Queue**: `POST /api/monitoring/farms/{id}/run` returns 202 and stores a row in `monitor_jobs` (PostgreSQL). The UI polls the job.
2. **Worker**: claims jobs with `FOR UPDATE SKIP LOCKED`; retries temporary failures with exponential backoff (30 s, 60 s, ... max 15 min, 3 attempts); recovers jobs stuck in `running`; missing credentials are not retried. Runs inside the API process, or separately: `python -m app.worker`.
3. **Scheduler**: every `MONITOR_INTERVAL_MINUTES` it queues a job per active farm (idempotent per time bucket), with no farmer logged in. It needs Copernicus credentials, otherwise ticks are skipped and the UI says so.
4. **Workflow** (`services/orchestrator.py`), each step written to `agent_events`: monitoring -> satellite (NDVI/NDRE/NDMI/EVI) -> stress detection (NEW/ONGOING/WORSENING/IMPROVING/RESOLVED) -> alert decision (one alert per episode) -> weather -> soil -> uncertainty -> investigation -> recommendations.

### The ten agents: what is real
| Agent | Status |
|---|---|
| Farm monitoring, Satellite intelligence | Working with synthetic demo data (tested). Live Sentinel-2 via Copernicus is implemented but untested without credentials. |
| Crop stress detection, Alert intelligence | Working and tested. Alert delivery: in-app stored; email only if SMTP is set; SMS/push are recorded as `not_configured`. |
| Weather | Observed and forecast weather from Open-Meteo, with source and time. Forecast advisories and the irrigation estimate use the forecast; if it cannot be fetched, nothing is invented. |
| Soil and crop context | Farmer-entered values plus ISRIC SoilGrids (modelled, labelled). The SoilGrids call is implemented and unit-tested on a sample payload; it could not be reached from my test sandbox. |
| Uncertainty and evidence | Working. Stress likelihood and evidence confidence are separate; below the confidence floor the status is `INSUFFICIENT_EVIDENCE` and no cause is suggested. |
| Investigation | Working. Hypotheses with supporting, contradicting and missing evidence, verification step, uncertainty, farmer feedback. Rule-based, not an LLM. |
| Farmer interaction (AgriBot) | Keyword-intent answers in English/Kannada from the farmer's own data only. Optional LLM rephrase if `LLM_API_KEY` is set (untested). |
| Decision support | Early-risk what-if (not calibrated; no yield or income promised) plus qualitative scenarios. |

The agents are not LLM-driven. They are scheduled, persistent, tool-limited deterministic services with traces. Kannada wording should be reviewed by a native speaker.

### Not implemented / not verified
Redis/Celery (deliberately replaced by the PostgreSQL queue), Alembic migrations (`scripts/init_db.py` applies an idempotent schema), Landsat, SAVI/MSAVI, SMS/push providers, automated equipment control (every recommendation needs the farmer), live push updates in the Cloud pages (they poll).
Never run in the build environment: live Sentinel-2 download, the S3/MinIO storage backend, AWS deployment, restore of the live database through the UI (restore was proven on a scratch database), Windows paths for backups. Kannada text needs review by a native speaker.

### Updating an existing install
Extract over the project folder, run `python backend/scripts/init_db.py` (adds any new tables, including the `cloud_*` tables of the Cloud Control Center; keeps data), restart uvicorn, then `npm install` and `npm run dev` in `frontend`. With Docker the api applies the schema itself on start.

## Notes
- AGROINTEL-X and AgriAgent Cloud are the same project. The database is still named `agriagent`.
- Synthetic data is always labelled SYNTHETIC DEMO. It is not a real satellite image.
- Live satellite mode needs Copernicus credentials (CDSE) or uses Earth Search, which needs none; neither was verified live.
- Email works only if `SMTP_*` is set; SMS and push are logged as `not_configured`. There is no daily digest.
- Never commit `.env`; only `.env.example` belongs in the repository.
- Windows: `backend/app/__init__.py` points PROJ/GDAL at rasterio's bundled data so the PostGIS installer's `PROJ_LIB` does not break NDVI processing.
