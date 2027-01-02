"""Layer: adapters.outbound.
Role: Get job-alert messages, from an IMAP folder or from a directory of .eml files.
Depends on: the standard library and application.

The IMAP source only reads. It opens the folder read-only (EXAMINE) and fetches with BODY.PEEK, so
no message is marked as read, moved, or deleted, and nothing is sent.
"""

from __future__ import annotations

import imaplib
import os
import ssl
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Iterator, Mapping

from jobwatch_intake.adapters.outbound.alert_email import MAX_MAIL_BYTES
from jobwatch_intake.application.ingest_alerts import MailError, RawMail

PREFIX = "JOBWATCH_IMAP_"
HOST = PREFIX + "HOST"
PORT = PREFIX + "PORT"
USER = PREFIX + "USER"
PASSWORD = PREFIX + "PASSWORD"
FOLDER = PREFIX + "FOLDER"
DEFAULT_HOST = "imap.gmail.com"
# The Gmail label that holds the job alerts. IMAP shows a label as a folder.
DEFAULT_FOLDER = "jobwatch"
TIMEOUT_SECONDS = 30.0
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


@dataclass(frozen=True)
class ImapSettings:
    host: str
    user: str
    # Never printed, also not by repr.
    password: str = field(repr=False)
    port: int = 993
    folder: str = DEFAULT_FOLDER


def _env_file_values(path: Path) -> dict[str, str]:
    """KEY=VALUE lines whose key starts with JOBWATCH_IMAP_. Other lines are ignored."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise MailError(f"the settings file {path} could not be read") from exc
    values: dict[str, str] = {}
    for line in text.splitlines():
        key, separator, value = line.strip().removeprefix("export ").partition("=")
        key, value = key.strip(), value.strip()
        if not separator or not key.startswith(PREFIX):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def load_settings(
    env_file: Path | None, environ: Mapping[str, str] | None = None
) -> ImapSettings:
    """Environment variables win over the settings file. A None file means .env when it exists."""
    environ = os.environ if environ is None else environ
    if env_file is None:
        default = Path(".env")
        values = _env_file_values(default) if default.is_file() else {}
    else:
        values = _env_file_values(env_file)
    values.update({key: value for key, value in environ.items() if key.startswith(PREFIX)})
    missing = [name for name in (USER, PASSWORD) if not values.get(name, "").strip()]
    if missing:
        raise MailError(f"set {', '.join(missing)} in .env or in the environment")
    try:
        port = int(values.get(PORT) or 993)
    except ValueError as exc:
        raise MailError(f"{PORT} must be a number") from exc
    folder = values.get(FOLDER, "").strip() or DEFAULT_FOLDER
    # One label for job alerts, never the whole mailbox.
    if folder.casefold() == "inbox" or folder.casefold().startswith(("[gmail]", "[google mail]")):
        raise MailError(f"{FOLDER} must name a label for job alerts only, not {folder}")
    return ImapSettings(
        host=values.get(HOST, "").strip() or DEFAULT_HOST,
        user=values[USER].strip(),
        password=values[PASSWORD],
        port=port,
        folder=folder,
    )


def _connect(settings: ImapSettings) -> imaplib.IMAP4:
    # The default context of imaplib does not check the server certificate; this one does.
    return imaplib.IMAP4_SSL(
        settings.host,
        settings.port,
        ssl_context=ssl.create_default_context(),
        timeout=TIMEOUT_SECONDS,
    )


def _ok(reply: tuple, step: str) -> list:
    status, data = reply
    if status != "OK":
        raise MailError(f"the mail server refused {step}")
    return data


class ImapMailSource:
    def __init__(
        self,
        settings: ImapSettings,
        *,
        today: date,
        since_days: int = 14,
        limit: int = 50,
        connect: Callable[[ImapSettings], imaplib.IMAP4] = _connect,
    ):
        self._settings = settings
        self._since = today - timedelta(days=since_days)
        self._limit = limit
        self._connect = connect

    def fetch(self) -> Iterator[RawMail]:
        """The newest messages of the folder since the chosen day, oldest first."""
        try:
            connection = self._connect(self._settings)
            try:
                connection.login(self._settings.user, self._settings.password)
                yield from self._read(connection)
            finally:
                # Never CLOSE: on a writable folder it would remove deleted messages.
                connection.logout()
        # ValueError covers a non-ASCII user name, password, or folder.
        except (imaplib.IMAP4.error, OSError, ValueError) as exc:
            raise MailError(f"the mailbox could not be read ({type(exc).__name__})") from exc

    def _read(self, connection: imaplib.IMAP4) -> Iterator[RawMail]:
        folder = self._settings.folder.replace("\\", "\\\\").replace('"', '\\"')
        opened = connection.select(f'"{folder}"', readonly=True)
        _ok(opened, f"opening the label {self._settings.folder} (create it in Gmail first)")
        since = f"{self._since.day:02d}-{_MONTHS[self._since.month - 1]}-{self._since.year}"
        found = _ok(connection.uid("SEARCH", None, "SINCE", since), "the search")
        uids = found[0].split()[-self._limit :] if found and found[0] else []
        for uid in uids:
            name = uid.decode("ascii")
            size = _ok(connection.uid("FETCH", name, "(RFC822.SIZE)"), "a size request")
            if _size(size) > MAX_MAIL_BYTES:
                # Reported by the parser as too large, without downloading it.
                yield RawMail(
                    f"message {name}",
                    b"\0" * (MAX_MAIL_BYTES + 1),
                    key=f"too large: {self._settings.folder} {name}",
                )
                continue
            data = _ok(connection.uid("FETCH", name, "(BODY.PEEK[])"), "a message request")
            body = next((item[1] for item in data if isinstance(item, tuple)), None)
            if body is not None:
                yield RawMail(f"message {name}", body)


def _size(data: list) -> int:
    for item in data:
        raw = item[0] if isinstance(item, tuple) else item
        words = raw.replace(b"(", b" ").replace(b")", b" ").split() if raw else []
        if b"RFC822.SIZE" in words:
            return int(words[words.index(b"RFC822.SIZE") + 1])
    # A size the server does not say is not a small size: do not download the message.
    return MAX_MAIL_BYTES + 1


class EmlDirectorySource:
    """Saved messages on disk: for trying the parser, and for alerts you export by hand."""

    def __init__(self, directory: Path):
        self._directory = directory

    def fetch(self) -> Iterator[RawMail]:
        if not self._directory.is_dir():
            raise MailError(f"directory does not exist: {self._directory}")
        for path in sorted(self._directory.glob("*.eml")):
            try:
                data = path.read_bytes()
            except OSError as exc:
                raise MailError(f"could not read {path.name}") from exc
            yield RawMail(path.name, data)
