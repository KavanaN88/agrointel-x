# Farm Advisor upgrade

Open **Farm Advisor** in the menu (Intelligence group). It answers what is happening, where, why, what to do and what next, in English or
Kannada (EN / ಕನ್ನಡ switch at the top), with a **Listen** button and a **PDF report** button.

## What each part really does
| Part | How it works | Limits |
|---|---|---|
| Advisory | Rule-based summary of the satellite result, forecast, irrigation estimate, sensor and photo data. Each card shows its evidence type (sensor / satellite / forecast / entered / estimated / SYNTHETIC DEMO / not available) and confidence, or "insufficient evidence". | Not an LLM, not a diagnosis. It never says "everything normal" when crop or weather could not be checked. |
| Irrigation | ETc = Kc x ET0 (Open-Meteo ET0), minus 80% of forecast rain, divided by method efficiency; litres = mm x area. Sensor moisture (measured) or the value you entered adjusts the advice. | Kc, 80% effective rain and efficiencies are **starter assumptions**, nearest-crop proxies for ragi/tur/groundnut. Not locally calibrated or agronomically validated. |
| Weather alerts | Rain in 24 h, heavy rain (>=50 mm), heat (>=38 C), wind (>=40 km/h), long humid spell. One active alert per farm and type; resolved automatically when the forecast clears; a failed forecast changes nothing. Alerts page has a "Mark resolved" button. | Open-Meteo gives no official warnings. Thresholds are generic. In-app only (email/SMS stay "not configured" unless you set them up). |
| Sensors | Register a device on the Advisor page, copy its token once (only a SHA-256 hash is stored), put it in `hardware/esp32_soil_sensor/esp32_soil_sensor.ino`. | **The sketch is an untested example.** Calibrate the probe yourself. |
| Crop photo | Pixel colour fractions only. | **No disease/pest model** (see `TRAINING.md`). Colour depends on light and camera. |
| Voice | Browser Web Speech API: microphone button and speaker button in AI Assistant, Listen button in Advisor. | Quality and Kannada support depend on browser and OS. If no Kannada voice is installed the app says so instead of reading Kannada with an English voice. Use Chrome or Edge. Microphone needs permission and usually an internet connection. |
| PDF | ReportLab, English only. | Kannada is not shaped correctly by ReportLab, so the PDF is English; Kannada stays in the app. |
| Cloud Status | Adds weather (last stored sync) and sensor rows from stored data. | It does not prove an AWS deployment. |

Kannada wording was written by an AI assistant and **needs review by a native speaker** before real farmer use.

## New API
`GET /api/farms/{id}/advisor` - `GET /api/farms/{id}/report.pdf` - `POST/GET /api/farms/{id}/sensors` - `DELETE /api/sensors/{id}` -
`POST /api/sensors/ingest` (header `X-Device-Token`) - `GET /api/farms/{id}/sensors/readings` - `POST/GET /api/farms/{id}/crop-photo` -
`PATCH /api/alerts/{id}/resolve`, `GET /api/alerts?state=active|resolved`.
New tables: `sensor_devices`, `sensor_readings`, `crop_photo_checks` (plus `dedupe_key`, `resolved_at` on `alerts`). Re-run `python scripts/init_db.py`
(or `database/02_schema_complete.sql` in pgAdmin) to add them; it is safe to repeat.

## Not built from the long specification
Map place search, GPS "locate me" and polygon drawing already existed and were left unchanged (not re-tested in this upgrade). Not built: a trained disease/pest model, live
soil-moisture from satellite, no SMS/WhatsApp provider, no multi-language beyond English and Kannada.
