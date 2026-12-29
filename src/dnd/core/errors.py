"""Application errors with stable codes.

Every refusal the backend makes carries a stable ``code`` (``snake_case``) and an HTTP status.
The API layer renders them as ``{"error": {"code": ..., "message": ...}}``.
"""

from __future__ import annotations


class AppError(Exception):
    """Base class for refusals with a stable error code."""

    code: str = "app_error"
    status: int = 400

    def __init__(self, message: str, *, code: str | None = None, status: int | None = None):
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status is not None:
            self.status = status


class InvalidIdError(AppError):
    code = "invalid_id"
    status = 400


class PathOutsideDataError(AppError):
    code = "path_outside_data"
    status = 400


class InvalidNameError(AppError):
    code = "invalid_name"
    status = 422


class NotFoundError(AppError):
    code = "not_found"
    status = 404


class CampaignNotFoundError(NotFoundError):
    code = "campaign_not_found"


class SessionNotFoundError(NotFoundError):
    code = "session_not_found"


class NoOpenSessionError(NotFoundError):
    code = "no_open_session"


class SessionAlreadyOpenError(AppError):
    code = "session_already_open"
    status = 409


class SessionEndedError(AppError):
    code = "session_ended"
    status = 409


class InvalidEventError(AppError):
    code = "invalid_event"
    status = 400


class EventLogCorruptError(AppError):
    code = "event_log_corrupt"
    status = 500
