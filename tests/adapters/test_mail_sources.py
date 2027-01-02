"""Layer: test.
Role: The IMAP source only reads, and its settings never show the password. No server is used.
Depends on: adapters.
"""

import imaplib
from datetime import date
from pathlib import Path

import pytest

from jobwatch_intake.adapters.outbound import mail_sources
from jobwatch_intake.adapters.outbound.mail_sources import (
    EmlDirectorySource,
    ImapMailSource,
    ImapSettings,
    load_settings,
)
from jobwatch_intake.application.ingest_alerts import MailError

SETTINGS = ImapSettings("imap.example.invalid", "jobs@example.invalid", "made-up-pass", folder='Job "a"')


class FakeImap:
    def __init__(self, bodies: dict[str, bytes], fail_login: bool = False):
        self.bodies = bodies
        self.fail_login = fail_login
        self.commands: list[tuple] = []

    def login(self, user, password):
        if self.fail_login:
            raise imaplib.IMAP4.error(f"bad login for {password}")
        return "OK", [b""]

    def select(self, folder, readonly=False):
        self.commands.append(("SELECT", folder, readonly))
        return "OK", [b"2"]

    def uid(self, command, *args):
        self.commands.append((command, *args))
        if command == "SEARCH":
            return "OK", [" ".join(self.bodies).encode()]
        uid, what = args
        if what == "(RFC822.SIZE)":
            return "OK", [f"1 (UID {uid} RFC822.SIZE {len(self.bodies[uid])})".encode()]
        return "OK", [(f"1 (UID {uid} BODY[] {{1}}".encode(), self.bodies[uid]), b")"]

    def logout(self):
        self.commands.append(("LOGOUT",))


def source(fake: FakeImap, **more) -> ImapMailSource:
    return ImapMailSource(SETTINGS, today=date(2027, 1, 15), connect=lambda _s: fake, **more)


def test_the_folder_is_opened_read_only_and_bodies_are_peeked():
    fake = FakeImap({"4": b"old", "5": b"middle", "9": b"new"})
    messages = list(source(fake, since_days=14, limit=2).fetch())
    assert [(m.label, m.data) for m in messages] == [("message 5", b"middle"), ("message 9", b"new")]
    assert fake.commands[0] == ("SELECT", '"Job \\"a\\""', True)
    assert fake.commands[1] == ("SEARCH", None, "SINCE", "01-Jan-2027")
    assert {command[0] for command in fake.commands} == {"SELECT", "SEARCH", "FETCH", "LOGOUT"}
    fetched = {command[2] for command in fake.commands if command[0] == "FETCH"}
    assert fetched == {"(RFC822.SIZE)", "(BODY.PEEK[])"}


def test_an_oversized_message_is_not_downloaded(monkeypatch):
    monkeypatch.setattr(mail_sources, "MAX_MAIL_BYTES", 3)
    fake = FakeImap({"1": b"too large"})
    (mail,) = source(fake).fetch()
    assert mail.data == b"\0" * 4
    assert ("FETCH", "1", "(BODY.PEEK[])") not in fake.commands


def test_a_failed_login_does_not_show_the_password():
    fake = FakeImap({}, fail_login=True)
    with pytest.raises(MailError) as error:
        list(source(fake).fetch())
    assert "made-up-pass" not in str(error.value)
    assert "made-up-pass" not in repr(SETTINGS)
    assert fake.commands == [("LOGOUT",)]


def test_settings_come_from_the_file_and_the_environment_wins(tmp_path: Path):
    settings_file = tmp_path / "mail-settings.txt"
    settings_file.write_text(
        "# comment\nexport JOBWATCH_IMAP_HOST=imap.example.invalid\n"
        'JOBWATCH_IMAP_USER="file@example.invalid"\n'
        "JOBWATCH_IMAP_PASSWORD=abcd efgh #1\nOTHER_SECRET=ignored\n",
        encoding="utf-8",
    )
    loaded = load_settings(settings_file, {"JOBWATCH_IMAP_USER": "env@example.invalid"})
    assert (loaded.host, loaded.user, loaded.port, loaded.folder) == (
        "imap.example.invalid",
        "env@example.invalid",
        993,
        "jobwatch",
    )
    assert loaded.password == "abcd efgh #1"


def test_missing_settings_are_named(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no settings file here
    with pytest.raises(MailError, match="JOBWATCH_IMAP_USER, JOBWATCH_IMAP_PASSWORD"):
        load_settings(None, {})
    with pytest.raises(MailError):
        load_settings(tmp_path / "absent.txt", {})


def test_a_missing_eml_directory_is_an_error(tmp_path: Path):
    with pytest.raises(MailError):
        list(EmlDirectorySource(tmp_path / "no").fetch())


def test_a_message_of_unknown_size_is_not_downloaded():
    class NoSize(FakeImap):
        def uid(self, command, *args):
            if command == "FETCH" and args[1] == "(RFC822.SIZE)":
                self.commands.append((command, *args))
                return "OK", [b"1 (UID 1)"]
            return super().uid(command, *args)

    fake = NoSize({"1": b"text"})
    (mail,) = source(fake).fetch()
    assert len(mail.data) == mail_sources.MAX_MAIL_BYTES + 1
    assert ("FETCH", "1", "(BODY.PEEK[])") not in fake.commands


@pytest.mark.parametrize("folder", ("INBOX", "inbox", "[Gmail]/All Mail", "[Google Mail]/Spam"))
def test_the_whole_mailbox_is_refused(tmp_path: Path, monkeypatch, folder):
    monkeypatch.chdir(tmp_path)
    environ = {
        "JOBWATCH_IMAP_USER": "jobs@example.invalid",
        "JOBWATCH_IMAP_PASSWORD": "made-up-pass",
        "JOBWATCH_IMAP_FOLDER": folder,
    }
    with pytest.raises(MailError, match="job alerts only"):
        load_settings(None, environ)
    del environ["JOBWATCH_IMAP_FOLDER"]
    loaded = load_settings(None, environ)
    assert (loaded.host, loaded.folder) == ("imap.gmail.com", "jobwatch")
