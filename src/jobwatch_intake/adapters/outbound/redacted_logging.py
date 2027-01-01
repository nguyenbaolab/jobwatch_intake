"""Layer: adapters.outbound.
Role: Mask personal data in every record of the standard logging system, tracebacks included.
Depends on: the standard library and domain.

It works where a record is made, so it holds for any handler, also one a library installs later.
Values passed with `extra=` and `stack_info=` are added after that and are not looked at;
nothing here uses them.
"""

from __future__ import annotations

import logging
import traceback
from typing import Any

from jobwatch_intake.domain.pii import redact

_MARK = "_jobwatch_redacts"


def _message(record: logging.LogRecord) -> str:
    try:
        return record.getMessage()
    except Exception:
        # A broken format string would otherwise print its arguments unmasked.
        record.args = None
        return f"{record.msg} [arguments left out: they did not fit the message]"


def _masked(value: Any) -> Any:
    """The same object when there is nothing to mask, so numbers stay numbers."""
    text = str(value)
    clean = redact(text)
    return value if clean == text else clean


def _clean(record: logging.LogRecord) -> None:
    message = _message(record)
    if record.exc_info and record.exc_info[0] is not None:
        message += "\n" + "".join(traceback.format_exception(*record.exc_info)).rstrip()
    elif redact(message) == message:
        return
    elif isinstance(record.args, tuple) and record.args:
        # Some formatters, uvicorn's access log one, read the arguments themselves.
        template, args = record.msg, record.args
        record.args = tuple(_masked(item) for item in args)
        record.msg = _masked(template)
        left = _message(record)
        if redact(left) == left:
            return
    record.msg = redact(message)
    record.args = None
    record.exc_info = None
    record.exc_text = None


def install_log_redaction() -> None:
    """Safe to call more than once."""
    make = logging.getLogRecordFactory()
    if getattr(make, _MARK, False):
        return

    def factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
        record = make(*args, **kwargs)
        _clean(record)
        return record

    setattr(factory, _MARK, True)
    logging.setLogRecordFactory(factory)
