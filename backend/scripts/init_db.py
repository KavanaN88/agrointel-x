"""Applies database/schema.sql to the database in DATABASE_URL (safe to run more than once)."""
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import settings  # noqa: E402

schema = Path(__file__).resolve().parents[2] / "database" / "schema.sql"
with psycopg.connect(settings.database_url, autocommit=True) as conn:
    try:
        conn.execute("CREATE EXTENSION IF NOT EXISTS postgis")
        conn.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    except psycopg.Error as e:
        sys.exit(f"Could not enable PostGIS: {e}\nInstall PostgreSQL with PostGIS (StackBuilder on Windows) or use docker compose.")
    conn.execute(schema.read_text(encoding="utf-8"))
print("Database schema is ready.")
