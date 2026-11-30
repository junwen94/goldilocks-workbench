"""The local server's security (D21.6: "The local server binds to localhost, requires a token generated at each launch,
checks the Host and Origin headers, renders model output sanitised, and bundles its assets rather than fetching
them"; plan, M2; risk 6).

- **Localhost only.** ``check_bind`` refuses any address that is not a loopback address, so the server cannot be
  started on a network interface by mistake. The container (M10) decides its own binding in its milestone.
- **A token per launch.** ``new_token`` makes 32 random bytes at each start. Every request to ``/api/`` carries it as
  ``Authorization: Bearer <token>``, compared in constant time. The app's window or the browser gets it in the launch
  URL's fragment (``#token=...``), which browsers never send to a server, and a 0600 launch file holds it for the
  shell and the status command (``write_launch_file``). The page and its bundled assets carry no secret and are
  served without it. No cookie carries it, so another site cannot make the browser send it.
- **Host and Origin.** Every request's ``Host`` must name this server by a loopback name and its port, which stops DNS
  rebinding; a request with an ``Origin`` must come from this server's own origin, and one a browser marks as
  ``Sec-Fetch-Site: cross-site`` is refused, which stops other sites' pages.
- **Headers.** Every response carries a content security policy that allows only this server's own scripts, styles,
  images, fonts and connections, no inline scripts, no frames and no plugins, so bundled assets are the only ones a
  page can load, and model output that slipped into the page as HTML could not run; and ``nosniff``, no referrer, and
  same-origin opener and resource policies. API responses are not cached.
- **Sanitised output.** The server sends model output as text inside JSON frames (``server.frames``), never as HTML;
  the page's Markdown renderer (``frontend/packages/ui``, M4) turns it into sanitised HTML (plan, owner's decision
  30).

The checks are a pure ASGI middleware (``LocalSecurity``), so they also hold for streamed responses, and the app puts it
outermost (``server.app.LocalApp``), so they hold for an unexpected error's 500 too.
"""

from __future__ import annotations

import ipaddress
import json
import os
import secrets
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Final

from starlette.types import ASGIApp, Message, Receive, Scope, Send

CONTENT_SECURITY_POLICY: Final = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data: blob:",
        "font-src 'self'",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
        "frame-ancestors 'none'",
        "form-action 'self'",
    )
)
SECURITY_HEADERS: Final = (
    (b"content-security-policy", CONTENT_SECURITY_POLICY.encode()),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"x-frame-options", b"DENY"),
)
LOOPBACK_NAMES: Final = ("127.0.0.1", "localhost", "[::1]")
API_PREFIX: Final = "/api/"


class NotLoopback(ValueError):
    """The server was asked to listen on an address other machines can reach."""


def check_bind(host: str) -> str:
    """The host if it is a loopback address or ``localhost``; otherwise ``NotLoopback``."""
    if host == "localhost":
        return host
    try:
        if ipaddress.ip_address(host.strip("[]")).is_loopback:
            return host
    except ValueError:
        pass
    raise NotLoopback(f"the local server listens on localhost only, not on {host!r} (D21.6)")


def new_token() -> str:
    """A token for this launch: 32 random bytes, URL-safe."""
    return secrets.token_urlsafe(32)


def launch_url(port: int, token: str, host: str = "127.0.0.1") -> str:
    """The address to open, on the host the server listens on, with the token in the fragment, which browsers never
    send to the server."""
    bare = check_bind(host).strip("[]")
    name = f"[{bare}]" if ":" in bare else bare
    return f"http://{name}:{port}/#token={token}"


def write_launch_file(path: Path, port: int, token: str) -> None:
    """Write the port and the token to a file only its owner can read, for the app's shell and the status command."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        os.write(descriptor, json.dumps({"port": port, "token": token, "pid": os.getpid()}).encode())
    finally:
        os.close(descriptor)


def allowed_hosts(port: int) -> frozenset[str]:
    return frozenset(f"{name}:{port}" for name in LOOPBACK_NAMES)


def allowed_origins(port: int) -> frozenset[str]:
    return frozenset(f"http://{host}" for host in allowed_hosts(port))


class LocalSecurity:
    """Refuses requests with a foreign Host or Origin, and API requests without the token; adds the security headers
    to every response."""

    def __init__(self, app: ASGIApp, *, token: str, port: int, open_paths: Iterable[str] = ()) -> None:
        self.app = app
        self._token = token.encode()
        self._hosts = allowed_hosts(port)
        self._origins = allowed_origins(port)
        self._open = frozenset(open_paths)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            await self.app(scope, receive, send)
            return
        headers = _headers(scope)
        refusal = self._refusal(scope, headers)
        if refusal is not None:
            await _refuse(send, *refusal)
            return
        api = str(scope.get("path", "")).startswith(API_PREFIX)

        async def secured(message: Message) -> None:
            if message["type"] == "http.response.start":
                extra = list(SECURITY_HEADERS)
                if api:
                    extra.append((b"cache-control", b"no-store"))
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        await self.app(scope, receive, secured)

    def _refusal(self, scope: Scope, headers: dict[bytes, list[bytes]]) -> tuple[int, str] | None:
        hosts = headers.get(b"host", [])
        if len(hosts) != 1 or hosts[0].decode("latin-1").lower() not in self._hosts:
            return 421, "this server answers only to its own loopback address"
        origins = headers.get(b"origin", [])
        if len(origins) > 1 or (origins and origins[0].decode("latin-1").lower() not in self._origins):
            return 403, "requests from other origins are refused"
        if headers.get(b"sec-fetch-site", [b""])[0] == b"cross-site":
            return 403, "requests from other sites are refused"
        path = str(scope.get("path", ""))
        if path.startswith(API_PREFIX) and path not in self._open and not self._has_token(headers):
            return 401, "a valid token is required"
        return None

    def _has_token(self, headers: dict[bytes, list[bytes]]) -> bool:
        values = headers.get(b"authorization", [])
        if len(values) != 1:
            return False
        scheme, _, given = values[0].partition(b" ")
        return scheme.lower() == b"bearer" and secrets.compare_digest(given.strip(), self._token)


def _headers(scope: Scope) -> dict[bytes, list[bytes]]:
    found: dict[bytes, list[bytes]] = {}
    for name, value in scope.get("headers", []):
        found.setdefault(bytes(name).lower(), []).append(bytes(value))
    return found


async def _refuse(send: Send, status: int, reason: str) -> None:
    body = json.dumps({"error": {"kind": "refused", "message": reason}}).encode()
    headers: list[Any] = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    await send({"type": "http.response.start", "status": status, "headers": [*headers, *SECURITY_HEADERS]})
    await send({"type": "http.response.body", "body": body})
