# AgriAgent Cloud Control Center (local-first)

Runs entirely on your computer (Docker or plain Windows). **Nothing here uses AWS**, Redis is **not used**: background jobs are queued in PostgreSQL and survive restarts; files live in a local volume (MinIO optional: `docker compose --profile s3 up`).

## Start / stop
```
copy .env.example .env        # optional; set JWT_SECRET and BOOTSTRAP_ADMIN_EMAIL
docker compose up -d --build  # site http://localhost:8080  API http://localhost:8000
docker compose down           # data stays (volumes pgdata, artifacts, backups)
```
Register in the site, then make yourself administrator: set `BOOTSTRAP_ADMIN_EMAIL=you@x.com` and restart the api, or run `docker compose exec api python scripts/make_admin.py you@x.com`. Without Docker: `python backend/scripts/make_admin.py you@x.com`.
Run `python backend/scripts/init_db.py` once after updating (adds the cloud_* tables; the Docker api does this itself).

## Pages (Manage → Cloud, `/app/cloud`)
- **Overview** (admin): live counts, service status (API, PostgreSQL, storage, worker, scheduler, Redis "not used", satellite), jobs, last backup, alerts, recent events. Refreshes every 15 s.
- **Storage** (everyone, own files): upload (type checked from content), search/filter, preview, download, verify (SHA-256), trash/restore/delete forever, usage by category/farm, quota, duplicate detection, ZIP export. Generated farm PDF reports are kept here automatically.
- **Jobs** (everyone own, admin all): filters, details/log, retry failed, cancel queued.
- **Backup & Recovery** (admin): create/verify/download/copy-to-folder/delete, schedule (manual/daily/weekly/monthly + keep N), restore with typed `RESTORE`.
- **Monitoring** (admin): CPU/RAM/disk/DB-connection/queue history from real samples (a note instead of a chart when there are too few), events and errors.
- **Services**: the earlier satellite/AWS-readiness view.

## Backup / restore
Archive `agriagent-<kind>-<time>-<id>.tar.gz` = `manifest.json` (SHA-256 per member) + `database.dump` (pg_dump -Fc) + `files/…`. Restore verifies the archive, takes a *pre_restore* safety backup, then `pg_restore --clean --single-transaction`; backup/event history is kept across a restore. A restore returns users and sessions to the backup state (you may be signed out).
CLI: `scripts/backup.sh|.ps1`, `scripts/restore.sh|.ps1`. **A backup on the same disk is not a safe copy**: use Download or "Copy to folder" (e.g. an external drive).

## API (`/api/cloud-center`)
Everyone: `GET /me`, `/files`, `POST /files`, `/files/{id}`, `/files/{id}/content`, `POST /files/{id}/verify|restore`, `DELETE /files/{id}[?permanent=true]`, `/storage/usage`, `/export`, `/jobs`, `/jobs/stats`, `/jobs/{id}`, `POST /jobs/{id}/retry|cancel`.
Admin: `/overview`, `/monitoring/history`, `/events`, `/backups` (+ `/{id}`, `verify`, `download`, `export`, `restore`, DELETE), `/restores/{id}`, `GET|PUT /settings`, `POST /files/verify-all`.
Audited: upload, trash/purge, backup create/verify/download/export/delete/restore, settings change, job retry/cancel, export.

## DB changes
`cloud_files, cloud_backups, cloud_restores, cloud_events, cloud_metrics, cloud_heartbeats, cloud_settings`; `monitor_jobs` status now allows `cancelled`. (in `database/schema.sql` and `02_schema_complete.sql`)

## Env
`BACKUP_DIR, BACKUP_SCHEDULE, BACKUP_KEEP, MAX_UPLOAD_MB, STORAGE_QUOTA_MB, BOOTSTRAP_ADMIN_EMAIL, CLOUD_ADMIN_ROLES, PG_BIN_DIR` (+ existing). pg_dump/pg_restore must be installed for non-Docker use (set `PG_BIN_DIR` on Windows).

## Tested vs not
Tested: 289 backend tests (incl. real backup→verify→restore into scratch DB, tamper detection, role gating, isolation, quota, trash), UI in a browser (desktop+mobile, no page errors).
**Not tested here:** `docker compose up` (no Docker daemon in my environment; only `docker compose config` validated; the PGDG client install in the Dockerfile is unrun), S3/MinIO backend, restore of the *live* DB through the UI (proved on a scratch DB), Windows paths.
## Round 2 pages (admin)
- **AI Pipeline:** real counts and last-activity per stage (satellite real vs SYNTHETIC DEMO, weather, NDVI results, agent runs, risk, soil, sensors, assistant), agent decisions, recent errors; says plainly when no LLM is configured.
- **Farm Data:** pick any farm, see each dataset's rows, browse and export CSV (whitelisted tables; images/binary never shown).
- **Integrations:** satellite, weather, LLM, speech, storage; Redis/AWS shown as not used; "Test connection" makes one real harmless request. No keys are displayed.
- **Database:** read-only table sizes, extensions, missing-table check, long queries. No SQL console by design.
- **Security & Audit:** security checks (no secret values), 24 h sign-in/failed/admin-action counts, filterable audit log.
- **Settings:** schedule, retention, backup folder, quota, upload size (validated; stored in the database).
API: `/pipeline /explorer/farms /explorer/{farm} /explorer/{farm}/{dataset}[/csv] /integrations[/{key}/test] /database /security /audit`.

Not built: live push updates (pages poll every 5–30 s); Kannada: only a few tab labels exist; other text falls back to English; needs native review.
