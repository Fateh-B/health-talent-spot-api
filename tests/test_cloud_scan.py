"""Only synthetic documents, in-process HTTP transport and the local test DB."""

from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
import main
import cloud_scan
from test_identity_diplomas import pdf, upload

CLEAN = b'{"CleanResult":true,"FoundViruses":[]}'


@pytest.fixture
def scanner(client, monkeypatch):
    outbound = []
    replies = []
    original = httpx.Client

    def handle(request):
        outbound.append(request)
        assert request.url == "https://api.cloudmersive.com/virus/scan/file"
        assert request.method == "POST"
        assert request.headers["Apikey"] == "synthetic"
        assert b'name="inputFile"; filename="document.pdf"' in request.content
        assert b"private-name" not in request.content
        if not replies:
            raise httpx.ReadTimeout("offline")
        status, body = replies.pop(0)
        return httpx.Response(
            status,
            headers={"Content-Type": "application/json"},
            stream=httpx.ByteStream(body),
        )

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kw: original(transport=httpx.MockTransport(handle), **kw),
    )
    monkeypatch.setenv("SCAN_PROVIDER", "cloudmersive")
    monkeypatch.setenv("CLOUDMERSIVE_API_KEY", "synthetic")
    monkeypatch.setenv("CLOUDMERSIVE_MONTHLY_LIMIT", "10")
    monkeypatch.delenv("SCAN_URL", raising=False)
    monkeypatch.delenv("CLAMAV_HOST", raising=False)
    return outbound, replies


def cv(client, content):
    return client.post(
        "/api/my/cv", files={"file": ("private-name.pdf", content, "application/pdf")}
    )


@pytest.mark.parametrize(
    "reply",
    [
        None,
        (429, CLEAN),
        (500, CLEAN),
        (302, CLEAN),
        (200, b"not-json"),
        (200, b'{"CleanResult":true}'),
        (200, b'{"CleanResult":1,"FoundViruses":[]}'),
        (200, b'{"CleanResult":false,"FoundViruses":null}'),
        (200, b'{"CleanResult":false,"FoundViruses":[{"VirusName":"Synthetic"}]}'),
        (200, b'{"CleanResult":true,"FoundViruses":[{"VirusName":"Synthetic"}]}'),
        (200, b'{"CleanResult":true,"FoundViruses":false}'),
        (200, b'{"CleanResult":true,"FoundViruses":{}}'),
        (200, b'{"CleanResult":true,"FoundViruses":""}'),
        (200, b'{"CleanResult":null,"FoundViruses":null}'),
        (200, b'{"CleanResult":"true","FoundViruses":null}'),
        (200, b'{"FoundViruses":null}'),
        (200, b'{"CleanResult":true,"FoundViruses":[{}],"FoundViruses":null}'),
        (200, b'{"CleanResult":true,"FoundViruses":[{}]}'),
        (200, b'{"CleanResult":false,"FoundViruses":[]}'),
        (200, b'{"CleanResult":false,"CleanResult":true,"FoundViruses":[]}'),
        (200, b'{"CleanResult":true,"FoundViruses":[],"Error":"partial"}'),
        (200, CLEAN + b" " * 16384),
    ],
)
def test_failure_never_replaces_files(client, register, scanner, monkeypatch, reply):
    register()
    old = pdf()
    assert cv(client, old).status_code == 200
    before = main.db.files.find_one()
    count = main.db.diplomas.count_documents({})
    calls, replies = scanner
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    if reply:
        replies.extend([reply, reply])
    assert cv(client, old + b"\n").status_code in (422, 503)
    assert upload(client).status_code in (422, 503)
    assert main.db.files.find_one() == before
    assert main.db.diplomas.count_documents({}) == count
    assert len(calls) == 2


@pytest.mark.parametrize("body", [CLEAN, b'{"CleanResult":true,"FoundViruses":null}'])
def test_clean_verdict_for_both_routes(client, register, scanner, monkeypatch, body):
    register()
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    calls, replies = scanner
    replies.extend([(200, body)] * 2)
    data = pdf()
    assert cv(client, data).status_code == 200
    assert main.db.files.find_one()["content"] == data
    assert upload(client, content=data).status_code == 201
    assert len(calls) == 2


def test_shared_budget(client, register, scanner, monkeypatch):
    register()
    calls, replies = scanner
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    monkeypatch.setenv("CLOUDMERSIVE_MONTHLY_LIMIT", "3")
    assert upload(client).status_code == 503
    replies.extend([(200, CLEAN)] * 2)
    data = pdf()
    assert cv(client, data).status_code == 200
    assert main.db.files.find_one()["content"] == data
    assert data in calls[1].content
    assert upload(client).status_code == 201
    assert cv(client, data).status_code == 429
    assert len(calls) == 3


def test_concurrent_budget():
    def attempt(_):
        try:
            cloud_scan.reserve(main.db.rate_limits, 3)
            return True
        except main.HTTPException as e:
            assert e.status_code == 429
            return False

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(attempt, range(16))) == 3
    assert main.db.rate_limits.find_one()["count"] == 3


def test_frequency(client, register, scanner, monkeypatch):
    register()
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    for _ in range(6):
        assert upload(client).status_code == 503
    assert cv(client, pdf()).status_code == 429
    assert len(scanner[0]) == 6


def test_no_scan_without_verification(client, register, scanner, monkeypatch):
    register(verified=False)
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    assert cv(client, pdf()).status_code == upload(client).status_code == 403
    assert not scanner[0]


def test_staging_lock(client, register, scanner, monkeypatch):
    register()
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    monkeypatch.setenv("STAGING_DISABLE_UPLOADS", "true")
    assert cv(client, pdf()).status_code == upload(client).status_code == 403
    assert not scanner[0]


@pytest.mark.parametrize("limit", ["", "0", "-1", "801", "3.5"])
def test_invalid_budget(scanner, monkeypatch, limit):
    monkeypatch.setenv("CLOUDMERSIVE_MONTHLY_LIMIT", limit)
    with pytest.raises(RuntimeError):
        cloud_scan.settings()


def test_max_pdf_and_excess(client, register, scanner, monkeypatch):
    register()
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    from io import BytesIO
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject

    def document(size):
        writer = PdfWriter()
        page = writer.add_blank_page(width=200, height=200)
        stream = DecodedStreamObject()
        stream.set_data(b" " * size)
        page[NameObject("/Contents")] = writer._add_object(stream)
        out = BytesIO()
        writer.write(out)
        return out.getvalue()

    padded = document(2 * 2097152 - len(document(2097152)))
    assert len(padded) == 2097152
    scanner[1].append((200, CLEAN))
    assert cv(client, padded).status_code == 200
    assert cv(client, padded + b" ").status_code == 413
    assert len(scanner[0]) == 1
    assert main.db.files.find_one()["content"] == padded


def test_counter_unavailable(client, register, scanner, monkeypatch):
    from pymongo.errors import AutoReconnect

    register()
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")

    def fail(*args):
        raise AutoReconnect()

    monkeypatch.setattr(cloud_scan, "reserve", fail)
    assert cv(client, pdf()).status_code == 503
    assert not scanner[0]
    assert not main.db.files.find_one()


def test_no_fallback(client, register, scanner, monkeypatch):
    register()
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    monkeypatch.delenv("CLOUDMERSIVE_API_KEY")
    monkeypatch.setenv("SCAN_URL", "https://example.invalid")
    assert cv(client, pdf()).status_code == 503
    assert not scanner[0]
    assert not main.db.files.find_one()


def test_busy_does_not_consume_quota(client, register, scanner, monkeypatch):
    register()
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    with main._pdf_slot:
        assert cv(client, pdf()).status_code == 503
    assert not scanner[0]


def test_shared_ip_limit(client, register, scanner, monkeypatch):
    from types import SimpleNamespace

    register()
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    request = SimpleNamespace(client=SimpleNamespace(host="testclient"))
    for _ in range(30):
        main.throttle(request, "pdf", 30)
    assert upload(client).status_code == 429
    assert not scanner[0]
