"""Layer: test.
Role: Splitting fictional job-alert emails into postings without inventing fields.
Depends on: adapters, application, and the files in examples/mail.
"""

from datetime import date
from email.message import EmailMessage
from pathlib import Path

import pytest

from jobwatch_intake.adapters.outbound.alert_email import (
    MAX_MAIL_BYTES,
    EmailAlertParser,
    clean_url,
    parse_deadline,
)
from jobwatch_intake.application.ingest_alerts import MailError, RawMail

MAIL = Path(__file__).resolve().parents[2] / "examples" / "mail"


def parse(name: str):
    return EmailAlertParser().parse(RawMail(name, (MAIL / name).read_bytes()))


def message(plain: str = "", html: str = "") -> RawMail:
    built = EmailMessage()
    built["Subject"] = "alert"
    built.set_content(plain or "")
    if html:
        built.add_alternative(html, subtype="html")
    return RawMail("made", built.as_bytes())


def test_card_layout_keeps_only_what_the_email_says():
    parsed = parse("alert-cards.eml")
    engineer, short, no_company = parsed.postings
    assert (engineer.title, engineer.company, engineer.location) == (
        "Data Engineer",
        "Northwind Analytics Oy",
        "Helsinki",
    )
    # The tracking keys are gone, so the same posting keeps one id in the next email.
    assert engineer.url == "https://example.invalid/jobs/2001"
    assert engineer.language == "en" and engineer.deadline is None
    assert engineer.text.startswith("Data Engineer\nNorthwind Analytics Oy · Helsinki\n")
    assert short.description_chars < 150 and short.language is None
    assert no_company.company is None and no_company.location is None
    assert parsed.unrecognized == 0


def test_labelled_html_is_read_and_the_footer_is_left_out():
    (posting,) = parse("alert-labelled.eml").postings
    assert (posting.title, posting.company, posting.location) == (
        "Analytics Developer",
        "Polar Metrics Oy",
        "Tampere",
    )
    assert posting.deadline == date(2027, 2, 15)
    assert posting.url == "https://example.invalid/jobs/2004"
    assert "unsubscribe" not in posting.text.lower() and "color" not in posting.text
    assert posting.description_chars >= 150


def test_a_block_with_a_link_in_no_known_layout_is_counted_not_guessed():
    parsed = EmailAlertParser().parse(
        message("See all 40 jobs: https://example.invalid/all\n\nHello there")
    )
    assert parsed.postings == () and parsed.unrecognized == 1


def test_html_is_used_when_the_plain_part_lists_nothing():
    html = (
        "<table><tr><td><h3>QA Engineer</h3><p>Tiny Tests Oy - Turku</p><p>Test things.</p>"
        "<a href='https://example.invalid/jobs/9'>View</a></td></tr></table>"
    )
    (posting,) = EmailAlertParser().parse(message("Open this in a browser.", html)).postings
    assert (posting.title, posting.company, posting.location) == (
        "QA Engineer",
        "Tiny Tests Oy",
        "Turku",
    )


def test_labelled_finnish_fields_are_read():
    text = (
        "Tehtävä: Ohjelmistokehittäjä\nYritys: Keksitty Oy\nSijainti: Oulu\n"
        "Hakuaika päättyy: 3.3.2027\nKieli: suomi\nKehitämme palveluita."
    )
    (posting,) = EmailAlertParser().parse(message(text)).postings
    assert (posting.company, posting.language, posting.deadline) == (
        "Keksitty Oy",
        "fi",
        date(2027, 3, 3),
    )


def test_a_broken_charset_does_not_stop_the_message():
    raw = (
        b"Subject: x\nContent-Type: text/plain; charset=no-such-charset\n\n"
        b"Title: Dev\nCompany: Made Up Oy\n"
    )
    (posting,) = EmailAlertParser().parse(RawMail("odd", raw)).postings
    assert posting.company == "Made Up Oy"


def test_an_oversized_message_is_refused():
    with pytest.raises(MailError):
        EmailAlertParser().parse(RawMail("big", b"x" * (MAX_MAIL_BYTES + 1)))


@pytest.mark.parametrize("value", ("soon", "31.2.2027", "2027-13-01", "12/10/2027", ""))
def test_an_unreadable_deadline_stays_empty(value):
    assert parse_deadline(value) is None


def test_only_tracking_keys_are_removed_from_a_link():
    assert clean_url("https://example.invalid/view?id=7&utm_source=a&trk=b.") == (
        "https://example.invalid/view?id=7"
    )
    assert parse_deadline("15 December 2027") == date(2027, 12, 15)


def test_a_labelled_second_line_is_not_taken_as_the_company():
    card = "Data Engineer\nApply by: 1.3.2027\nhttps://example.invalid/jobs/7"
    (posting,) = EmailAlertParser().parse(message(card)).postings
    assert posting.company is None and posting.deadline == date(2027, 3, 1)
