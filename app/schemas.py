from __future__ import annotations

import uuid
from datetime import date
from typing import Optional

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)


class ProfileData(BaseModel):
    use_case: Optional[str] = None       # e.g. キャンプ, ファミリー, 通勤
    priority: Optional[str] = None      # e.g. 荷室, 燃費, 4WD
    budget_max: Optional[int] = None    # in 万円


class SimulateRequest(BaseModel):
    vehicle_id: uuid.UUID
    down_payment: int = Field(default=0, ge=0)       # 万円
    trade_in_value: int = Field(default=0, ge=0)     # 万円


class AppointmentRequest(BaseModel):
    vehicle_id: uuid.UUID
    store_id: int
    preferred_date: date
    name: str = Field(..., min_length=1, max_length=100)
    phone: str = Field(..., min_length=1, max_length=20)


class VehicleOut(BaseModel):
    id: uuid.UUID
    make: str
    model: str
    year: int
    price: int
    body_type: str
    drive_type: str
    cargo_volume: int
    fuel_efficiency: float
    tags: list[str]
    ai_description: str
    image_url: str

    class Config:
        from_attributes = True


class StoreOut(BaseModel):
    id: int
    name: str
    address: str

    class Config:
        from_attributes = True


class AppointmentOut(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    name: str
    phone: str
    store_id: int
    preferred_date: date
    context_summary: str

    class Config:
        from_attributes = True
