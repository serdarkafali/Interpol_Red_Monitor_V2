"""librdkafka's own logs must come out in the service's JSON format (Faz 7, ELK)."""

import json
import logging
import time
from collections.abc import Iterator

import pytest
import structlog
from confluent_kafka import Producer

from interpol_observability import configure_logging, kafka_client_logger


@pytest.fixture(autouse=True)
def _reset_logging() -> Iterator[None]:
    yield
    structlog.reset_defaults()
    logging.getLogger().handlers.clear()


def test_librdkafka_logs_are_rendered_as_json(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(service_name="ingestor")
    # No bootstrap.servers: librdkafka logs a configuration warning without any network.
    producer = Producer({"logger": kafka_client_logger()})

    # librdkafka hands its logs over during poll(), from its own queue; on a busy machine
    # (CI) a single poll(0) can come too early, so poll for up to five seconds.
    records: list[dict[str, object]] = []
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        producer.poll(0.1)
        records += [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]
        if any(_is_the_warning(record) for record in records):
            return
    pytest.fail(f"no librdkafka bootstrap.servers warning among {records}")


def _is_the_warning(record: dict[str, object]) -> bool:
    return record["logger"] == "librdkafka" and "bootstrap.servers" in str(record["event"])
