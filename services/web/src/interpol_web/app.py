"""Builds the FastAPI application of the web interface (ADR 0013)."""

from collections.abc import Awaitable, Callable
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.exc import OperationalError

from interpol_observability import get_logger
from interpol_web.auth import require_login
from interpol_web.config import WebSettings
from interpol_web.login import create_login_router
from interpol_web.queries import MATCH_SIMILARITY_THRESHOLD
from interpol_web.routes import NoticeReader, PhotoSource, create_router
from interpol_web.sessions import LoginThrottle, SessionStore

logger = get_logger(__name__)

PACKAGE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=PACKAGE_DIR / "templates")
# Shown on the pages that explain what a possible match is.
templates.env.globals["match_threshold"] = MATCH_SIMILARITY_THRESHOLD


def create_app(settings: WebSettings, reader: NoticeReader, photos: PhotoSource) -> FastAPI:
    """Build the application; every page needs a login (ADR 0016).

    ``reader`` answers the notice searches and detail pages and ``photos`` hands out the
    stored photos; main() hands in the database and the store, the tests made-up ones.
    """
    app = FastAPI(
        # No automatic API documentation: this is a set of pages, not an API, and the
        # documentation would only show the inside of the application to visitors.
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    # CSS and scripts. Mounted files skip the login check; they hold no personal data.
    app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")

    @app.middleware("http")
    async def no_store(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Tell the browser never to keep a copy of a page: pages hold personal data."""
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(OperationalError)
    def database_unavailable(request: Request, exc: Exception) -> HTMLResponse:
        """The database cannot be reached: a short page instead of a server error.

        Without this the visitor got "Internal Server Error" and every request logged a
        long error with the whole call stack. The outage is not a bug of this service,
        so it is a warning, and the page says to try again (found in the Faz 8 drills).
        """
        logger.warning("database_unavailable", path=request.url.path)
        return unavailable(request, "Veritabanına şu an ulaşılamıyor.")

    @app.exception_handler(BotoCoreError)
    @app.exception_handler(ClientError)
    def photo_store_unavailable(request: Request, exc: Exception) -> HTMLResponse:
        """The photo store cannot be reached (a missing photo is a 404, not this)."""
        logger.warning("photo_store_unavailable", path=request.url.path)
        return unavailable(request, "Fotoğraf deposuna şu an ulaşılamıyor.")

    def unavailable(request: Request, message: str) -> HTMLResponse:
        # 503: the service is up but something it needs is not; worth trying again.
        return templates.TemplateResponse(
            request, "unavailable.html", {"message": message}, status_code=503
        )

    @app.get("/healthz", response_class=PlainTextResponse)
    def healthz() -> str:
        """For Docker's health check: no login, no data, no database call."""
        return "ok"

    # Kept in memory: a restart logs the user out (ADR 0016).
    sessions = SessionStore(
        idle_timeout=settings.session_idle_minutes * 60,
        max_age=settings.session_max_hours * 3600,
    )
    throttle = LoginThrottle(
        max_failures=settings.login_max_failures,
        lockout=settings.login_lockout_minutes * 60,
    )
    app.include_router(create_login_router(settings, sessions, throttle, templates))
    # The login check runs before every page and photo of the router.
    app.include_router(
        create_router(reader, photos, templates),
        dependencies=[Depends(require_login(sessions))],
    )
    return app
