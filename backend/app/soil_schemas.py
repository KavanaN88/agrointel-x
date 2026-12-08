"""Request / response schemas for /api/soil/*. Parameter names follow the product spec (soil_ph, salinity_ec, ...)."""
from __future__ import annotations

from datetime import date
from typing import Any, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

ParameterT = Literal["soil_ph", "salinity_ec", "organic_carbon", "available_nitrogen", "available_phosphorus", "available_potassium", "soil_moisture",
                     "sand_percentage", "silt_percentage", "clay_percentage", "texture_class", "drainage"]
SourceT = Literal["laboratory_report", "calibrated_sensor", "sensor_measurement", "validated_ml_prediction", "preliminary_image_analysis", "external_database", "manual_entry", "unknown"]


class MeasurementIn(BaseModel):
    parameter: ParameterT
    value: Optional[float] = None
    text: Optional[str] = Field(None, max_length=40)
    unit: Optional[str] = Field(None, max_length=30)
    source: SourceT = "manual_entry"
    method: Optional[str] = Field(None, max_length=60)
    measured_at: Optional[date] = None
    calibration: Optional[dict[str, Any]] = Field(None, description="Sensor calibration record, e.g. {'device': 'X', 'calibrated_on': '2026-09-01'}")


class ValidateIn(BaseModel):
    measurements: list[MeasurementIn] = Field(max_length=60)


class ApplyIn(BaseModel):
    farm_id: UUID
    analysis_id: Optional[UUID] = None
    confirm: bool = Field(..., description="Must be true: the farmer has reviewed the values")
    measurements: list[MeasurementIn] = Field(max_length=40)
    tested_on: Optional[date] = None
    lab_name: Optional[str] = Field(None, max_length=120)
    sample_identifier: Optional[str] = Field(None, max_length=60)
    notes: Optional[str] = Field(None, max_length=500)
    color_category: Optional[str] = Field(None, max_length=30, description="Farmer's correction of the detected visual colour category")


class RecommendIn(BaseModel):
    farm_id: Optional[UUID] = None
    sample_id: Optional[UUID] = None
    season: Optional[Literal["kharif", "rabi", "summer"]] = None
    irrigation: Optional[Literal["rainfed", "canal", "borewell", "drip", "sprinkler", "tank"]] = None
    rainfall_mm: Optional[float] = Field(None, ge=0, le=6000)
    mean_temp_c: Optional[float] = Field(None, ge=-10, le=50)
    measurements: list[MeasurementIn] = Field(default_factory=list, max_length=40)


class ParamResult(BaseModel):
    parameter: str
    label: str
    value: Optional[float] = None
    text: Optional[str] = None
    unit: Optional[str] = None
    source: str
    confidence: Optional[float] = None
    status: str
    explanation: str
    validation_status: str
    requires_confirmation: bool
    original_value: Optional[float] = None
    original_unit: Optional[str] = None
    method: Optional[str] = None
    flags: list[str] = []
    needs_review: bool = False
