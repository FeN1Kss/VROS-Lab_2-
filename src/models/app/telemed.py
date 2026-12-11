from dataclasses import dataclass

CHANNELS = ("video", "audio", "chat")
STATUSES = ("scheduled", "in_progress", "completed", "cancelled", "no_show")
FIELDS = ("patient_code", "doctor", "channel", "started_at", "duration_min", "status")

DEFAULT_LIMIT = 20
MAX_LIMIT = 100
MAX_BIGINT = 9223372036854775807


@dataclass(frozen=True)
class ListParams:
    limit: int
    offset: int
    channel: str | None
