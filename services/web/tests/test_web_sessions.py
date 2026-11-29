"""Tests of the in-memory sessions and the wrong-login lock, with a made-up clock."""

from interpol_web.sessions import LoginThrottle, SessionStore


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_a_session_lives_while_it_is_used() -> None:
    clock = FakeClock()
    sessions = SessionStore(idle_timeout=60, max_age=3600, clock=clock)
    token = sessions.create()

    for _ in range(5):
        clock.now += 50
        assert sessions.touch(token)


def test_a_session_ends_when_idle() -> None:
    clock = FakeClock()
    sessions = SessionStore(idle_timeout=60, max_age=3600, clock=clock)
    token = sessions.create()

    clock.now += 61

    assert not sessions.touch(token)


def test_a_session_ends_at_its_maximum_age_even_when_used() -> None:
    clock = FakeClock()
    sessions = SessionStore(idle_timeout=60, max_age=100, clock=clock)
    token = sessions.create()
    clock.now += 50
    assert sessions.touch(token)

    clock.now += 51

    assert not sessions.touch(token)


def test_tokens_are_random_and_unknown_ones_are_refused() -> None:
    sessions = SessionStore(idle_timeout=60, max_age=3600)

    assert sessions.create() != sessions.create()
    assert not sessions.touch("made-up")


def test_a_deleted_session_is_gone() -> None:
    sessions = SessionStore(idle_timeout=60, max_age=3600)
    token = sessions.create()

    sessions.delete(token)
    sessions.delete("never-existed")

    assert not sessions.touch(token)


def test_the_lock_starts_at_the_limit_and_ends_after_the_lockout() -> None:
    clock = FakeClock()
    throttle = LoginThrottle(max_failures=3, lockout=300, clock=clock)

    assert not throttle.failed()
    assert not throttle.failed()
    assert throttle.failed()
    assert throttle.seconds_locked() == 300

    clock.now += 300
    assert throttle.seconds_locked() == 0


def test_a_right_login_clears_the_count() -> None:
    throttle = LoginThrottle(max_failures=3, lockout=300, clock=FakeClock())
    throttle.failed()
    throttle.failed()

    throttle.succeeded()

    assert not throttle.failed()
    assert throttle.seconds_locked() == 0
