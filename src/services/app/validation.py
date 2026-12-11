from datetime import datetime, timezone
from typing import Any, Mapping

from src.models.api.telemed import SessionIn
from src.models.app.errors import FieldError, NotFound, ValidationFailed
from src.models.app.telemed import (
    CHANNELS,
    DEFAULT_LIMIT,
    FIELDS,
    MAX_BIGINT,
    MAX_LIMIT,
    STATUSES,
    ListParams,
)


def _text(raw: Mapping[str, Any], field: str, max_len: int, errors: list[FieldError]) -> str | None:
    if field not in raw:
        errors.append(FieldError(field, "обов'язкове поле відсутнє"))
        return None
    value = raw[field]
    if not isinstance(value, str):
        errors.append(FieldError(field, "має бути рядком"))
        return None
    if not 1 <= len(value) <= max_len:
        errors.append(FieldError(field, f"довжина має бути від 1 до {max_len} символів, отримано {len(value)}"))
        return None
    return value


def _choice(raw: Mapping[str, Any], field: str, allowed: tuple[str, ...], errors: list[FieldError]) -> str | None:
    if field not in raw:
        errors.append(FieldError(field, "обов'язкове поле відсутнє"))
        return None
    value = raw[field]
    if not isinstance(value, str) or value not in allowed:
        errors.append(FieldError(field, f"допустимі значення: {', '.join(allowed)}"))
        return None
    return value


def validate_session(raw: Any) -> SessionIn:
    if not isinstance(raw, dict):
        raise ValidationFailed([FieldError("body", "тіло запиту має бути JSON-об'єктом")])

    errors: list[FieldError] = []

    for key in raw:
        if key == "id":
            errors.append(FieldError("id", "ідентифікатор генерує сервіс, клієнт його не передає"))
        elif key not in FIELDS:
            errors.append(FieldError(str(key), "невідоме поле"))

    patient_code = _text(raw, "patient_code", 64, errors)
    doctor = _text(raw, "doctor", 128, errors)
    channel = _choice(raw, "channel", CHANNELS, errors)
    status = _choice(raw, "status", STATUSES, errors)

    started_at: datetime | None = None
    if "started_at" not in raw:
        errors.append(FieldError("started_at", "обов'язкове поле відсутнє"))
    elif not isinstance(raw["started_at"], str):
        errors.append(FieldError("started_at", "має бути рядком у форматі ISO 8601 з часовим поясом"))
    else:
        try:
            parsed = datetime.fromisoformat(raw["started_at"])
        except ValueError:
            errors.append(FieldError("started_at", "невірний формат, очікується ISO 8601 з часовим поясом"))
        else:
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                errors.append(FieldError("started_at", "відсутній часовий пояс"))
            else:
                started_at = parsed.astimezone(timezone.utc)

    duration_min: int | None = None
    if "duration_min" not in raw:
        errors.append(FieldError("duration_min", "обов'язкове поле відсутнє"))
    else:
        value = raw["duration_min"]
        if isinstance(value, bool) or not isinstance(value, int):
            errors.append(FieldError("duration_min", "має бути цілим числом"))
        elif not 1 <= value <= 90:
            errors.append(FieldError("duration_min", f"має бути від 1 до 90 хвилин, отримано {value}"))
        else:
            duration_min = value

    if errors:
        raise ValidationFailed(errors)

    return SessionIn(
        patient_code=patient_code,
        doctor=doctor,
        channel=channel,
        started_at=started_at,
        duration_min=duration_min,
        status=status,
    )


def _query_int(params: Mapping[str, str], name: str, default: int, low: int, high: int | None, errors: list[FieldError]) -> int:
    if name not in params:
        return default
    text = params[name]
    try:
        value = int(text)
    except ValueError:
        errors.append(FieldError(name, f"має бути цілим числом, отримано '{text}'"))
        return default
    if value < low or (high is not None and value > high):
        bound = f"від {low} до {high}" if high is not None else f"не менше {low}"
        errors.append(FieldError(name, f"має бути {bound}, отримано {value}"))
        return default
    return value


def validate_list_params(params: Mapping[str, str]) -> ListParams:
    errors: list[FieldError] = []
    limit = _query_int(params, "limit", DEFAULT_LIMIT, 1, MAX_LIMIT, errors)
    offset = _query_int(params, "offset", 0, 0, None, errors)
    channel = params.get("channel")
    if channel is not None and channel not in CHANNELS:
        errors.append(FieldError("channel", f"допустимі значення: {', '.join(CHANNELS)}"))
    if errors:
        raise ValidationFailed(errors)
    return ListParams(limit, offset, channel)


def parse_id(raw: str) -> int:
    if not raw.isascii() or not raw.isdigit():
        raise NotFound(raw)
    value = int(raw)
    if value > MAX_BIGINT:
        raise NotFound(raw)
    return value
