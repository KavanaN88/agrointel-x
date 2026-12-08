from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .db import q_one
from .security import decode_access_token

bearer = HTTPBearer(auto_error=False)


def current_user(cred: HTTPAuthorizationCredentials = Depends(bearer)) -> dict:
    if cred is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    claims = decode_access_token(cred.credentials)
    if not claims:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired")
    row = q_one("""SELECT u.id, u.full_name, u.email, u.mobile, u.address, u.preferred_language, u.role, u.created_at
                   FROM refresh_tokens t JOIN users u ON u.id = t.user_id
                   WHERE t.id=%s AND t.user_id=%s AND t.revoked_at IS NULL AND t.expires_at > now() AND u.is_active""",
                (claims["sid"], claims["sub"]))
    if not row:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session ended")
    return {**row, "sid": claims["sid"]}


def own_farm(farm_id: UUID, user: dict = Depends(current_user)) -> dict:
    row = q_one("SELECT *, ST_AsGeoJSON(boundary) AS boundary_geojson FROM farms WHERE id=%s AND user_id=%s", (str(farm_id), user["id"]))
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Farm not found")
    return row


_hits: dict = {}


def rate_limit(name: str, limit: int, window_s: int = 60):
    """Simple in-memory per-user limiter (single process). Use a shared store such as Redis if you run many API processes."""
    import time

    def dep(user: dict = Depends(current_user)) -> dict:
        now, key = time.monotonic(), (name, str(user["id"]))
        hits = [t for t in _hits.get(key, []) if now - t < window_s]
        if len(hits) >= limit:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests, please wait a moment")
        _hits[key] = hits + [now]
        return user
    return dep
