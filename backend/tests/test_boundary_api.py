"""Backend is the authority for farm boundaries: validates independently of the browser and computes the PostGIS area."""
import datetime as dt
import time

import numpy as np
import pytest

from app.services import processing

BASE = {"name": "B", "crop_type": "ragi", "irrigation_type": "rainfed", "planting_date": str(dt.date.today() - dt.timedelta(days=40))}


def ring(*pts):  # pts as (lat, lng)
    r = [[lo, la] for la, lo in pts]
    return {"type": "Polygon", "coordinates": [r + [r[0]]]}


GOOD = ring((12.30, 76.60), (12.30, 76.605), (12.304, 76.605), (12.304, 76.60))


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from app.config import settings
    from app.main import app
    settings.scheduler_enabled = False
    settings.worker_enabled = False
    try:
        with TestClient(app) as c:
            c.get("/api/health").raise_for_status()
            yield c
    except Exception as e:
        pytest.skip(f"API/PostgreSQL not available: {e}")


@pytest.fixture(scope="module")
def h(client):
    r = client.post("/api/auth/register", json={"full_name": "T U", "email": f"b{time.time_ns()}@example.com", "mobile": "9876543210", "password": "Farm@1234"})
    j = r.json()
    return {"Authorization": f"Bearer {j.get('access_token') or j['tokens']['access_token']}"}


def post(client, h, boundary):
    return client.post("/api/farms", headers=h, json={**BASE, "boundary": boundary})


def test_valid_boundary_area_is_geodesic(client, h):
    r = post(client, h, GOOD)
    assert r.status_code == 201, r.text
    assert abs(r.json()["area_ha"] - 24.0675) / 24.0675 < 0.005     # pyproj WGS84 reference 240674.9 m2


@pytest.mark.parametrize("name,b", [
    ("self_intersecting", ring((0, 0), (1, 1), (0, 1), (1, 0))),
    ("two_points", {"type": "Polygon", "coordinates": [[[76.6, 12.3], [76.7, 12.3], [76.6, 12.3]]]}),
    ("latitude_out_of_range", ring((95, 76), (12, 76), (12, 77))),
    ("longitude_out_of_range", ring((12, 190), (12, 76), (13, 77))),
    ("zero_area_collinear", ring((12, 76), (12, 76.001), (12, 76.002))),
    ("too_small", ring((12, 76), (12, 76.00001), (12.00001, 76.00001), (12.00001, 76))),
    ("too_large", ring((12, 76), (12, 78), (14, 78), (14, 76))),
    ("not_polygon", {"type": "Point", "coordinates": [76, 12]}),
])
def test_bad_boundaries_rejected_with_422(client, h, name, b):
    r = post(client, h, b)
    assert r.status_code == 422, f"{name}: {r.status_code} {r.text}"


def test_requires_login(client):
    assert client.get("/api/observations/00000000-0000-0000-0000-000000000000/stress.png").status_code == 401


def test_unknown_observation_is_404(h, client):
    assert client.get("/api/observations/00000000-0000-0000-0000-000000000000/stress.png", headers=h).status_code == 404


def test_stress_png_render():
    from PIL import Image
    import io
    stress = np.zeros((10, 12), dtype=bool)
    stress[2:5, 3:6] = True
    png = processing.render_stress_png(np.packbits(stress.ravel()).tobytes(), [10, 12])
    im = Image.open(io.BytesIO(png))
    assert im.size == (60, 50)                    # scale = ceil(60/12) = 5, same rule as the NDVI PNG
