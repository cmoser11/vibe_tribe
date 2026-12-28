"""Per-client request limits.

Fixed windows held in process memory: right for a single API instance, which is how
Vibe Tribe launches (the realtime hub is in-process too). Move the counters to Redis
before running more than one instance.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from starlette.types import ASGIApp, Receive, Scope, Send

from app.security.headers import _reply


@dataclass(frozen=True, slots=True)
class Rule:
    name: str
    limit: int
    window_s: int
    methods: frozenset[str] | None  # None = any method
    path: re.Pattern[str] | None  # None = any path


WRITE = frozenset({"POST", "PUT", "PATCH", "DELETE"})
RULES = (
    # Sign-in round trips: generous for people, tight for scripts.
    Rule("auth", 20, 60, None, re.compile(r"^/auth/[^/]+/(login|callback)$")),
    Rule("create_party", 15, 600, frozenset({"POST"}), re.compile(r"^/parties$")),
    # Each Discover call fans out to Audius / SoundCloud / Last.fm.
    Rule("discover", 20, 60, frozenset({"GET"}), re.compile(r"^/parties/[^/]+/discover$")),
    Rule("invites", 40, 3600, frozenset({"POST"}), re.compile(r"^/parties/[^/]+/invites$")),
    Rule("delete_account", 5, 3600, frozenset({"DELETE"}), re.compile(r"^/auth/me$")),
    Rule("writes", 120, 60, WRITE, None),
    Rule("all", 600, 60, None, None),
)
EXEMPT = ("/health",)
MAX_KEYS = 50_000


class RateLimiter:
    def __init__(self, rules: tuple[Rule, ...] = RULES) -> None:
        self.rules = rules
        self._hits: dict[tuple[str, str], tuple[int, int]] = {}  # (rule, client) -> (window, n)

    def check(self, client: str, method: str, path: str, now: float | None = None) -> int:
        """0 if allowed, else seconds until the client may retry."""
        now = time.time() if now is None else now
        if len(self._hits) > MAX_KEYS:
            self._prune(now)
        matched = [
            r
            for r in self.rules
            if (r.methods is None or method in r.methods) and (r.path is None or r.path.match(path))
        ]
        for r in matched:  # check every rule before counting, so a refusal costs nothing
            window = int(now // r.window_s)
            w, n = self._hits.get((r.name, client), (window, 0))
            if w == window and n >= r.limit:
                return max(1, int((window + 1) * r.window_s - now))
        for r in matched:
            window = int(now // r.window_s)
            w, n = self._hits.get((r.name, client), (window, 0))
            self._hits[(r.name, client)] = (window, n + 1 if w == window else 1)
        return 0

    def _prune(self, now: float) -> None:
        windows = {r.name: r.window_s for r in self.rules}
        self._hits = {
            k: v for k, v in self._hits.items() if v[0] == int(now // windows.get(k[0], 60))
        }


def client_ip(scope: Scope, header: str) -> str:
    if header:
        raw: bytes | None = dict(scope["headers"]).get(header.lower().encode())
        if raw:
            # X-Forwarded-For: the right-most entry is the one our own proxy added.
            return raw.decode("latin-1").split(",")[-1].strip()
    peer = scope.get("client")
    return str(peer[0]) if peer else "unknown"


class RateLimitMiddleware:
    def __init__(
        self, app: ASGIApp, *, ip_header: str = "", limiter: RateLimiter | None = None
    ) -> None:
        self.app = app
        self.ip_header = ip_header
        self.limiter = limiter or RateLimiter()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] == "OPTIONS" or scope["path"] in EXEMPT:
            await self.app(scope, receive, send)
            return
        retry = self.limiter.check(client_ip(scope, self.ip_header), scope["method"], scope["path"])
        if retry:
            await _reply(
                send,
                429,
                b'{"detail":"Too many requests. Please slow down and try again shortly."}',
                [(b"retry-after", str(retry).encode())],
            )
            return
        await self.app(scope, receive, send)
