"""Application errors with stable codes.

Every refusal the backend makes carries a stable ``code`` (``snake_case``) and an HTTP status.
The API layer renders them as ``{"error": {"code": ..., "message": ...}}``.
"""

from __future__ import annotations


def error_body(code: str, message: str) -> dict[str, dict[str, str]]:
    """The one error body shape: ``{"error": {"code": ..., "message": ...}}``."""
    return {"error": {"code": code, "message": message}}


class AppError(Exception):
    """Base class for refusals with a stable error code.

    ``headers`` (optional) are added to the HTTP response, for example ``Retry-After``.
    """

    code: str = "app_error"
    status: int = 400

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status: int | None = None,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.headers = headers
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


class SessionNotOpenError(AppError):
    """The session in the URL is not the one open session (another is open, or none is)."""

    code = "session_not_open"
    status = 409


class SessionAlreadyStartedError(AppError):
    code = "session_already_started"
    status = 409


class NoPlayersError(AppError):
    """Start needs at least one player."""

    code = "no_players"
    status = 409


class PlayersFullError(AppError):
    """The session's ``players`` option count (or the 8-seat maximum) is reached."""

    code = "players_full"
    status = 409


class SeatNotFoundError(NotFoundError):
    """No player sits in this seat of the session."""

    code = "seat_not_found"


class CharacterTakenError(AppError):
    """Another seat of this session already plays this character."""

    code = "character_taken"
    status = 409


class SeatNotPairableError(AppError):
    """A pairing code was asked for a seat with no player, for ``party`` in a per-child session,
    or for a seat in a party session (one shared screen)."""

    code = "seat_not_pairable"
    status = 409


class ChildSeatGoneError(AppError):
    """A child token's seat has no player in its session, or does not fit its view mode."""

    code = "child_seat_gone"
    status = 403


class InvalidRequestError(AppError):
    """A body that is well-formed JSON but asks for something the route cannot do (the same code
    the request-validation handler uses)."""

    code = "invalid_request"
    status = 422


# --- play (Step 5) -------------------------------------------------------------------------------


class SessionNotPlayingError(AppError):
    """Play routes work only while the session is playing (after Start, before End)."""

    code = "session_not_playing"
    status = 409


class CastMemberNotFoundError(NotFoundError):
    """No NPC or enemy of that name is in the scene."""

    code = "cast_member_not_found"


class CastNameTakenError(AppError):
    """An NPC or enemy of that name is already in the scene."""

    code = "cast_name_taken"
    status = 409


class ActionSetNotCurrentError(AppError):
    """The action set is not the one on screen (resolved, replaced, or never shown)."""

    code = "action_set_not_current"
    status = 409


class ActionSetNotForSeatError(AppError):
    """The action set is aimed at another seat."""

    code = "action_set_not_for_seat"
    status = 403


class InvalidChoiceError(AppError):
    """``choice_index`` is not one of the action set's choices."""

    code = "invalid_choice"
    status = 422


# --- pictures (Step 6) ---------------------------------------------------------------------------


class ImageQueueFullError(AppError):
    """Too many picture jobs are open (running or waiting) in the session."""

    code = "image_queue_full"
    status = 409


class ImageNotPendingError(AppError):
    """The picture is not waiting for approval (unknown, already approved or rejected)."""

    code = "image_not_pending"
    status = 409


class NotApprovedError(AppError):
    """A child token asked for a picture that is not its session's approved main picture."""

    code = "not_approved"
    status = 403


class ImageNotFoundError(NotFoundError):
    code = "image_not_found"


class InvalidEventError(AppError):
    code = "invalid_event"
    status = 400


class EventLogCorruptError(AppError):
    code = "event_log_corrupt"
    status = 500


# --- auth ----------------------------------------------------------------------------------------


class AuthRequiredError(AppError):
    """No token was presented."""

    code = "auth_required"
    status = 401


class AuthInvalidError(AppError):
    """The token is malformed, unknown, expired or revoked."""

    code = "auth_invalid"
    status = 401


class AuthScopeForbiddenError(AppError):
    """The token is valid but its scope may not use this route."""

    code = "auth_scope_forbidden"
    status = 403


class PinFormatInvalidError(AppError):
    code = "pin_format_invalid"
    status = 422


class PinNotSetError(AppError):
    code = "pin_not_set"
    status = 412


class PinAlreadySetError(AppError):
    code = "pin_already_set"
    status = 409


class PinSetupLoopbackOnlyError(AppError):
    """PIN setup is accepted only from the host itself (a loopback peer address)."""

    code = "pin_setup_loopback_only"
    status = 403


class PinInvalidError(AppError):
    code = "pin_invalid"
    status = 401


class PinLockedError(AppError):
    """Too many wrong PINs from this client; ``Retry-After`` carries the seconds left."""

    code = "pin_locked"
    status = 423


class PairCodeInvalidError(AppError):
    """The pairing code is wrong, used, expired or for a session that has ended (one code for all,
    so a guess learns nothing about which)."""

    code = "pair_code_invalid"
    status = 401


class PairLockedError(AppError):
    """Too many wrong pairing codes from this client; ``Retry-After`` carries the seconds left."""

    code = "pair_locked"
    status = 423


class PairRateLimitedError(AppError):
    """Too many wrong pairing codes from all clients together; ``Retry-After`` as above."""

    code = "pair_rate_limited"
    status = 429


class PairCodesCancelledError(AppError):
    """Repeated wrong codes cancelled every live code; pairing waits until the parent issues a
    new one."""

    code = "pair_codes_cancelled"
    status = 409


class HostNotAllowedError(AppError):
    """The request's ``Host`` header is not one of the server's own names (DNS rebinding)."""

    code = "host_not_allowed"
    status = 400


class FrontendNotBuiltError(NotFoundError):
    code = "frontend_not_built"
