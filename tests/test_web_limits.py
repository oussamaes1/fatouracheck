import time

import pytest
from fastapi.testclient import TestClient

from fatouracheck.pdf import UnreadablePdf
from fatouracheck.web import app as web
from fatouracheck.web.limits import RateLimit, read_pdf_safely
from tests.test_rules import EXAMPLES

client = TestClient(web.app)


@pytest.fixture(autouse=True)
def fresh_limits(monkeypatch):
    monkeypatch.setattr(web, "REQUESTS", RateLimit(5))
    monkeypatch.setattr(web, "PDFS", RateLimit(2))


def _sleep(data, answer):
    time.sleep(60)


def _crash(data, answer):
    raise SystemExit(1)


def test_limit_starts_again_every_minute():
    now = [0]
    limit = RateLimit(2, clock=lambda: now[0])
    assert [limit.allows("a") for _ in range(3)] == [True, True, False]
    assert limit.allows("b")
    now[0] = 60
    assert limit.allows("a")


def test_too_many_requests():
    codes = [client.post("/api/check", json={}).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
    assert client.get("/").status_code == 200


def test_pdfs_have_a_lower_limit():
    data = (EXAMPLES / "good.pdf").read_bytes()
    codes = [client.post("/api/read-pdf", files={"file": ("a.pdf", data)}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_visitors_behind_a_proxy_are_counted_apart(monkeypatch):
    def send(address):
        return client.post("/api/check", json={}, headers={"x-visitor": address}).status_code
    monkeypatch.setenv("CLIENT_IP_HEADER", "x-visitor")
    assert [send("1.1.1.1") for _ in range(6)][-1] == 429 and send("2.2.2.2") == 200
    monkeypatch.delenv("CLIENT_IP_HEADER")  # without the setting, the header is not trusted
    assert [send(str(i)) for i in range(6)][-1] == 429


def test_slow_pdf_is_stopped():
    start = time.monotonic()
    with pytest.raises(UnreadablePdf, match="too long"):
        read_pdf_safely(b"", seconds=0.5, job=_sleep)
    assert time.monotonic() - start < 10


def test_crash_while_reading_a_pdf():
    with pytest.raises(UnreadablePdf):
        read_pdf_safely(b"", job=_crash)


@pytest.mark.parametrize("value, link", [
    ("", web.ISSUES), ("a@example.com", "mailto:a@example.com"), ("https://example.com/?a=1&b=2", "https://example.com/?a=1&amp;b=2"),
    ("wa.me/212600000000", "https://wa.me/212600000000"), ("javascript:alert(1)", web.ISSUES),
])
def test_contact_link(monkeypatch, value, link):
    monkeypatch.setenv("CONTACT", value)
    assert f'href="{link}"' in client.get("/").text
