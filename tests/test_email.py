"""Email validation, building and sending with a fake SMTP server."""

import smtplib

import pytest

import tools.email_sender as es


@pytest.mark.parametrize("address", ["teacher@example.com", "a.b+c@uni.edu.am"])
def test_valid_emails(address):
    assert es.is_valid_email(address)


@pytest.mark.parametrize("address", ["", None, "no-at-sign", "a@b", "a b@c.com", "a@@b.com"])
def test_invalid_emails(address):
    assert not es.is_valid_email(address)


def test_build_email_with_attachment():
    msg = es.build_email("teacher@example.com", "Plan", "Body", "lesson_package.md", "# Package")
    att = list(msg.iter_attachments())
    assert msg["To"] == "teacher@example.com"
    assert att[0].get_filename() == "lesson_package.md"
    assert att[0].get_content_type() == "text/markdown"


@pytest.fixture
def smtp_env(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "bot@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "test-password")


class FakeSMTP:
    """Records what would have been sent."""
    sent = []
    fail_login = False

    def __init__(self, host, port, timeout):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        pass

    def login(self, user, password):
        if FakeSMTP.fail_login:
            raise smtplib.SMTPAuthenticationError(535, b"bad credentials")

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)


@pytest.fixture
def fake_smtp(monkeypatch):
    FakeSMTP.sent, FakeSMTP.fail_login = [], False
    monkeypatch.setattr(es.smtplib, "SMTP", FakeSMTP)
    return FakeSMTP


def test_send_ok(smtp_env, fake_smtp):
    ok, err = es.send_email(es.build_email("teacher@example.com", "S", "B"))
    assert ok and err is None and len(fake_smtp.sent) == 1


def test_invalid_recipient_not_sent(smtp_env, fake_smtp):
    ok, err = es.send_email(es.build_email("not-an-email", "S", "B"))
    assert not ok and "Invalid recipient" in err and fake_smtp.sent == []


def test_missing_credentials(monkeypatch, fake_smtp):
    monkeypatch.setenv("SMTP_USER", "")
    monkeypatch.setenv("SMTP_PASSWORD", "")
    ok, err = es.send_email(es.build_email("teacher@example.com", "S", "B"))
    assert not ok and "not configured" in err and fake_smtp.sent == []


def test_auth_failure_message_has_no_password(smtp_env, fake_smtp):
    fake_smtp.fail_login = True
    ok, err = es.send_email(es.build_email("teacher@example.com", "S", "B"))
    assert not ok and "login failed" in err and "test-password" not in err
