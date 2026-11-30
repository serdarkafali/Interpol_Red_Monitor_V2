"""Tests for the shared logging setup."""

import json
import logging
from collections.abc import Iterator

import pytest
import structlog

from interpol_observability import configure_logging, get_logger, kafka_client_logger
from interpol_observability.logging import KafkaConnectionFailureFilter


@pytest.fixture(autouse=True)
def _reset_logging() -> Iterator[None]:
    yield
    structlog.reset_defaults()
    logging.getLogger().handlers.clear()


def _read_json_lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    output = capsys.readouterr().out
    return [json.loads(line) for line in output.splitlines() if line]


def test_json_log_contains_standard_fields(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(service_name="test-service")

    get_logger("my.module").info("notice_fetched", interpol_id="2026/123")

    (record,) = _read_json_lines(capsys)
    assert record["event"] == "notice_fetched"
    assert record["interpol_id"] == "2026/123"
    assert record["level"] == "info"
    assert record["service"] == "test-service"
    assert record["logger"] == "my.module"
    assert "timestamp" in record


def test_standard_library_logs_use_the_same_format(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(service_name="test-service")

    logging.getLogger("third.party").warning("connection retry")

    (record,) = _read_json_lines(capsys)
    assert record["event"] == "connection retry"
    assert record["level"] == "warning"
    assert record["service"] == "test-service"


def test_records_below_configured_level_are_dropped(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(service_name="test-service", level="WARNING")

    logger = get_logger(__name__)
    logger.info("should_not_appear")
    logger.warning("should_appear")

    records = _read_json_lines(capsys)
    assert [r["event"] for r in records] == ["should_appear"]


def test_context_variables_are_attached(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(service_name="test-service")

    with structlog.contextvars.bound_contextvars(run_id="run-42"):
        get_logger(__name__).info("page_fetched", page=3)

    (record,) = _read_json_lines(capsys)
    assert record["run_id"] == "run-42"
    assert record["page"] == 3


def test_tracebacks_never_contain_local_variables(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(service_name="test-service")

    def fail() -> None:
        secret = "personal value"  # noqa: F841 - a local the traceback must not show
        raise ValueError("boom")

    try:
        fail()
    except ValueError:
        get_logger("my.module").exception("something_failed")

    (record,) = _read_json_lines(capsys)
    assert record["exception"][0]["exc_type"] == "ValueError"  # type: ignore[index]
    assert "personal value" not in json.dumps(record)
    assert "locals" not in json.dumps(record)


def test_console_tracebacks_never_contain_local_variables(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(service_name="test-service", log_format="console")

    def fail() -> None:
        # Built at runtime: the console traceback prints source lines, so a literal value
        # would appear in them even when locals are hidden.
        secret = "-".join(["personal", "value"])  # noqa: F841 - a local it must not show
        raise ValueError("boom")

    try:
        fail()
    except ValueError:
        get_logger("my.module").exception("something_failed")

    output = capsys.readouterr().out
    assert "ValueError" in output
    assert "personal-value" not in output


FAIL = "FAIL [ingestor#consumer-1] [thrd:kafka:19092/bootstrap]: Failed to resolve 'kafka:19092'"


def _record(message: str, level: int = logging.ERROR) -> logging.LogRecord:
    return logging.LogRecord("librdkafka", level, __file__, 1, message, None, None)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_kafka_connection_failures_become_one_warning_a_minute() -> None:
    clock = FakeClock()
    noise = KafkaConnectionFailureFilter(interval=60, clock=clock)

    first = _record(FAIL)
    assert noise.filter(first)
    assert first.levelname == "WARNING"
    for _ in range(10):
        clock.now += 3
        assert not noise.filter(_record(FAIL))

    clock.now = 61
    later = _record(FAIL)
    assert noise.filter(later)
    assert later.getMessage().endswith("(10 similar lines left out)")


def test_each_kafka_client_is_counted_on_its_own() -> None:
    noise = KafkaConnectionFailureFilter(interval=60, clock=FakeClock())

    assert noise.filter(_record(FAIL))
    assert noise.filter(_record(FAIL.replace("consumer-1", "producer-2")))


def test_other_kafka_logs_pass_unchanged() -> None:
    noise = KafkaConnectionFailureFilter(interval=60, clock=FakeClock())
    record = _record("ERROR [ingestor#consumer-1] something else")

    assert noise.filter(record)
    assert noise.filter(_record("ERROR [ingestor#consumer-1] something else"))
    assert record.levelname == "ERROR"


def test_the_kafka_logger_gets_the_filter_once() -> None:
    kafka_client_logger()
    logger = kafka_client_logger()

    assert sum(isinstance(f, KafkaConnectionFailureFilter) for f in logger.filters) == 1
