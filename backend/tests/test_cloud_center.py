"""Cloud Control Center: files, jobs, backups, admin gating. Needs PostgreSQL (like the rest of the suite)."""
import io
import tarfile
import time

import psycopg
import pytest

from app.cloud import backup, events, files
from app.config import settings
from app.db import q_exec, q_one
from tests.test_advisor import client  # noqa: F401
from tests.test_farm_intel import _farm_api
from tests.test_platform import _user

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.4\n" + b"x" * 64
B = "/api/cloud-center"


def _admin(client):
    h = _user(client)
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    q_exec("UPDATE users SET role='admin' WHERE id=%s", (uid,))
    return h


def _up(client, h, name="a.png", data=PNG, ct="image/png", **form):
    return client.post(f"{B}/files", headers=h, files={"file": (name, data, ct)}, data=form)


def test_admin_routes_forbidden_for_farmer(client):
    h = _user(client)
    for path in ("/overview", "/backups", "/events", "/settings", "/monitoring/history"):
        assert client.get(B + path, headers=h).status_code == 403
    assert client.post(B + "/backups", headers=h, json={"kind": "full"}).status_code == 403
    assert client.get(B + "/me", headers=h).json()["admin"] is False
    assert client.get(B + "/files").status_code in (401, 403)


def test_upload_list_preview_download(client):
    h = _user(client)
    r = _up(client, h)
    assert r.status_code == 201, r.text
    f = r.json()
    assert "storage_key" not in f and f["category"]
    assert client.get(f"{B}/files", headers=h).json()["total"] >= 1
    c = client.get(f"{B}/files/{f['id']}/content", headers=h)
    assert c.content == PNG and c.headers["x-content-type-options"] == "nosniff" and c.headers["content-disposition"].startswith("inline")
    d = client.get(f"{B}/files/{f['id']}/content?download=true", headers=h)
    assert d.status_code == 200 and d.content == PNG
    assert client.post(f"{B}/files/{f['id']}/verify", headers=h).json()["ok"] is True


def test_validation_and_duplicate(client):
    h = _user(client)
    assert _up(client, h, "evil.png", b"MZ\x90\x00not an image", "image/png").status_code in (400, 415, 422)
    assert _up(client, h, "empty.png", b"", "image/png").status_code in (400, 415, 422)
    a = _up(client, h, "x.png", PNG + b"1").json()
    b = _up(client, h, "y.png", PNG + b"1").json()
    assert b["id"] == a["id"] and b["duplicate"] is True


def test_farmer_isolation_and_farm_ownership(client):
    h1, h2 = _user(client), _user(client)
    f = _up(client, h1).json()
    assert client.get(f"{B}/files/{f['id']}", headers=h2).status_code == 404
    assert client.get(f"{B}/files/{f['id']}/content", headers=h2).status_code == 404
    assert client.delete(f"{B}/files/{f['id']}", headers=h2).status_code == 404
    farm = _farm_api(client, h1)
    assert _up(client, h2, "z.png", PNG + b"z", farm_id=farm).status_code == 404
    assert _up(client, h1, "z.png", PNG + b"z", farm_id=farm).status_code == 201


def test_trash_restore_purge(client):
    h = _user(client)
    f = _up(client, h, "t.png", PNG + b"t").json()
    assert client.delete(f"{B}/files/{f['id']}?permanent=true", headers=h).status_code in (400, 409)   # only trashed
    assert client.delete(f"{B}/files/{f['id']}", headers=h).status_code == 200
    assert client.get(f"{B}/files?status=trashed", headers=h).json()["total"] == 1
    assert client.post(f"{B}/files/{f['id']}/restore", headers=h).status_code == 200
    client.delete(f"{B}/files/{f['id']}", headers=h)
    assert client.delete(f"{B}/files/{f['id']}?permanent=true", headers=h).status_code == 200
    assert client.get(f"{B}/files/{f['id']}", headers=h).status_code == 404


def test_tamper_detected(client):
    h = _user(client)
    f = _up(client, h, "tamper.pdf", PDF, "application/pdf").json()
    row = q_one("SELECT * FROM cloud_files WHERE id=%s", (f["id"],))
    files.backend().put(row["storage_key"], PDF + b"changed", row["content_type"]) if hasattr(files.backend(), "put") else None
    res = client.post(f"{B}/files/{f['id']}/verify", headers=h).json()
    assert res["ok"] is False


def test_quota(client, monkeypatch):
    h = _user(client)
    events.put("storage_quota_mb", 10, None)
    try:
        r = _up(client, h, "big.pdf", PDF + b"0" * (11 * 1024 * 1024), "application/pdf")
        assert r.status_code in (400, 413, 507)
    finally:
        events.put("storage_quota_mb", 1024, None)


def test_usage_and_export(client):
    h = _user(client)
    _up(client, h, "u.png", PNG + b"u")
    u = client.get(f"{B}/storage/usage", headers=h).json()
    assert u["quota"] and "categories" in u
    z = client.get(f"{B}/export", headers=h)
    assert z.status_code == 200 and z.content[:2] == b"PK"


def test_jobs_isolated(client):
    h1, h2 = _user(client), _user(client)
    assert client.get(f"{B}/jobs", headers=h1).status_code == 200
    s = client.get(f"{B}/jobs/stats", headers=h1).json()
    assert isinstance(s, dict)
    assert client.get(f"{B}/jobs/00000000-0000-0000-0000-000000000000", headers=h2).status_code == 404
    assert client.post(f"{B}/jobs/00000000-0000-0000-0000-000000000000/retry", headers=h2).status_code == 404


def test_settings_validation(client):
    a = _admin(client)
    assert client.put(f"{B}/settings", headers=a, json={"key": "backup_schedule", "value": "hourly"}).status_code == 422
    assert client.put(f"{B}/settings", headers=a, json={"key": "backup_keep", "value": 0}).status_code == 422
    assert client.put(f"{B}/settings", headers=a, json={"key": "backup_keep", "value": 5}).status_code == 200
    assert "5" in str(client.get(f"{B}/settings", headers=a).json())
    events.put("backup_keep", 7, None)


def test_overview_real_values(client):
    a = _admin(client)
    o = client.get(f"{B}/overview", headers=a).json()
    assert o["cards"]["users"] == q_one("SELECT count(*) n FROM users")["n"]
    names = {s["name"]: s for s in o["services"]}
    assert names["Redis"]["state"] == "not_used" and "LOCAL" in o["environment"]
    assert client.get(f"{B}/monitoring/history?hours=1", headers=a).status_code == 200
    assert client.get(f"{B}/events", headers=a).status_code == 200


@pytest.mark.skipif(not backup.tools_status()["pg_dump"]["available"], reason="pg_dump not installed")
def test_backup_verify_tamper_download_and_scratch_restore(client, tmp_path):
    a = _admin(client)
    r = client.post(f"{B}/backups", headers=a, json={"kind": "full"})
    assert r.status_code == 202, r.text
    bid = r.json()["id"]
    for _ in range(120):
        d = client.get(f"{B}/backups/{bid}", headers=a).json()
        if d["status"] != "running":
            break
        time.sleep(1)
    assert d["status"] == "completed", d
    assert client.post(f"{B}/backups/{bid}/verify", headers=a).json()["ok"] is True
    dl = client.get(f"{B}/backups/{bid}/download", headers=a)
    assert dl.status_code == 200 and dl.content[:2] == b"\x1f\x8b"
    # wrong confirmation word never starts a restore
    assert client.post(f"{B}/backups/{bid}/restore", headers=a, json={"confirm": "yes"}).status_code == 422
    # restore into a scratch database (never the live one)
    base = settings.database_url.rsplit("/", 1)[0]
    with psycopg.connect(base + "/postgres", autocommit=True) as c:
        c.execute("DROP DATABASE IF EXISTS agri_test_rt")
        c.execute("CREATE DATABASE agri_test_rt")
    scratch = base + "/agri_test_rt"
    try:
        with psycopg.connect(scratch, autocommit=True) as c:
            c.execute("CREATE EXTENSION IF NOT EXISTS postgis")
            c.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
        rs = backup.start_restore(bid, "RESTORE", None, target_url=scratch, wait=True)
        assert rs["status"] == "completed", rs
        with psycopg.connect(scratch) as c:
            assert c.execute("select count(*) from users").fetchone()[0] >= 1
    finally:
        with psycopg.connect(base + "/postgres", autocommit=True) as c:
            c.execute("DROP DATABASE IF EXISTS agri_test_rt WITH (FORCE)")
    # tamper with the archive -> verification fails
    row = q_one("SELECT * FROM cloud_backups WHERE id=%s", (bid,))
    p = backup.path_of(row)
    with open(p, "ab") as fh:
        fh.write(b"tamper")
    assert client.post(f"{B}/backups/{bid}/verify", headers=a).json()["ok"] is False
    assert client.delete(f"{B}/backups/{bid}", headers=a).status_code == 200


def test_backup_export_rejects_bad_dir(client):
    a = _admin(client)
    assert client.post(f"{B}/backups/00000000-0000-0000-0000-000000000000/export", headers=a, json={"target_dir": "/tmp"}).status_code == 404


def test_report_pdf_is_kept_in_storage(client):
    h = _user(client)
    farm = _farm_api(client, h)
    r = client.get(f"/api/farms/{farm}/report.pdf", headers=h)
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    lst = client.get(f"{B}/files?category=pdf_reports&farm_id={farm}", headers=h).json()
    assert lst["total"] == 1 and lst["items"][0]["category"] == "pdf_reports" and lst["items"][0]["source"] == "generated"


# ---------------------------------------------------------------- round 2
def test_round2_admin_only(client):
    h = _user(client)
    for p in ("/pipeline", "/integrations", "/database", "/security", "/audit", "/explorer/farms"):
        assert client.get(B + p, headers=h).status_code == 403, p
    assert client.post(B + "/integrations/weather/test", headers=h).status_code == 403


def test_pipeline_and_database_real_counts(client):
    a = _admin(client)
    p = client.get(f"{B}/pipeline", headers=a).json()
    st = {s["key"]: s for s in p["stages"]}
    assert st["satellite"]["count"] == q_one("SELECT count(*) n FROM satellite_observations")["n"]
    assert st["weather"]["count"] == q_one("SELECT count(*) n FROM weather_daily")["n"]
    d = client.get(f"{B}/database", headers=a).json()
    assert d["missing_tables"] == [] and any(t["name"] == "cloud_files" for t in d["tables"])


def test_explorer_rows_csv_and_unknown_dataset(client):
    a = _admin(client)
    farm = _farm_api(client, a)
    s = client.get(f"{B}/explorer/{farm}", headers=a).json()
    assert s["farm"]["id"] == farm and {d["dataset"] for d in s["datasets"]} >= {"weather_daily", "agent_runs"}
    assert client.get(f"{B}/explorer/{farm}/weather_daily", headers=a).json()["total"] == 0
    assert client.get(f"{B}/explorer/{farm}/users", headers=a).status_code == 404            # whitelist only
    assert client.get(f"{B}/explorer/{farm}/weather_daily/csv", headers=a).status_code == 200


def test_integrations_honest_and_no_secrets(client, monkeypatch):
    a = _admin(client)
    monkeypatch.setattr(settings, "llm_api_key", "")
    r = client.get(f"{B}/integrations", headers=a)
    items = {i["key"]: i for i in r.json()["items"]}
    assert items["llm"]["configured"] is False and "not configured" in items["llm"]["detail"].lower()
    assert items["redis"]["configured"] is False
    assert settings.jwt_secret not in r.text
    assert client.post(f"{B}/integrations/llm/test", headers=a).status_code == 404            # not configured -> not testable
    assert client.post(f"{B}/integrations/storage/test", headers=a).json()["ok"] is True


def test_security_and_audit_trail(client):
    a = _admin(client)
    client.put(f"{B}/settings", headers=a, json={"key": "backup_keep", "value": 7})
    s = client.get(f"{B}/security", headers=a).json()
    assert s["admins"] and "last_24h" in s and settings.jwt_secret not in str(s)
    items = client.get(f"{B}/audit?event=cloud.settings", headers=a).json()["items"]
    assert items and items[0]["event"] == "cloud.settings.change"
