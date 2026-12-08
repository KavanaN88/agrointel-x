

import pytest


@pytest.fixture(autouse=True)
def _no_live_satellite_by_default(monkeypatch):
    """Tests must never reach a real satellite service. Tests that exercise a provider set satellite_provider themselves."""
    from app.config import settings
    monkeypatch.setattr(settings, "satellite_provider", "none")
