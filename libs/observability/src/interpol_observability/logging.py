"""Structured logging setup shared by all services."""

import logging
import sys
import threading
import time
from collections.abc import Callable
from typing import Literal

import structlog
import structlog.tracebacks
from structlog.typing import EventDict, Processor, WrappedLogger

LogFormat = Literal["json", "console"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


def _add_service_name(service_name: str) -> Processor:
    """Return a processor that stamps every log record with the service name."""

    def processor(_logger: WrappedLogger, _method_name: str, event_dict: EventDict) -> EventDict:
        event_dict["service"] = service_name
        return event_dict

    return processor


def configure_logging(
    *,
    service_name: str,
    level: LogLevel = "INFO",
    log_format: LogFormat = "json",
) -> None:
    """Configure structlog and the standard library logging to emit one format.

    Must be called exactly once, at the very start of a service's ``main()``.
    Logs from third-party libraries that use the standard ``logging`` module
    (HTTP clients, Kafka clients, ...) are rendered in the same format.
    """
    shared_processors: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _add_service_name(service_name),
    ]

    # Tracebacks never show the values of local variables, in either format: they can hold
    # whatever a function was working on, including personal data.
    renderer: Processor
    if log_format == "json":
        shared_processors.append(
            structlog.processors.ExceptionRenderer(
                structlog.tracebacks.ExceptionDictTransformer(show_locals=False)
            )
        )
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(
            exception_formatter=structlog.dev.RichTracebackFormatter(show_locals=False)
        )

    structlog.configure(
        processors=[*shared_processors, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderer],
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(level)


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Return a structured logger; pass ``__name__`` as the name."""
    logger: structlog.stdlib.BoundLogger = structlog.stdlib.get_logger(name)
    return logger


# How often one Kafka client may log the same kind of connection failure.
KAFKA_FAILURE_LOG_INTERVAL_SECONDS = 60.0


class KafkaConnectionFailureFilter(logging.Filter):
    """Tame librdkafka's connection failures while Kafka is down (found in the Faz 8 drills).

    librdkafka logs a ``FAIL`` line at error level on every reconnect attempt, every few
    seconds per client, for as long as the broker is down: thousands of lines an hour,
    each one firing the "error" alarm. The client reconnects by itself, so a failure is
    a warning, and one line per client a minute is enough; the next one says how many
    were left out. Other librdkafka logs pass unchanged.
    """

    def __init__(
        self,
        interval: float = KAFKA_FAILURE_LOG_INTERVAL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__()
        self._interval = interval
        self._clock = clock
        # client name -> (last time a line was let through, lines dropped since)
        self._last: dict[str, tuple[float, int]] = {}
        # librdkafka logs from its own background threads.
        self._lock = threading.Lock()

    def filter(self, record: logging.LogRecord) -> bool:
        """Let the record through (lowered to a warning), or drop it."""
        message = record.getMessage()
        if not message.startswith("FAIL"):
            return True
        # "FAIL [ingestor#consumer-1] [thrd:...]: ..." -> "ingestor#consumer-1"
        client = message.split("]", 1)[0].removeprefix("FAIL [")
        now = self._clock()
        with self._lock:
            last, dropped = self._last.get(client, (float("-inf"), 0))
            if now - last < self._interval:
                self._last[client] = (last, dropped + 1)
                return False
            self._last[client] = (now, 0)
        record.levelno, record.levelname = logging.WARNING, "WARNING"
        if dropped:
            record.msg = f"{message} ({dropped} similar lines left out)"
            record.args = None
        return True


_kafka_logger_lock = threading.Lock()


def kafka_client_logger() -> logging.Logger:
    """Return the logger to pass as confluent-kafka's ``logger`` setting.

    librdkafka is a C library: without this setting it writes its own logs straight to
    stderr in its own plain-text format, bypassing the formatter configured above. With
    it, they go through standard logging and are rendered like every other log. They
    are delivered while the client's ``poll`` or ``flush`` runs. Connection failures are
    thinned out by KafkaConnectionFailureFilter.
    """
    logger = logging.getLogger("librdkafka")
    with _kafka_logger_lock:
        if not any(isinstance(f, KafkaConnectionFailureFilter) for f in logger.filters):
            logger.addFilter(KafkaConnectionFailureFilter())
    return logger
