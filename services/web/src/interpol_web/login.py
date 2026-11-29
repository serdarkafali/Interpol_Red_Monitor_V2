"""The login page, the login form and logout (ADR 0016)."""

import math
import secrets
from typing import Annotated
from urllib.parse import parse_qs, quote

from fastapi import APIRouter, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from interpol_observability import get_logger
from interpol_web.auth import SESSION_COOKIE, safe_next
from interpol_web.config import WebSettings
from interpol_web.passwords import verify_password
from interpol_web.sessions import LoginThrottle, SessionStore

logger = get_logger(__name__)

# A login form is a few dozen bytes; anything much bigger is not one.
MAX_FORM_BYTES = 4096
WRONG_CREDENTIALS = "Kullanıcı adı ya da şifre yanlış."


def _locked_message(seconds: float) -> str:
    minutes = max(1, math.ceil(seconds / 60))
    return f"Çok fazla yanlış deneme. {minutes} dakika sonra tekrar deneyin."


def create_login_router(
    settings: WebSettings,
    sessions: SessionStore,
    throttle: LoginThrottle,
    templates: Jinja2Templates,
) -> APIRouter:
    """Build the routes that need no login: the login page, the form and logout."""
    router = APIRouter()

    def page(request: Request, next_url: str, error: str | None) -> HTMLResponse:
        return templates.TemplateResponse(
            request, "login.html", {"next_url": next_url, "error": error}
        )

    def back_to_form(next_url: str, *, wrong: bool) -> RedirectResponse:
        """Answer a failed form with a redirect to the login page (Post/Redirect/Get).

        Showing the error page straight from the POST would let a refresh of that page
        send the form, with the password, again. After a redirect a refresh only loads
        the login page.
        """
        target = f"/login?next={quote(next_url, safe='')}"
        if wrong:
            target += "&error=wrong"
        return RedirectResponse(target, status_code=303)

    @router.get("/login", response_class=HTMLResponse, name="login")
    def login_page(
        request: Request,
        next_url: Annotated[str, Query(alias="next")] = "/",
        error: str | None = None,
    ) -> Response:
        """Show the form; someone already logged in goes straight on.

        While logins are locked the page says so, with the minutes left; otherwise
        ?error=wrong shows that the last attempt was wrong.
        """
        token = request.cookies.get(SESSION_COOKIE)
        if token is not None and sessions.touch(token):
            return RedirectResponse(safe_next(next_url), status_code=303)
        wait = throttle.seconds_locked()
        if wait > 0:
            message: str | None = _locked_message(wait)
        elif error == "wrong":
            message = WRONG_CREDENTIALS
        else:
            message = None
        return page(request, safe_next(next_url), message)

    @router.post("/login", name="login_submit")
    async def login_submit(request: Request) -> Response:
        """Check the form; on success start a session and go to the page asked for.

        The form is read by hand instead of with FastAPI's Form, which would need one
        more library (python-multipart) for three text fields.
        """
        body = await request.body()
        if len(body) > MAX_FORM_BYTES:
            return back_to_form("/", wrong=True)
        form = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)

        def field(name: str) -> str:
            return form.get(name, [""])[0]

        next_url = safe_next(field("next"))
        # While locked the password is not even checked, and the lock is not extended.
        if throttle.seconds_locked() > 0:
            return back_to_form(next_url, wrong=False)

        # Both are checked every time, so the answer time does not tell which was wrong.
        # scrypt takes ~50 ms of CPU, so it runs outside the event loop.
        user_ok = secrets.compare_digest(field("username").encode(), settings.username.encode())
        password_ok = await run_in_threadpool(
            verify_password, field("password"), settings.password_hash.get_secret_value()
        )
        if not (user_ok and password_ok):
            # The attempted user name is not logged: people type passwords into it.
            if throttle.failed():
                logger.warning("login_locked", lockout_minutes=settings.login_lockout_minutes)
                return back_to_form(next_url, wrong=False)
            logger.warning("login_failed")
            return back_to_form(next_url, wrong=True)

        throttle.succeeded()
        logger.info("login_succeeded")
        response = RedirectResponse(next_url, status_code=303)
        # HttpOnly: page scripts cannot read it. SameSite=Strict: other sites cannot make
        # the browser send it (no cross-site request forgery). No max_age: the browser
        # forgets it when it closes; the server ends it earlier when idle.
        response.set_cookie(
            SESSION_COOKIE,
            sessions.create(),
            httponly=True,
            samesite="strict",
            secure=settings.cookie_secure,
            path="/",
        )
        return response

    @router.post("/logout", name="logout")
    def logout(request: Request) -> Response:
        """End the session on the server and remove the cookie."""
        token = request.cookies.get(SESSION_COOKIE)
        if token is not None:
            sessions.delete(token)
            logger.info("logout")
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(
            SESSION_COOKIE,
            path="/",
            httponly=True,
            samesite="strict",
            secure=settings.cookie_secure,
        )
        return response

    return router
