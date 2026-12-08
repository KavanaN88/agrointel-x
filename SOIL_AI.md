# AI Soil Analysis — setup, API, limits

Open **Soil & crops → Soil Color & Crop Recommendation** (and the **Soil Intelligence** page). The *AI Soil Analysis* card has Option A (soil photo) and Option B (soil test report: PDF / image).

## Install
```powershell
cd backend
pip install -r requirements.txt        # adds opencv-python-headless, pytesseract, pypdf, pypdfium2
python scripts/init_db.py              # additive migration: soil_analyses, soil_analysis_values, new soil_tests columns
```
**OCR for report *images* and scanned PDFs needs Tesseract** (not bundled). Windows: install from https://github.com/UB-Mannheim/tesseract/wiki, then either add it to PATH or set `TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe` in `backend/.env`. Linux: `apt install tesseract-ocr`. PDFs that contain selectable text work without Tesseract. `GET /api/soil/config` reports `ocr.available`.

## `.env` (all optional)
```
SOIL_IMAGE_MAX_MB=8   SOIL_REPORT_MAX_MB=12   SOIL_REPORT_MAX_PAGES=6
SOIL_ANALYSIS_RETENTION_DAYS=7      # unconfirmed analyses (and kept files) are purged after this
SOIL_OCR_ENGINE=auto                # auto | tesseract | none
SOIL_OCR_MIN_CONFIDENCE=60  TESSERACT_CMD=
```
Editable data files: `backend/app/data/soil_visual_config.json` (colour categories/thresholds), `soil_report_fields.json` (report label aliases, units, "not equivalent" terms).

## Endpoints (all need `Authorization: Bearer …`)
| Endpoint | Purpose |
|---|---|
| `GET /api/soil/config` | limits, OCR status, model status, parameters/units, sources |
| `POST /api/soil/analyze-image` (multipart: `file`, `farm_id?`, `keep_file?`, `crop_x/y/w/h?`) | colour/texture/quality; all 12 chemistry/texture values returned **Unknown** |
| `POST /api/soil/analyze-report` (multipart: `file`, `farm_id?`, `keep_file?`) | OCR + field mapping; values flagged for review |
| `POST /api/soil/validate-measurements` | units, ranges, sand+silt+clay total (±2 ok, ≤5 warning, >5 error), conflicts |
| `POST /api/soil/apply-analysis` | saves only after `confirm: true`; 409 on conflicts/already saved |
| `POST /api/soil/recommend-crops` | existing rule engine; estimates labelled, photo never supplies moisture |
| `GET/DELETE /api/soil/analyses[/{id}]` | history, delete (also deletes the stored file) |

```bash
curl -H "Authorization: Bearer $T" -F file=@soil.jpg -F farm_id=$FARM http://localhost:8000/api/soil/analyze-image
# → {"analysis_id":"…","visual":{"visual_category":{"label":"Red soil"},…},"parameters":[{"parameter":"soil_ph","value":null,"status":"unknown","source":"unknown","explanation":"pH cannot be read from a photograph…"}, …]}
curl -H "Authorization: Bearer $T" -F file=@report.pdf http://localhost:8000/api/soil/analyze-report
# → parameters[].{parameter,value,unit,source:"laboratory_report",confidence(OCR, null for text-layer),status:"measured|needs_review|derived|unknown",flags,requires_confirmation:true}
curl -H "Authorization: Bearer $T" -H "Content-Type: application/json" http://localhost:8000/api/soil/apply-analysis -d '{"farm_id":"…","analysis_id":"…","confirm":true,"measurements":[{"parameter":"soil_ph","value":6.8,"source":"laboratory_report"},{"parameter":"drainage","text":"moderate","source":"manual_entry"}]}'
```

## Honest status
**Implemented and tested:** upload validation (real content, size, page limits, encrypted PDFs); colour/texture/quality analysis of photos (OpenCV, heuristic); report OCR + parsing with unit conversion, "not equivalent" labels (total N, P₂O₅, K₂O…), digit-repair flags; validation; confirmation, conflict handling and provenance storage (lab / sensor / field / manual kept in separate `soil_tests` rows; ML/external estimates are not stored as tests); retention purge; ownership checks; English UI (Kannada partial).

**Not claimed / needs external data:**
- No trained soil-type or soil-property model is shipped; soil type stays *Unknown*. The model registry reports this.
- Colour/texture thresholds are unvalidated heuristics; they have not been checked against labelled soil photos.
- pH, EC, organic carbon, N/P/K, sand/silt/clay, drainage and moisture % are never derived from a photo.
- Calibrated sensors / external databases: plug-in interface exists (`register_source`), no provider is connected.
- Crop rules (`india-starter-2026.1`) are an unreviewed starter set — not agronomically validated. Munsell matching is not implemented.
- OCR accuracy depends on scan quality; every value must be confirmed by the farmer. Tesseract must be installed by you (English only).
- The app keeps its existing dark lime "Obsidian" theme (existing branding preserved) rather than the alternative palette in the request.

## Troubleshooting
- *"OCR … not set up"* → install Tesseract / set `TESSERACT_CMD`, restart the backend.
- *422 "not a valid image/PDF"* → file content didn't match its extension, or is corrupt/encrypted/too many pages.
- *All values Unknown after a photo* → expected; use a lab report or enter values yourself.
- *409 on save* → two sources disagree for a parameter (resolve in the conflict panel) or the analysis was already saved.

## Docker
```powershell
docker compose up --build          # site http://localhost:8080 , API http://localhost:8000
```
The backend image now installs Tesseract, so report OCR works inside Docker. If you already had a Docker database volume from an older version, apply the new tables once:
```powershell
docker compose exec api python scripts/init_db.py
```
(or start fresh with `docker compose down -v`, which deletes the database).
