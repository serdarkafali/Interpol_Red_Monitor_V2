"""Tests of the application shell: login, cache header, static files, no API docs."""

from typing import Any

import pytest
from botocore.exceptions import EndpointConnectionError
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.exc import OperationalError

from interpol_web.app import create_app
from interpol_web.auth import SESSION_COOKIE
from interpol_web.config import WebSettings
from interpol_web.filters import NoticeFilters
from interpol_web.passwords import hash_password
from interpol_web.queries import MatchPage, NoticeDetail, SearchResult

USER = "admin"
PASSWORD = "made-up-password"
PASSWORD_HASH = hash_password(PASSWORD)


class EmptyReader:
    """A reader that finds nothing; these tests are about the shell, not the data."""

    def search(self, filters: NoticeFilters) -> SearchResult:
        return SearchResult(cards=(), total=0, sexes=(), nationalities=(), issuers=())

    def notice(self, notice_id: int) -> NoticeDetail | None:
        return None

    def photo_key(self, photo_id: int) -> str | None:
        return None

    def matches(self, page: int) -> MatchPage:
        return MatchPage(pairs=(), total=0)


class NoPhotos:
    def get(self, key: str) -> bytes | None:
        return None


def settings() -> WebSettings:
    return WebSettings(
        database_url=SecretStr("postgresql+psycopg://web:made-up@db/interpol"),
        username=USER,
        password_hash=SecretStr(PASSWORD_HASH),
        login_max_failures=3,
        WEB_STORAGE_ACCESS_KEY="made-up-key",
        WEB_STORAGE_SECRET_KEY="made-up-secret",
    )


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(settings(), EmptyReader(), NoPhotos()), follow_redirects=False)


def log_in(
    client: TestClient, user: str = USER, password: str = PASSWORD, next_url: str = "/"
) -> Any:
    """Send the login form; returns the test client's response."""
    return client.post("/login", data={"username": user, "password": password, "next": next_url})


@pytest.mark.parametrize("path", ["/", "/matches", "/notices/1", "/photos/1"])
def test_every_page_and_photo_sends_a_visitor_to_the_login_page(
    client: TestClient, path: str
) -> None:
    response = client.get(path)

    assert response.status_code == 303
    assert response.headers["location"] == f"/login?next={path.replace('/', '%2F')}"


def test_the_page_asked_for_keeps_its_filters_through_the_login(client: TestClient) -> None:
    response = client.get("/?sex=F&page=2")

    assert response.headers["location"] == "/login?next=%2F%3Fsex%3DF%26page%3D2"


def test_the_login_page_shows_the_form(client: TestClient) -> None:
    response = client.get("/login?next=/matches")

    assert response.status_code == 200
    assert 'name="password"' in response.text
    assert 'value="/matches"' in response.text
    assert response.headers["Cache-Control"] == "no-store"


def test_the_right_credentials_start_a_session_and_go_to_the_page(client: TestClient) -> None:
    response = log_in(client, next_url="/matches")

    assert response.status_code == 303
    assert response.headers["location"] == "/matches"
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}=")
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Max-Age" not in cookie
    page = client.get("/")
    assert page.status_code == 200
    assert 'class="sidebar"' in page.text
    assert "Çıkış" in page.text


@pytest.mark.parametrize(
    ("user", "password"),
    [(USER, "wrong"), ("someone", PASSWORD), ("", "")],
)
def test_wrong_credentials_are_refused(client: TestClient, user: str, password: str) -> None:
    response = log_in(client, user, password, next_url="/matches")

    # A redirect, not an error page: a refresh must not send the password again.
    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=%2Fmatches&error=wrong"
    assert SESSION_COOKIE not in response.headers.get("set-cookie", "")
    assert "yanlış" in client.get(response.headers["location"]).text
    assert client.get("/").status_code == 303


@pytest.mark.parametrize("target", ["//evil.example", "https://evil.example", "/\\evil", ""])
def test_the_login_never_sends_the_user_to_another_site(client: TestClient, target: str) -> None:
    assert log_in(client, next_url=target).headers["location"] == "/"


def test_a_made_up_session_cookie_is_refused(client: TestClient) -> None:
    client.cookies.set(SESSION_COOKIE, "made-up-token")

    assert client.get("/").status_code == 303


def test_logout_ends_the_session_also_on_the_server(client: TestClient) -> None:
    log_in(client)
    token = client.cookies[SESSION_COOKIE]

    response = client.post("/logout")

    assert response.status_code == 303
    assert response.headers["location"] == "/login"
    # Even a copy of the old cookie no longer works.
    client.cookies.set(SESSION_COOKIE, token)
    assert client.get("/").status_code == 303


def test_too_many_wrong_logins_lock_even_the_right_password(client: TestClient) -> None:
    log_in(client, password="wrong")
    log_in(client, password="wrong")
    locked = log_in(client, password="wrong")

    assert locked.headers["location"] == "/login?next=%2F"
    assert "dakika sonra" in client.get("/login").text
    right = log_in(client)
    assert right.headers["location"] == "/login?next=%2F"
    assert SESSION_COOKIE not in right.headers.get("set-cookie", "")
    assert client.get("/").status_code == 303


def test_a_logged_in_user_skips_the_login_page(client: TestClient) -> None:
    log_in(client)

    response = client.get("/login?next=/matches")

    assert response.status_code == 303
    assert response.headers["location"] == "/matches"


@pytest.mark.parametrize("logged_in", [False, True])
def test_no_answer_may_be_kept_by_the_browser(client: TestClient, logged_in: bool) -> None:
    if logged_in:
        log_in(client)

    response = client.get("/")

    assert response.headers["Cache-Control"] == "no-store"


def test_the_stylesheet_is_served(client: TestClient) -> None:
    response = client.get("/static/style.css")

    assert response.status_code == 200
    assert ".sidebar" in response.text


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_there_is_no_api_documentation(client: TestClient, path: str) -> None:
    log_in(client)

    assert client.get(path).status_code == 404


def test_the_health_check_needs_no_login_and_shows_no_data(client: TestClient) -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.text == "ok"
    assert response.headers["Cache-Control"] == "no-store"


class BrokenReader(EmptyReader):
    """A reader whose database is down."""

    def search(self, filters: NoticeFilters) -> SearchResult:
        raise OperationalError("SELECT 1", {}, Exception("failed to resolve host 'postgres'"))

    def photo_key(self, photo_id: int) -> str | None:
        return "photos/1.jpg"


class BrokenPhotos:
    def get(self, key: str) -> bytes | None:
        raise EndpointConnectionError(endpoint_url="http://seaweedfs:8333")


def test_a_database_outage_shows_a_short_page_not_a_server_error() -> None:
    client = TestClient(create_app(settings(), BrokenReader(), BrokenPhotos()))
    log_in(client)

    page = client.get("/")
    photo = client.get("/photos/1")

    assert page.status_code == 503
    assert "Veritabanına şu an ulaşılamıyor" in page.text
    assert "Traceback" not in page.text
    assert page.headers["Cache-Control"] == "no-store"
    assert photo.status_code == 503
    assert "Fotoğraf deposuna" in photo.text
