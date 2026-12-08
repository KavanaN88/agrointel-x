"""Docker healthcheck for the worker: healthy when it has written a heartbeat in the last 2 minutes."""
import os
import sys

import psycopg

try:
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as c:
        r = c.execute("SELECT extract(epoch FROM now()-beat_at) FROM cloud_heartbeats WHERE service='worker'").fetchone()
    sys.exit(0 if r and r[0] < 120 else 1)
except Exception:
    sys.exit(1)
