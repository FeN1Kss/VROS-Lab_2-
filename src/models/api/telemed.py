from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SessionIn(BaseModel):
    patient_code: str
    doctor: str
    channel: str
    started_at: datetime
    duration_min: int
    status: str


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    patient_code: str
    doctor: str
    channel: str
    started_at: datetime
    duration_min: int
    status: str


class SessionPage(BaseModel):
    items: list[SessionOut]
    total: int
    limit: int
    offset: int


class FieldErrorOut(BaseModel):
    field: str
    message: str


class ValidationErrorOut(BaseModel):
    error: str = "validation_error"
    details: list[FieldErrorOut]


class NotFoundOut(BaseModel):
    error: str = "not_found"
    message: str


class HealthOut(BaseModel):
    status: str
    reason: str | None = None
