"""Usage: python scripts/make_admin.py you@example.com   -> gives that (already registered) account the admin role."""
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import settings  # noqa: E402

if len(sys.argv) != 2:
    sys.exit(__doc__)
with psycopg.connect(settings.database_url, autocommit=True) as c:
    n = c.execute("UPDATE users SET role='admin' WHERE lower(email)=lower(%s)", (sys.argv[1],)).rowcount
print("Done: administrator role granted." if n else "No registered user with that e-mail. Register first, then run this again.")
