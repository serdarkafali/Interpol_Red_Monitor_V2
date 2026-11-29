"""Password hashing for the web login (ADR 0016).

The password itself is never stored: ``.env`` holds only its scrypt hash, made with the
``interpol-web-hash-password`` command. scrypt is in Python's standard library and is
slow and memory-hungry on purpose, so guessing passwords from a stolen hash is costly.
"""

import base64
import binascii
import getpass
import hashlib
import hmac
import secrets
import sys

# scrypt cost: 2**14 rounds with block size 8 use 16 MiB and about 50 ms per check.
_N = 2**14
_R = 8
_P = 1
_SALT_BYTES = 16
_KEY_BYTES = 32
# The upper limit of memory scrypt may use (not what it allocates).
_MAX_MEMORY = 2**30
MIN_PASSWORD_LENGTH = 8


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=n, r=r, p=p, dklen=_KEY_BYTES, maxmem=_MAX_MEMORY
    )


def hash_password(password: str) -> str:
    """Return ``scrypt:N:r:p:salt:key``; a new random salt each time.

    ":" separates the parts because "$" would be read as a variable by Docker Compose.
    """
    salt = secrets.token_bytes(_SALT_BYTES)
    key = _scrypt(password, salt, _N, _R, _P)
    return f"scrypt:{_N}:{_R}:{_P}:{_encode(salt)}:{_encode(key)}"


def parse_password_hash(encoded: str) -> tuple[int, int, int, bytes, bytes]:
    """Split a hash made by hash_password into its parts; ValueError if it is not one."""
    error = "not a password hash made by interpol-web-hash-password"
    parts = encoded.split(":")
    if len(parts) != 6 or parts[0] != "scrypt":
        raise ValueError(error)
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt, key = _decode(parts[4]), _decode(parts[5])
    except (ValueError, binascii.Error) as exc:
        raise ValueError(error) from exc
    # n must be a power of two; weaker settings than ours are refused.
    if n < _N or n > 2**20 or n & (n - 1) or not 1 <= r <= 32 or not 1 <= p <= 16:
        raise ValueError(error)
    if len(salt) < _SALT_BYTES or len(key) != _KEY_BYTES:
        raise ValueError(error)
    return n, r, p, salt, key


def verify_password(password: str, encoded: str) -> bool:
    """True if ``password`` gives the stored key; compared in constant time."""
    n, r, p, salt, key = parse_password_hash(encoded)
    return hmac.compare_digest(_scrypt(password, salt, n, r, p), key)


def main() -> None:
    """Ask for the password twice and print the line to put into .env."""
    first = getpass.getpass("Şifre: ")
    second = getpass.getpass("Şifre (tekrar): ")
    if first != second:
        print("Şifreler aynı değil.", file=sys.stderr)
        raise SystemExit(1)
    if len(first) < MIN_PASSWORD_LENGTH:
        print(f"Şifre en az {MIN_PASSWORD_LENGTH} karakter olmalı.", file=sys.stderr)
        raise SystemExit(1)
    print(f"WEB_PASSWORD_HASH={hash_password(first)}")
