# AI Farm Intelligence (Request H)

**Pages**: `/app/intelligence` is now the farmer dashboard. The old agent diagnostics moved unchanged to `/app/agents` (Manage menu, "Technical monitoring").

**New backend**: `services/farm_brain.py` (decision engine), `routers/farm_intel.py` (`GET /api/farm-intel/farms/{id}`, `POST .../actions`, `GET /api/farm-intel/access`), table `farm_actions`.
Run `python backend/scripts/init_db.py` once to create it.

**What is reused, not duplicated**: forecast, weather_alerts (de-duplicated alerts), irrigation (FAO-56 style starter values), soil, yield_intel, satellite pipeline, assistant, alerts page.

**Decision rules** (all in `farm_brain.py`, unit-tested without a database): one irrigation decision that is reconciled with rain forecasts; ranking = severity x likelihood x time sensitivity x evidence quality; unknown is never zero; healthy is never shown when crop or forecast evidence is missing; "completed" is the farmer's statement and is not verified.

**Scheduled runs** now end with a decision-support step (and weather-alert sync), so the technical monitor shows real executions. Viewing the page does the same.

**Access control**: `TECH_MONITOR_ROLES` (default `farmer,researcher,admin`). Set to `admin` to restrict Technical monitoring on the server (403 otherwise).

## Not built / limits
- No LLM; the assistant is rule-based. No 10/30/60-minute nowcast (no source connected); no official severe-weather feed. Hail is a forecast-model code only.
- Weather forecast covers 7 days; the 14-day view shows planned checks only.
- Notifications are in-app only. Delivery preferences exist on the Alerts page but weather advisories are not sent by email/SMS/push.
- No harvest-readiness or yield prediction (no validated model). No retry button for failed jobs beyond "Analyse now".
- Satellite per-zone map, report workflow, and fertiliser quantities are not part of this build.
- Palette: kept the existing dark/lime theme, not the navy palette from the prompt.
- Kannada text needs native review.
