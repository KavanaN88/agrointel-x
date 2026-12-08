# Running AgriAgent Cloud (Windows / PowerShell)

Needs: Python 3.11+, Node 18+, PostgreSQL with PostGIS.

## One-time setup
1. Database (psql as postgres):
   CREATE USER agriagent PASSWORD 'agriagent';
   CREATE DATABASE agriagent OWNER agriagent;
   \c agriagent
   CREATE EXTENSION IF NOT EXISTS postgis;
2. Backend:
   cd backend
   copy .env.example .env          # edit DATABASE_URL / JWT secret if needed
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   python scripts/init_db.py       # creates/updates all tables, including the new chat tables
3. Frontend:
   cd ..\frontend
   npm install

## Every time (two terminals)
Terminal 1:  cd backend; .venv\Scripts\Activate.ps1; python -m uvicorn app.main:app --port 8000 --reload
Terminal 2:  cd frontend; npm run dev          -> open the printed address (usually http://localhost:5173)

## Checks
cd backend; python -m pytest -q        (48 tests; DB tests skip if PostgreSQL is unreachable)
cd frontend; npm test; npm run build

## Notes
- AgriAgent AI answers are rule-based over your stored data. Set LLM_API_KEY in backend/.env only if you want optional wording refinement.
- Without Copernicus credentials the app uses clearly labelled SYNTHETIC DEMO observations.
- The AWS cloud-integration prompt is NOT implemented in this release (no S3/SQS/ECS code or Terraform).


## Cloud / Docker
See DEPLOY.md. Quick local stack with Docker Desktop: `docker compose up --build`, then open http://localhost:8080.
The normal (non-Docker) steps above still work unchanged.

## Soil Color & Crop Recommendation

Sidebar: **Soil Color & Crop Recommendation** (`/app/soil-color`). The database tables (`soil_samples`, `soil_sample_images`,
`soil_measurements`, `crop_recommendations`, `agronomic_rule_versions`) are created by `python scripts/init_db.py`.
Photos are stored in PostgreSQL by default, or in the configured object store (`STORAGE_BACKEND=local|s3`) with only the key in the DB.

Read before relying on it:
- Crop requirements in `backend/app/data/crop_rules_v1.json` are an **unreviewed starter dataset**. An agronomist must review them.
- Soil colour categories are visual and **uncalibrated**. Munsell matching is **not implemented**.
- The ranking score is relative, not a probability. Unknown values are never treated as zero.
- "PDF" export is the browser's Print / Save as PDF.

**AI Soil Analysis** (photo + lab-report OCR): see `SOIL_AI.md` (needs `pip install -r requirements.txt`; Tesseract for image reports).

## Live satellite data (no account needed)
Live mode uses **Earth Search** (free open Sentinel-2 L2A on AWS) by default, so no signup or key is required. If you also set `CDSE_CLIENT_ID`/`CDSE_CLIENT_SECRET`, Copernicus is used instead. Force one with `SATELLITE_PROVIDER=earth_search|cdse|none` in `backend/.env`.
Restart the backend, open `http://localhost:8000/api/health` (`live_satellite_configured: true`, `satellite_provider: "earth_search"`), then run the monitor on a farm in **live** mode.
Needs internet access to `earth-search.aws.element84.com` and `sentinel-cogs.s3.us-west-2.amazonaws.com`. Real scenes only exist about every 5 days and cloudy ones are skipped; with none usable the app says so instead of inventing data.
Verified: the whole pipeline on local fake scenes (reprojection, clipping, reflectance, NDVI) and the search parsing. NOT verified: a real request to Earth Search (the build sandbox has no access), so your first live run is the real test.

### See the satellite connection in the website
Open **Cloud Status** (top menu → Manage → Cloud Status). The **Live satellite connection** card shows whether live data is ON, which source is used, and how many real vs synthetic observations are saved. Press **Test live connection**: it searches for recent Sentinel-2 scenes and reads a small piece of an image, then shows *Connected* (with scenes found, newest/clearest scene and cloud %) or *Not connected* with the reason. The test saves nothing.

### "Satellite image received" panel
Every farm page (`/app/farms/<id>`) now starts with a **Satellite image received** card: a delivery message (satellite, capture time, cloud over the farm), the image itself in four views (NDVI, False colour, Agriculture, Cloud mask) rendered from the stored bands, the scene ID / pixel size / bands / data size, and a GeoTIFF download. Real scenes show the Sentinel-2 platform name; demo scenes say **SYNTHETIC DEMO** and "not a real satellite image". No natural-colour view is offered because the stored bands contain no green band. API: `GET /api/observations/{id}/receipt` and `/composite.png?kind=false_color|agriculture|cloud`.


## Farm Advisor upgrade (new)
After pulling this version run once more: `python scripts/init_db.py` (adds 3 tables) and `pip install -r requirements.txt` (adds reportlab), then `npm install` in `frontend`.
Open http://localhost:5173/app/advisor. Details, limits and the ESP32 steps are in `ADVISOR.md`; disease detection is explained in `TRAINING.md`.
