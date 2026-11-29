"""The login check in front of every page and photo (ADR 0016)."""

from collections.abc import Callable
from urllib.parse import quote

from fastapi import HTTPException, Request, status

from interpol_web.sessions import SessionStore

# The cookie that holds the session token; nothing else is kept in the browser.
SESSION_COOKIE = "session"


def safe_next(target: str | None) -> str:
    """Where to go after logging in: only a path of this site, else the notice list.

    "//example.com" is a link to another site for the browser, so it is refused too;
    otherwise a crafted login link could send the user elsewhere after logging in.
    """
    if target and target.startswith("/") and not target.startswith(("//", "/\\")):
        return target
    return "/"


def require_login(sessions: SessionStore) -> Callable[[Request], None]:
    """Return a check that lets a request through only with a live session."""

    def check(request: Request) -> None:
        """Send a visitor without a live session to the login page, then back here."""
        token = request.cookies.get(SESSION_COOKIE)
        if token is None or not sessions.touch(token):
            target = request.url.path
            if request.url.query:
                target += f"?{request.url.query}"
            raise HTTPException(
                status_code=status.HTTP_303_SEE_OTHER,
                headers={"Location": f"/login?next={quote(target, safe='')}"},
            )

    return check
