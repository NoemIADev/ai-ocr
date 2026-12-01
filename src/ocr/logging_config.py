import contextvars
import logging
import logging.config
from collections.abc import Generator
from contextlib import contextmanager

from pythonjsonlogger.core import RESERVED_ATTRS
from pythonjsonlogger.json import JsonFormatter

_FMT = "%(levelname)s %(name)s %(message)s"
_RENAME_FIELDS = {"levelname": "level", "name": "logger"}
# uvicorn attaches an ANSI-colored duplicate of the message under this key for
# terminal output; it's noise once logs are structured JSON for CloudWatch.
_RESERVED_ATTRS = [*RESERVED_ATTRS, "color_message"]

_context: "contextvars.ContextVar[dict[str, object]]" = contextvars.ContextVar("ocr_log_context", default={})


@contextmanager
def log_context(**fields: object) -> Generator[None]:
    """Attach `fields` (e.g. demand_id, document_filename) to every log line emitted
    anywhere below this block, without passing extra={} at each call site. Nests:
    an inner log_context() call adds to, rather than replaces, the outer one.

        with log_context(demand_id=demand.id):
            with log_context(document_filename=attachment.filename):
                logger.info("...")  # carries both demand_id and document_filename
    """
    token = _context.set({**_context.get(), **fields})
    try:
        yield
    finally:
        _context.reset(token)


class _ContextFilter(logging.Filter):
    """Copies the active log_context() fields onto every record passing through
    the handler, so they land in the JSON output next to level/message/etc.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        for key, value in _context.get().items():
            setattr(record, key, value)
        return True


class AccessJsonFormatter(JsonFormatter):
    """Unpacks uvicorn's access-log record args (client_addr, method, path,
    http_version, status_code) into structured fields instead of a pre-formatted
    message string, so they are individually queryable in CloudWatch Logs Insights.
    """

    def add_fields(self, log_data, record, message_dict):
        super().add_fields(log_data, record, message_dict)
        if record.name == "uvicorn.access" and isinstance(record.args, tuple) and len(record.args) == 5:
            client_addr, method, path, http_version, status_code = record.args
            log_data.update(
                client_addr=client_addr,
                method=method,
                path=path,
                http_version=http_version,
                status_code=status_code,
            )


def configure_logging() -> None:
    """Apply structured JSON logging to the root logger and to uvicorn's own
    loggers, so both the web app and the worker process emit CloudWatch-queryable
    JSON lines instead of unstructured text.
    """
    formatter_kwargs = {
        "fmt": _FMT,
        "rename_fields": _RENAME_FIELDS,
        "reserved_attrs": _RESERVED_ATTRS,
        "json_ensure_ascii": False,
        # LogRecord has no native "timestamp" field (only "created", a float epoch,
        # and "asctime", a locale-formatted string computed lazily by Formatter).
        # This built-in option adds a real UTC datetime field instead, serialized
        # as ISO 8601 - sortable and auto-detected by CloudWatch Logs Insights.
        "timestamp": True,
    }
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "filters": {"context": {"()": _ContextFilter}},
            "formatters": {
                "json": {"()": JsonFormatter, **formatter_kwargs},
                "access_json": {"()": AccessJsonFormatter, **formatter_kwargs},
            },
            "handlers": {
                "default": {"class": "logging.StreamHandler", "formatter": "json", "filters": ["context"]},
                "access": {"class": "logging.StreamHandler", "formatter": "access_json", "filters": ["context"]},
            },
            "root": {"level": "INFO", "handlers": ["default"]},
            "loggers": {
                "uvicorn": {"handlers": ["default"], "level": "INFO", "propagate": False},
                "uvicorn.error": {"handlers": ["default"], "level": "INFO", "propagate": False},
                "uvicorn.access": {"handlers": ["access"], "level": "INFO", "propagate": False},
            },
        }
    )
