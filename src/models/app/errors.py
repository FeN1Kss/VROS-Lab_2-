from dataclasses import dataclass


@dataclass(frozen=True)
class FieldError:
    field: str
    message: str


class ValidationFailed(Exception):
    def __init__(self, details: list[FieldError]):
        super().__init__("validation failed")
        self.details = details


class NotFound(Exception):
    def __init__(self, session_id: str):
        super().__init__(session_id)
        self.session_id = session_id
