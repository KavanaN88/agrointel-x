from __future__ import annotations

from datetime import date, time
from uuid import UUID
from typing import Any, Literal, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator

from .domain import CROPS

Lang = Literal["en", "kn"]
IRRIGATION = ("canal", "borewell", "drip", "sprinkler", "tank", "rainfed")


class RegisterIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    mobile: str = Field(min_length=7, max_length=20, pattern=r"^[0-9+\-\s()]+$")
    password: str = Field(min_length=8, max_length=128)
    preferred_language: Lang = "en"
    address: Optional[str] = Field(default=None, max_length=300)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str


class ProfileIn(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    mobile: Optional[str] = Field(default=None, min_length=7, max_length=20, pattern=r"^[0-9+\-\s()]+$")
    address: Optional[str] = Field(default=None, max_length=300)
    preferred_language: Optional[Lang] = None


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class ForgotIn(BaseModel):
    email: EmailStr


class ResetIn(BaseModel):
    email: EmailStr
    code: str = Field(min_length=6, max_length=6)
    new_password: str = Field(min_length=8, max_length=128)


class FarmIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    boundary: dict[str, Any]
    crop_type: str
    planting_date: date
    expected_harvest_date: Optional[date] = None
    irrigation_type: str = "rainfed"
    soil_ph: Optional[float] = Field(default=None, ge=3, le=10)
    organic_carbon_pct: Optional[float] = Field(default=None, ge=0, le=20)
    nitrogen_kg_ha: Optional[float] = Field(default=None, ge=0, le=2000)
    phosphorus_kg_ha: Optional[float] = Field(default=None, ge=0, le=500)
    potassium_kg_ha: Optional[float] = Field(default=None, ge=0, le=2000)
    sand_pct: Optional[float] = Field(default=None, ge=0, le=100)
    silt_pct: Optional[float] = Field(default=None, ge=0, le=100)
    clay_pct: Optional[float] = Field(default=None, ge=0, le=100)
    soil_moisture_pct: Optional[float] = Field(default=None, ge=0, le=100)
    healthy_threshold: float = Field(default=0.80, gt=0, le=1.2)
    moderate_threshold: float = Field(default=0.55, gt=0, le=1.2)

    @field_validator("crop_type")
    @classmethod
    def _crop(cls, v: str) -> str:
        if v not in CROPS:
            raise ValueError(f"crop_type must be one of {sorted(CROPS)}")
        return v

    @field_validator("irrigation_type")
    @classmethod
    def _irr(cls, v: str) -> str:
        if v not in IRRIGATION:
            raise ValueError(f"irrigation_type must be one of {list(IRRIGATION)}")
        return v


class EarlyRiskIn(BaseModel):
    rain_add: float = Field(default=0, ge=0, le=500)
    water_full: bool = False


class GroundReportIn(BaseModel):
    answers: dict[str, Any]


class PrefsIn(BaseModel):
    inapp: bool = True
    email: bool = True
    sms: bool = True
    push: bool = True
    min_severity: int = Field(default=0, ge=0, le=3)
    quiet_start: Optional[time] = None
    quiet_end: Optional[time] = None


class WhatIfIn(BaseModel):
    preset: Literal["rain", "water", "both"]


class ScenarioIn(BaseModel):
    farm_id: UUID
    preset: Optional[Literal["rain", "water", "both", "delay_irrigation", "inspect"]] = None
    rain_add: Optional[float] = Field(default=None, ge=0, le=300)
    water_full: Optional[bool] = None


class FeedbackIn(BaseModel):
    farm_id: UUID
    investigation_id: Optional[UUID] = None
    hypothesis: Optional[Literal["water", "heat", "nutrient", "pest", "other"]] = None
    verdict: Literal["confirmed", "not_observed", "unsure"]
    note: Optional[str] = Field(default=None, max_length=500)


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    farm_id: Optional[UUID] = None
    lang: Literal["en", "kn"] = "en"
