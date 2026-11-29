"""Tests of the password hash and the command that makes it."""

import pytest

from interpol_web import passwords
from interpol_web.passwords import hash_password, parse_password_hash, verify_password


def test_the_right_password_matches_and_a_wrong_one_does_not() -> None:
    encoded = hash_password("made-up-password")

    assert verify_password("made-up-password", encoded)
    assert not verify_password("made-up-passwor", encoded)
    assert not verify_password("", encoded)


def test_the_hash_holds_no_password_and_a_new_salt_each_time() -> None:
    first, second = hash_password("made-up-password"), hash_password("made-up-password")

    assert first != second
    assert "made-up" not in first
    # No "$": Docker Compose would read it as a variable in .env.
    assert "$" not in first
    assert first.startswith("scrypt:16384:8:1:")


def test_letters_outside_ascii_work() -> None:
    assert verify_password("şifreğüİ", hash_password("şifreğüİ"))


@pytest.mark.parametrize(
    "encoded",
    [
        "",
        "made-up-password",
        "bcrypt:16384:8:1:abc:def",
        "scrypt:1024:8:1:ZdUM5ANQ3bkayaGAccuwbA:db1J5XEpTh5b2N2C45GzW5XhUkM-zNhjO_uNynWCdQU",
        "scrypt:16384:8:1:ZdUM5ANQ3bkayaGAccuwbA:short",
        "scrypt:x:8:1:ZdUM5ANQ3bkayaGAccuwbA:db1J5XEpTh5b2N2C45GzW5XhUkM-zNhjO_uNynWCdQU",
    ],
)
def test_anything_else_is_not_a_password_hash(encoded: str) -> None:
    with pytest.raises(ValueError, match="interpol-web-hash-password"):
        parse_password_hash(encoded)


def test_the_command_prints_the_line_for_env(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("getpass.getpass", lambda prompt: "made-up-password")

    passwords.main()

    line = capsys.readouterr().out.strip()
    assert line.startswith("WEB_PASSWORD_HASH=scrypt:")
    assert verify_password("made-up-password", line.removeprefix("WEB_PASSWORD_HASH="))


@pytest.mark.parametrize(
    ("first", "second"), [("made-up-password", "other-password"), ("short", "short")]
)
def test_the_command_refuses_mismatched_or_short_passwords(
    monkeypatch: pytest.MonkeyPatch, first: str, second: str
) -> None:
    answers = iter([first, second])
    monkeypatch.setattr("getpass.getpass", lambda prompt: next(answers))

    with pytest.raises(SystemExit):
        passwords.main()
