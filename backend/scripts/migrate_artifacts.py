"""Moves images that are still stored in PostgreSQL (bytea) into the configured object storage.
Usage:  STORAGE_BACKEND=s3 S3_BUCKET_NAME=... python scripts/migrate_artifacts.py [--delete-db-copy] [--limit N]
Safe to re-run: each row is uploaded, verified (the object must exist), and only then updated. The bytea column is
cleared only when --delete-db-copy is given, so you can verify the site first and reclaim database space afterwards."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db  # noqa: E402
from app.cloud import storage  # noqa: E402
from app.config import settings  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--delete-db-copy", action="store_true")
ap.add_argument("--limit", type=int, default=1000)
args = ap.parse_args()

st = storage.get_storage()
if st is None:
    sys.exit("Set STORAGE_BACKEND to s3 or local first (it is 'database' now).")
db.init_pool()
rows = db.q_all("""SELECT id, farm_id, (ndvi_png IS NOT NULL) AS has_png, (geotiff IS NOT NULL) AS has_tif FROM satellite_observations
                   WHERE (ndvi_png IS NOT NULL OR geotiff IS NOT NULL) AND (ndvi_png_key IS NULL OR geotiff_key IS NULL)
                   ORDER BY created_at LIMIT %s""", (args.limit,))
done = 0
for r in rows:
    oid, fid = str(r["id"]), str(r["farm_id"])
    for kind, ctype, flag in (("ndvi_png", "image/png", "has_png"), ("geotiff", "image/tiff", "has_tif")):
        if not r[flag]:
            continue
        data = db.q_one(f"SELECT {kind} AS d FROM satellite_observations WHERE id=%s", (oid,))["d"]
        key = storage.observation_key(fid, oid, kind)
        st.put(key, bytes(data), ctype)
        if not st.exists(key):
            sys.exit(f"upload verification failed for {key}")
        db.q_exec(f"UPDATE satellite_observations SET {kind}_key=%s, storage_backend=%s WHERE id=%s", (key, st.name, oid))
        if args.delete_db_copy:
            db.q_exec(f"UPDATE satellite_observations SET {kind}=NULL WHERE id=%s", (oid,))
    done += 1
print(f"Migrated {done} observation(s) to {st.name} storage" + (" and cleared the database copies." if args.delete_db_copy else "."))
