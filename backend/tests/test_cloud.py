"""Cloud layer: storage abstraction (local + mocked S3), key validation, SQS transport, job claiming, readiness,
config validation and artifact ownership. AWS is mocked with moto; no real cloud account is touched."""
import time
import uuid
from datetime import date, datetime, timezone

import pytest

from app.cloud import queue as sqs, storage
from app.config import settings

FID, OID = str(uuid.uuid4()), str(uuid.uuid4())
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
POLY = {"type": "Polygon", "coordinates": [[[76.60, 12.30], [76.605, 12.30], [76.605, 12.304], [76.60, 12.304], [76.60, 12.30]]]}


@pytest.fixture(autouse=True)
def _restore():
    keep = (settings.storage_backend, settings.local_storage_dir, settings.s3_bucket_name, settings.queue_backend, settings.sqs_queue_url)
    yield
    settings.storage_backend, settings.local_storage_dir, settings.s3_bucket_name, settings.queue_backend, settings.sqs_queue_url = keep
    storage.reset(); sqs.reset()


# ---- keys and validation -------------------------------------------------------------------------------------
def test_keys_use_ids_and_reject_traversal():
    k = storage.observation_key(FID, OID, "ndvi_png")
    assert k == f"farms/{FID}/satellite/{OID}/ndvi/ndvi.png"
    for bad in ("../etc/passwd", "/abs/path.png", "farms//x.png", "farms/../x.png", "Farms/UPPER.png", "a b.png", ""):
        with pytest.raises(storage.StorageError):
            storage.validate_key(bad)
    with pytest.raises(ValueError):
        storage.observation_key("../../x", OID, "ndvi_png")
    with pytest.raises(storage.StorageError):
        storage.observation_key(FID, OID, "secrets")


def test_local_storage_roundtrip_and_limits(tmp_path):
    st = storage.LocalStorage(str(tmp_path))
    k = storage.observation_key(FID, OID, "ndvi_png")
    st.put(k, PNG, "image/png")
    assert st.exists(k) and st.get(k) == PNG and st.presign(k, "a.png", "image/png", 60) is None
    with pytest.raises(storage.StorageError):
        st.put(k, PNG, "text/html")                       # type not allowed
    with pytest.raises(storage.StorageError):
        st.put(k, PNG, "image/tiff")                      # extension does not match type
    with pytest.raises(storage.StorageError):
        st.put(k, b"", "image/png")
    settings.max_artifact_mb = 0
    try:
        with pytest.raises(storage.StorageError):
            st.put(k, PNG, "image/png")
    finally:
        settings.max_artifact_mb = 64
    st.delete(k)
    assert not st.exists(k)
    with pytest.raises(storage.StorageError):
        st.get(k)


# ---- mocked S3 -----------------------------------------------------------------------------------------------
@pytest.fixture
def s3(monkeypatch):
    from moto import mock_aws
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing"); monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with mock_aws():
        import boto3
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="test-bucket")
        yield storage.S3Storage("test-bucket", "us-east-1")


def test_s3_roundtrip_encryption_and_presign(s3):
    k = storage.observation_key(FID, OID, "geotiff")
    s3.put(k, b"II*\x00" + b"1" * 20, "image/tiff")
    head = s3.client.head_object(Bucket="test-bucket", Key=k)
    assert head["ServerSideEncryption"] == "AES256" and head["ContentType"] == "image/tiff"
    assert s3.exists(k) and s3.get(k).startswith(b"II*")
    url = s3.presign(k, "../evil name.tif", "image/tiff", 99999)
    assert "X-Amz-Expires=900" in url and "evil" in url and ".." not in url.split("?")[1]   # capped, filename sanitised
    s3.delete(k)
    assert not s3.exists(k)
    with pytest.raises(storage.StorageError):
        s3.get(k)


def test_get_storage_selects_backend(tmp_path):
    settings.storage_backend = "database"; storage.reset()
    assert storage.get_storage() is None
    settings.storage_backend = "local"; settings.local_storage_dir = str(tmp_path); storage.reset()
    assert storage.get_storage().name == "local"


# ---- config validation ---------------------------------------------------------------------------------------
def test_config_validation_is_actionable_and_hides_secrets():
    s = settings.model_copy(update={"storage_backend": "s3", "s3_bucket_name": "", "queue_backend": "sqs", "sqs_queue_url": "",
                                    "app_env": "production", "jwt_secret": "change-me-x", "dev_return_reset_code": True,
                                    "allow_synthetic": True, "cors_origins": "http://localhost:5173"})
    msgs = s.validate_runtime()
    text = " ".join(msgs)
    for needle in ("S3_BUCKET_NAME", "SQS_QUEUE_URL", "JWT_SECRET", "DEV_RETURN_RESET_CODE", "CORS_ORIGINS", "ALLOW_SYNTHETIC"):
        assert needle in text
    assert "change-me-x" not in text
    ok = settings.model_copy(update={"app_env": "production", "jwt_secret": "x" * 40, "dev_return_reset_code": False,
                                     "allow_synthetic": False, "cors_origins": "https://app.example.org"})
    assert ok.validate_runtime() == []
    assert settings.model_copy(update={"storage_backend": "ftp"}).validate_runtime()


# ---- DB-backed behaviour -------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def c():
    from fastapi.testclient import TestClient
    from app.main import app
    settings.scheduler_enabled = False; settings.worker_enabled = False
    try:
        with TestClient(app) as cl:
            cl.get("/api/health").raise_for_status()
            yield cl
    except Exception as e:
        pytest.skip(f"API/PostgreSQL not available: {e}")


def _user(c):
    r = c.post("/api/auth/register", json={"full_name": "S S", "email": f"s{time.time_ns()}@example.com", "mobile": "9876543210", "password": "Farm@1234"}).json()
    t = r.get("tokens", r)
    return {"Authorization": "Bearer " + t["access_token"]}, c.get("/api/auth/me", headers={"Authorization": "Bearer " + t["access_token"]}).json()["id"]


def _farm(uid):
    from app.db import q_one, jsonb
    return q_one("""INSERT INTO farms (user_id,name,boundary,area_ha,crop_type,planting_date,monitoring_status)
                    VALUES (%s,'F',ST_SetSRID(ST_GeomFromGeoJSON(%s),4326),2,'rice',%s,'active') RETURNING *""",
                 (uid, __import__("json").dumps(POLY), date(2026, 6, 1)))


def _analysis():
    return {"usable": True, "unusable_reason": None, "cloud_cover_farm": 0.0, "observable_frac": 1.0, "quality_score": 0.9,
            "ndvi_mean": .6, "ndvi_png": PNG, "stress_mask": b"\x00", "grid": {"w": 1, "h": 1}, "ndvi_bounds": [[12.3, 76.6], [12.304, 76.605]]}


def test_ready_and_health(c):
    r = c.get("/api/ready")
    assert r.status_code == 200 and r.json()["checks"]["database"] == "ok" and r.json()["checks"]["queue"]["backend"] == "database"
    assert c.get("/api/health").json()["storage_backend"] in ("database", "local", "s3")
    assert c.get("/api/health", headers={"X-Request-ID": "abc-123"}).headers["x-request-id"] == "abc-123"
    assert len(c.get("/api/health", headers={"X-Request-ID": "bad id!!"}).headers["x-request-id"]) == 32


def test_store_to_local_storage_keeps_only_key_in_db_and_api_serves_it(c, tmp_path):
    from app.db import q_one
    from app.services import planner
    h, uid = _user(c); farm = _farm(uid)
    settings.storage_backend = "local"; settings.local_storage_dir = str(tmp_path); storage.reset()
    obs = planner.store(farm, "synthetic", f"T-{time.time_ns()}", datetime.now(timezone.utc), 3, _analysis(), b"II*\x00tif-bytes")
    row = q_one("SELECT ndvi_png, geotiff, ndvi_png_key, geotiff_key, storage_backend, meta FROM satellite_observations WHERE id=%s", (obs["id"],))
    assert row["ndvi_png"] is None and row["geotiff"] is None and row["storage_backend"] == "local"
    assert row["ndvi_png_key"].startswith(f"farms/{farm['id']}/satellite/{obs['id']}/") and row["meta"]["processing_version"]
    assert c.get(f"/api/observations/{obs['id']}/ndvi.png", headers=h).content == PNG
    u = c.get(f"/api/observations/{obs['id']}/geotiff-url", headers=h).json()
    assert u["direct"] is False and u["url"].endswith("/geotiff")
    assert any(o["has_image"] for o in c.get(f"/api/farms/{farm['id']}/observations", headers=h).json())
    # another user can neither fetch nor get a link
    h2, _ = _user(c)
    assert c.get(f"/api/observations/{obs['id']}/ndvi.png", headers=h2).status_code == 404
    assert c.get(f"/api/observations/{obs['id']}/geotiff-url", headers=h2).status_code == 404
    assert c.get(f"/api/observations/{obs['id']}/ndvi.png").status_code == 401


def test_duplicate_scene_cleans_up_uploaded_objects(c, tmp_path):
    from app.services import planner
    _, uid = _user(c); farm = _farm(uid)
    settings.storage_backend = "local"; settings.local_storage_dir = str(tmp_path); storage.reset()
    now = datetime.now(timezone.utc)
    a = planner.store(farm, "synthetic", "DUP-1", now, 3, _analysis(), b"II*\x00x")
    b = planner.store(farm, "synthetic", "DUP-1", now, 3, _analysis(), b"II*\x00x")
    assert a["id"] == b["id"]
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert len(files) == 2                                  # one png + one tif, no orphans from the duplicate


def test_upload_failure_leaves_no_row(c, tmp_path, monkeypatch):
    from app.db import q_one
    from app.services import planner
    _, uid = _user(c); farm = _farm(uid)
    settings.storage_backend = "local"; settings.local_storage_dir = str(tmp_path); storage.reset()
    real = storage.LocalStorage.put
    calls = {"n": 0}
    def flaky(self, k, d, t):
        calls["n"] += 1
        if calls["n"] == 2:
            raise storage.StorageError("disk full")
        real(self, k, d, t)
    monkeypatch.setattr(storage.LocalStorage, "put", flaky)
    with pytest.raises(storage.StorageError):
        planner.store(farm, "synthetic", "FAIL-1", datetime.now(timezone.utc), 3, _analysis(), b"II*\x00x")
    assert q_one("SELECT 1 AS x FROM satellite_observations WHERE scene_id='FAIL-1'") is None
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []   # the first upload was rolled back


# ---- SQS (mocked) --------------------------------------------------------------------------------------------
@pytest.fixture
def queue(monkeypatch):
    from moto import mock_aws
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing"); monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with mock_aws():
        import boto3
        url = boto3.client("sqs", region_name="us-east-1").create_queue(QueueName="jobs")["QueueUrl"]
        settings.queue_backend, settings.sqs_queue_url, settings.aws_region, settings.sqs_wait_seconds = "sqs", url, "us-east-1", 0
        sqs.reset()
        yield url


def test_enqueue_publishes_and_claim_by_id_is_exclusive(c, queue):
    from app.services import jobs
    _, uid = _user(c); farm = _farm(uid)
    job = jobs.enqueue(str(farm["id"]), uid, "synthetic", "healthy", "manual")
    msgs = sqs.receive(1)
    assert len(msgs) == 1 and sqs.parse(msgs[0]) == str(job["id"])
    first = jobs.claim(str(job["id"]))
    assert first and first["status"] == "running"
    assert jobs.claim(str(job["id"])) is None               # a duplicate message cannot start the job twice
    assert sqs.depth()["in_flight"] == 1


def test_publish_failure_does_not_lose_job(c, queue, monkeypatch):
    from app.db import q_one
    from app.services import jobs
    _, uid = _user(c); farm = _farm(uid)
    monkeypatch.setattr(sqs, "client", lambda: (_ for _ in ()).throw(RuntimeError("sqs down")))
    job = jobs.enqueue(str(farm["id"]), uid, "synthetic", "healthy", "manual")
    assert q_one("SELECT status FROM monitor_jobs WHERE id=%s", (job["id"],))["status"] == "queued"
    from app.db import q_exec
    q_exec("UPDATE monitor_jobs SET created_at = now() - interval '5 minutes' WHERE id=%s", (job["id"],))
    assert str(jobs.claim_orphan()["id"]) == str(job["id"])  # reconciler finds it without any message


def test_retry_republishes_with_delay_and_permanent_failure_does_not(c, queue, monkeypatch):
    from app.db import q_one
    from app.services import jobs, orchestrator
    _, uid = _user(c); farm = _farm(uid)
    job = jobs.enqueue(str(farm["id"]), uid, "synthetic", "healthy", "manual")
    sqs.client().purge_queue(QueueUrl=settings.sqs_queue_url)
    claimed = jobs.claim(str(job["id"]))
    monkeypatch.setattr(orchestrator, "run_workflow", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("timeout")))
    jobs.process(claimed)
    row = q_one("SELECT status, error FROM monitor_jobs WHERE id=%s", (job["id"],))
    assert row["status"] == "queued" and "timeout" in row["error"]
    # permanent failure: not retried, not re-published
    monkeypatch.setattr(orchestrator, "non_retryable", lambda e: True)
    from app.db import q_exec
    q_exec("UPDATE monitor_jobs SET run_after=now() WHERE id=%s", (job["id"],))
    jobs.process(jobs.claim(str(job["id"])))
    assert q_one("SELECT status FROM monitor_jobs WHERE id=%s", (job["id"],))["status"] == "failed"


def test_queue_depth_none_when_disabled():
    settings.queue_backend = "database"
    assert sqs.depth() is None and sqs.publish("x") is False


def test_cloud_status_is_honest_and_leaks_no_secrets(c):
    assert c.get("/api/cloud/status").status_code in (401, 403)
    h, uid = _user(c)
    d = c.get("/api/cloud/status", headers=h).json()
    assert d["mode"] == "local" and d["using_aws"] == []                    # default config uses no AWS
    names = {s["name"]: s for s in d["services"]}
    assert names["File storage"]["active"] is False and names["Job queue"]["active"] is False
    assert names["Satellite data (Copernicus)"]["state"] == "not configured"
    blob = str(d).lower()
    for bad in ("password", "secret_key", "agriagent:agriagent", "amazonaws.com/"):
        assert bad not in blob


def test_cloud_status_reflects_configured_backends(c, tmp_path, monkeypatch):
    h, _ = _user(c)
    monkeypatch.setattr(settings, "storage_backend", "local"); monkeypatch.setattr(settings, "local_storage_dir", str(tmp_path)); storage.reset()
    try:
        d = c.get("/api/cloud/status", headers=h).json()
        fs = next(s for s in d["services"] if s["name"] == "File storage")
        assert fs["state"] == "ok" and "local" in fs["detail"]
    finally:
        monkeypatch.undo(); storage.reset()
