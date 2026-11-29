"""Logged-in sessions and the wrong-password lock of the web login (ADR 0016).

Both live in the memory of the single web process. A restart logs the user out, which
is acceptable for one user; with several web processes or many users they would move to
a shared store (the database or Redis), see ADR 0016.
"""

import secrets
import threading
import time
from collections.abc import Callable

Clock = Callable[[], float]


class SessionStore:
    """Random session tokens with an idle timeout and a maximum age.

    The browser keeps only the token in a cookie; what it means is known only here, so
    logging out really ends the session (a copied cookie stops working too).
    """

    def __init__(
        self, *, idle_timeout: float, max_age: float, clock: Clock = time.monotonic
    ) -> None:
        self._idle_timeout = idle_timeout
        self._max_age = max_age
        self._clock = clock
        # token -> (created at, last used at), in clock seconds.
        self._sessions: dict[str, tuple[float, float]] = {}
        # Pages are served from several threads at once.
        self._lock = threading.Lock()

    def create(self) -> str:
        """Start a session and return its token (256 random bits)."""
        token = secrets.token_urlsafe(32)
        now = self._clock()
        with self._lock:
            self._drop_expired(now)
            self._sessions[token] = (now, now)
        return token

    def touch(self, token: str) -> bool:
        """True if the session is alive; also restarts its idle timer."""
        now = self._clock()
        with self._lock:
            entry = self._sessions.get(token)
            if entry is None:
                return False
            created, last_used = entry
            if self._expired(created, last_used, now):
                del self._sessions[token]
                return False
            self._sessions[token] = (created, now)
            return True

    def delete(self, token: str) -> None:
        """End a session (logout); unknown tokens are ignored."""
        with self._lock:
            self._sessions.pop(token, None)

    def _expired(self, created: float, last_used: float, now: float) -> bool:
        return now - last_used > self._idle_timeout or now - created > self._max_age

    def _drop_expired(self, now: float) -> None:
        for token, (created, last_used) in list(self._sessions.items()):
            if self._expired(created, last_used, now):
                del self._sessions[token]


class LoginThrottle:
    """After ``max_failures`` wrong logins in a row, refuse every login for a while.

    One counter for everyone, since there is one user. With many users there would be a
    counter per user name and per address (ADR 0016).
    """

    def __init__(self, *, max_failures: int, lockout: float, clock: Clock = time.monotonic) -> None:
        self._max_failures = max_failures
        self._lockout = lockout
        self._clock = clock
        self._failures = 0
        self._locked_until = 0.0
        self._lock = threading.Lock()

    def seconds_locked(self) -> float:
        """How long logins are still refused; 0 when they are allowed."""
        with self._lock:
            return max(0.0, self._locked_until - self._clock())

    def failed(self) -> bool:
        """Count a wrong login; True if it just started a lock."""
        with self._lock:
            self._failures += 1
            if self._failures < self._max_failures:
                return False
            self._failures = 0
            self._locked_until = self._clock() + self._lockout
            return True

    def succeeded(self) -> None:
        """A right login clears the count."""
        with self._lock:
            self._failures = 0
