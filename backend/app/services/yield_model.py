"""Yield PREDICTION model interface.

No trained, validated yield model is shipped, so `status()` reports `not_configured` and `predict()` refuses. Nothing in the app may show a
predicted yield unless a validated model is plugged in here with recorded validation metrics. Historical averages are NOT predictions and are
always labelled as the farmer's own previous harvests.

To integrate a model later: implement `predict(farm, features)` to return
  {"predicted_kg": float, "yield_kg_ha": float, "low_kg_ha": float, "high_kg_ha": float, "model_version": str, "predicted_on": iso-date, "sources": [..]}
and make `status()` return {"status": "ready", "model_version": ..., "validation": {...}} only when validation results exist."""
from __future__ import annotations

from ..config import settings


class ModelNotConfigured(RuntimeError):
    pass


def status() -> dict:
    d = (getattr(settings, "yield_model_dir", "") or "").strip()
    if not d:
        return {"status": "not_configured", "detail": "No trained yield-prediction model is connected. Only baselines from your recorded harvests are shown."}
    return {"status": "not_configured", "detail": "A model directory is set but this build has no validated inference adapter for it, so it is not used."}


def predict(farm: dict, features: dict) -> dict:
    raise ModelNotConfigured("No validated yield model is connected.")
