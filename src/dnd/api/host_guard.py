"""Host-header allow-list: refuse a request addressed to any name but the server's own.

A page on another site can make a browser on the host computer send requests to
``127.0.0.1`` under the attacker's own name (DNS rebinding); the browser then sends that name in
``Host``. Checking ``Host`` against the server's own names before any route runs closes that
path, including the first-run ``/api/auth/pin/setup`` window.

Allowed ``Host`` values, compared case-insensitively:

* ``localhost``, ``127.0.0.1`` and ``[::1]`` with the server's port;
* the same three loopback names with the Vite dev server port (``DND_DEV_PORT``): the dev proxy
  forwards the browser's ``Host`` unchanged. The dev port is never allowed with any other name;
* the configured LAN address (``DND_LAN_IP``) with the server's port;
* the bind address itself with the port, when it is a specific IP address (not ``0.0.0.0``/``::``);
* each of the above without a port only when its port is the scheme default (80; no HTTPS here).

A wildcard bind (``0.0.0.0``, ``::``) or a hostname bind adds no LAN name, so LAN devices are
refused until ``DND_LAN_IP`` is set; :func:`lan_access_warning` says so at startup.

Anything else (including a missing or repeated ``Host``) gets 400 ``host_not_allowed`` with the
normal error body; a WebSocket handshake is closed with policy-violation code 1008.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from typing import Final

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocketClose

from dnd.core.bind_guard import LOOPBACK_HOSTS
from dnd.core.errors import HostNotAllowedError, error_body

DEFAULT_HTTP_PORT: Final = 80
WS_POLICY_VIOLATION: Final = 1008
_MESSAGE: Final = "this server only answers requests addressed to its own names"


def _ip_literal(value: str | None) -> str | None:
    """``value`` as it appears in a ``Host`` header when it is a specific IP address."""
    if value is None:
        return None
    try:
        ip = ipaddress.ip_address(value.strip().strip("[]"))
    except ValueError:
        return None
    if ip.is_unspecified:
        return None
    return f"[{ip.compressed}]" if ip.version == 6 else ip.compressed


# The ``Host`` header spellings of the one loopback-name set (``core/bind_guard.py``): an IPv6
# address is bracketed there (``[::1]``), names and IPv4 addresses are unchanged.
LOOPBACK_NAMES: Final = tuple(sorted(_ip_literal(name) or name for name in LOOPBACK_HOSTS))


def _with_port(names: Iterable[str], port: int) -> set[str]:
    names = list(names)
    hosts = {f"{name}:{port}" for name in names}
    if port == DEFAULT_HTTP_PORT:
        hosts.update(names)
    return hosts


def allowed_hosts(
    port: int, *, lan_ip: str | None, bind_host: str | None, dev_port: int | None = None
) -> frozenset[str]:
    """Every ``Host`` header value the server accepts (lowercase).

    ``dev_port`` (the Vite dev server port) is paired with the loopback names only.
    """
    names = list(LOOPBACK_NAMES)
    for extra in (_ip_literal(lan_ip), _ip_literal(bind_host)):
        if extra is not None and extra not in names:
            names.append(extra)
    allowed = _with_port(names, port)
    if dev_port is not None:
        allowed |= _with_port(LOOPBACK_NAMES, dev_port)
    return frozenset(allowed)


def allowed_origins(hosts: Iterable[str]) -> frozenset[str]:
    """The WebSocket ``Origin`` allow-list: ``http://`` + each value of :func:`allowed_hosts`.

    Derived, never hand-kept: a page served under an allowed ``Host`` (the built frontend on the
    server port, the Vite dev server on the dev port, the LAN address) has exactly that origin.
    No ``https://`` origins: the app has no TLS.
    """
    return frozenset(f"http://{host}" for host in hosts)


def lan_access_warning(bind_host: str | None, lan_ip: str | None) -> str | None:
    """A startup warning when the server listens beyond loopback but no LAN name is allowed.

    That is a wildcard (``0.0.0.0``, ``::``) or hostname bind with ``DND_LAN_IP`` unset: every
    LAN device would get 400 ``host_not_allowed`` with nothing saying why. ``None`` otherwise
    (loopback, a specific IP bind, a configured LAN address, or an unknown bind).
    """
    if bind_host is None or lan_ip is not None or bind_host in LOOPBACK_HOSTS:
        return None
    if _ip_literal(bind_host) is not None:
        return None
    return (
        f"listening on {bind_host!r} but DND_LAN_IP is not set: devices on the home network "
        "will be refused (400 host_not_allowed) until DND_LAN_IP is set to this computer's "
        "LAN address"
    )


def _host_header(headers: Iterable[tuple[bytes, bytes]]) -> str | None:
    """The single ``Host`` header value, or ``None`` when it is missing or repeated."""
    values = [value for name, value in headers if name.lower() == b"host"]
    if len(values) != 1:
        return None
    try:
        return values[0].decode("ascii").lower()
    except UnicodeDecodeError:
        return None


class HostAllowListMiddleware:
    """Pure ASGI middleware: runs before routing for HTTP and WebSocket requests."""

    def __init__(self, app: ASGIApp, *, allowed: frozenset[str]) -> None:
        self.app = app
        self.allowed = allowed

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        host = _host_header(scope.get("headers", ()))
        if host is not None and host in self.allowed:
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await WebSocketClose(code=WS_POLICY_VIOLATION)(scope, receive, send)
            return
        response = JSONResponse(
            status_code=HostNotAllowedError.status,
            content=error_body(HostNotAllowedError.code, _MESSAGE),
        )
        await response(scope, receive, send)


__all__ = [
    "LOOPBACK_NAMES",
    "HostAllowListMiddleware",
    "allowed_hosts",
    "allowed_origins",
    "lan_access_warning",
]
