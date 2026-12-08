import asyncio
import time
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import uuid

from fastapi import Request

from . import db, logging_setup
from .config import settings
from .routers import agents as agents_router, alerts, auth, farms, intelligence, platform, chatbot, ai_assistant, cloud_center, cloud_center2, soil_color, soil_analysis, soil_scan, cloud, advisor as advisor_router, farm_intel
from .cloud import queue as sqs, storage
from .cloud import maintenance, metrics as cmetrics
from .services import cdse, jobs, satellite, scheduler

logging_setup.setup()
log = logging.getLogger("agriagent.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    problems = settings.validate_runtime()
    if problems:
        for p in problems:
            log.error("configuration problem: %s", p)
        if settings.is_production or any(p.startswith(("STORAGE_BACKEND", "QUEUE_BACKEND")) for p in problems):
            raise RuntimeError("Invalid configuration: " + "; ".join(problems))
    db.init_pool()
    from .cloud import events as _ce
    _ce.install_error_handler()
    tasks = []
    if settings.scheduler_enabled:
        tasks.append(asyncio.create_task(scheduler.loop()))
        tasks.append(asyncio.create_task(maintenance.loop()))
    _bootstrap_admin()
    if settings.worker_enabled:
        tasks.append(asyncio.create_task(jobs.worker_loop()))
    yield
    for t in tasks:
        t.cancel()
    db.close_pool()


def _bootstrap_admin() -> None:
    """Local-development convenience: BOOTSTRAP_ADMIN_EMAIL promotes that existing account to admin at start-up."""
    if settings.bootstrap_admin_email:
        try:
            n = db.q_exec("UPDATE users SET role='admin' WHERE lower(email)=lower(%s) AND role<>'admin'", (settings.bootstrap_admin_email,))
            if n:
                log.warning("promoted %s to admin (BOOTSTRAP_ADMIN_EMAIL)", settings.bootstrap_admin_email)
        except Exception:
            log.exception("could not apply BOOTSTRAP_ADMIN_EMAIL")


app = FastAPI(title="AGROINTEL-X API", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_credentials=False,
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Adds a request id (honours a sane incoming X-Request-ID from the load balancer) and logs failures only."""
    rid = request.headers.get("x-request-id", "")
    rid = rid if 0 < len(rid) <= 64 and rid.replace("-", "").isalnum() else uuid.uuid4().hex
    token = logging_setup.request_id.set(rid)
    t0 = time.perf_counter()
    try:
        response = await call_next(request)
        if not request.url.path.startswith("/api/cloud-center"):
            cmetrics.record_request((time.perf_counter() - t0) * 1000)
    except Exception:
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        from fastapi.responses import JSONResponse
        response = JSONResponse({"detail": "Internal server error", "request_id": rid}, status_code=500)
    finally:
        logging_setup.request_id.reset(token)
    response.headers["X-Request-ID"] = rid
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


app.include_router(auth.router)
app.include_router(farms.router)
app.include_router(alerts.router)
app.include_router(agents_router.router)
app.include_router(intelligence.router)
app.include_router(platform.router)
app.include_router(chatbot.router)
app.include_router(ai_assistant.router)
app.include_router(cloud_center.router)
app.include_router(cloud_center2.router)
app.include_router(soil_color.router)
app.include_router(soil_analysis.router)
app.include_router(soil_scan.router)
app.include_router(cloud.router)
app.include_router(advisor_router.router)
app.include_router(farm_intel.router)


@app.get("/api/health")
def health():
    row = db.q_one("SELECT postgis_version() AS postgis")
    return {"status": "ok", "postgis": row["postgis"], "live_satellite_configured": satellite.live_available(), "satellite_provider": satellite.provider(),
            "storage_backend": settings.storage_backend, "queue_backend": settings.queue_backend}


@app.get("/api/ready")
def ready():
    """Readiness for load balancers: database, storage and queue configuration. Returns 503 when a required dependency
    fails. It reports names and states only, never credentials or private URLs."""
    from fastapi.responses import JSONResponse
    checks: dict = {}
    try:
        db.q_one("SELECT 1 AS ok")
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "unavailable"
    st = None
    try:
        st = storage.get_storage()
        if st is None:
            checks["storage"] = "database (images kept in PostgreSQL)"
        else:
            st.ping()
            checks["storage"] = f"{st.name}: ok"
    except Exception:
        checks["storage"] = f"{settings.storage_backend}: unavailable"
    if sqs.enabled():
        try:
            checks["queue"] = {"backend": "sqs", **(sqs.depth() or {})}
        except Exception:
            checks["queue"] = {"backend": "sqs", "state": "unavailable"}
    else:
        checks["queue"] = {"backend": "database"}
    ok = checks["database"] == "ok" and not str(checks["storage"]).endswith("unavailable") and \
        checks["queue"].get("state") != "unavailable"
    return JSONResponse({"status": "ready" if ok else "degraded", "checks": checks, "env": settings.app_env},
                        status_code=200 if ok else 503)
