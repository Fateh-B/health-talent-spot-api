import asyncio
import multiprocessing
from io import BytesIO
from unittest.mock import MagicMock, patch

import httpx
import pytest
from pymongo import MongoClient
from pypdf import PdfReader

import scan_diagnostic as diag

REAL_CLIENT = httpx.Client
CLEAN = b'{"CleanResult":true,"FoundViruses":null}'


@pytest.fixture
def main():
    # Spawned workers only need the scanner, not FastAPI's environment setup.
    import main as app_module

    return app_module


@pytest.fixture
def armed(main, monkeypatch):
    monkeypatch.setattr(diag, "STAGING_DB", main.db.name)
    monkeypatch.setenv("CLOUDMERSIVE_DIAGNOSTIC_ONCE", "true")
    monkeypatch.setenv("STAGING_DISABLE_UPLOADS", "true")
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("SCAN_PROVIDER", "cloudmersive")
    monkeypatch.setenv("CLOUDMERSIVE_MONTHLY_LIMIT", "100")
    monkeypatch.setenv("CLOUDMERSIVE_API_KEY", "fiction-only")
    monkeypatch.delenv("SCAN_URL", raising=False)
    monkeypatch.delenv("CLAMAV_HOST", raising=False)
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            200,
            stream=httpx.ByteStream(CLEAN),
            headers={"Content-Type": "application/json"},
        )

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw),
    )
    return calls


@pytest.mark.parametrize(
    "name,value",
    [
        ("CLOUDMERSIVE_DIAGNOSTIC_ONCE", None),
        ("CLOUDMERSIVE_DIAGNOSTIC_ONCE", "false"),
        ("APP_ENV", "production"),
        ("APP_ENV", "development"),
        ("APP_ENV", "test"),
        ("STAGING_DISABLE_UPLOADS", None),
        ("STAGING_DISABLE_UPLOADS", "false"),
        ("SCAN_PROVIDER", "legacy"),
    ],
)
def test_gates(main, armed, monkeypatch, name, value):
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)
    diag.run_once(main.db)
    assert not armed and not main.db.internal_diagnostics.find_one()


def test_database_guard(main, armed, monkeypatch):
    monkeypatch.setattr(diag, "STAGING_DB", "other")
    diag.run_once(main.db)
    assert not armed and not main.db.internal_diagnostics.find_one()


def test_startup_twice(main, armed, monkeypatch, caplog):
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    monkeypatch.setattr(main, "ensure_indexes", lambda: None)
    monkeypatch.setenv("EMAIL_WORKER_ENABLED", "false")

    async def start():
        async with main.lifespan(main.app):
            assert main.uploads_disabled()

    asyncio.run(start())
    asyncio.run(start())
    assert len(armed) == 1
    request = armed[0]
    assert request.url == "https://api.cloudmersive.com/virus/scan/file"
    data = request.content
    pdf = data[data.index(b"%PDF-") : data.index(b"%%EOF") + 5]
    assert len(PdfReader(BytesIO(pdf), strict=True).pages) == 1
    record = main.db.internal_diagnostics.find_one()
    assert set(record) == {
        "_id",
        "status",
        "startedAt",
        "http",
        "count",
        "verdict",
        "found",
    }
    assert record["status"] == "accepted" and record["http"] == 200
    assert record["verdict"] == "clean" and record["found"] == "null"
    assert record["count"] == main.db.rate_limits.find_one()["count"] == 1
    assert not main.db.files.find_one() and not main.db.diplomas.find_one()
    assert "already_reserved" in caplog.text
    for private in ["fiction-only", "Apikey", "%PDF", "inputFile"]:
        assert private not in caplog.text
    assert not any(
        "diagnostic" in route.path
        for route in main.app.routes
        if hasattr(route, "path")
    )


@pytest.mark.parametrize(
    "code,body,status",
    [
        (None, b"", "unavailable"),
        (429, CLEAN, "unavailable"),
        (
            200,
            b'{"CleanResult":false,"FoundViruses":[{"VirusName":"fiction-only"}]}',
            "rejected",
        ),
        (200, b'{"CleanResult":true}', "unavailable"),
        (200, b'{"CleanResult":true,"FoundViruses":[]}', "accepted"),
    ],
)
def test_outcome_consumed_once(main, armed, monkeypatch, caplog, code, body, status):
    def handle(request):
        armed.append(request)
        if code is None:
            raise httpx.ReadTimeout("fiction-only")
        return httpx.Response(
            code,
            stream=httpx.ByteStream(body),
            headers={"Content-Type": "application/json"},
        )

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handle), **kw),
    )
    for _ in range(3):
        diag.run_once(main.db)
    record = main.db.internal_diagnostics.find_one()
    assert len(armed) == 1 and record["http"] == code and record["status"] == status
    assert record["count"] == 1
    assert "fiction-only" not in caplog.text
    assert not main.db.files.find_one() and not main.db.diplomas.find_one()


def test_uncertain_write(main, armed, caplog):
    db = MagicMock()
    db.name = main.db.name
    db.get_collection.return_value.insert_one.side_effect = TimeoutError("fiction-only")
    diag.run_once(db)
    assert not armed and "reservation_unconfirmed" in caplog.text
    assert "fiction-only" not in caplog.text


def test_crash_leaves_permanent_lock(main, armed):
    with (
        patch.object(diag, "_blank_pdf", side_effect=SystemExit),
        pytest.raises(SystemExit),
    ):
        diag.run_once(main.db)
    diag.run_once(main.db)
    assert not armed and main.db.internal_diagnostics.find_one()["status"] == "reserved"


def test_exhausted(main, armed):
    main.cloud_scan.reserve(main.db.rate_limits, 1)
    main.db.rate_limits.update_one({}, {"$set": {"count": 100}})
    diag.run_once(main.db)
    assert (
        not armed
        and main.db.internal_diagnostics.find_one()["status"] == "quota_exhausted"
    )


def worker(name, barrier, calls):
    assert name.startswith("medhire_v3_test_")
    diag.STAGING_DB = name

    def handle(request):
        with calls.get_lock():
            calls.value += 1
        return httpx.Response(
            200,
            stream=httpx.ByteStream(CLEAN),
            headers={"Content-Type": "application/json"},
        )

    with (
        MongoClient("mongodb://127.0.0.1:27019") as client,
        patch.object(
            httpx,
            "Client",
            lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handle), **kw),
        ),
    ):
        barrier.wait(timeout=20)
        diag.run_once(client[name])


def test_simultaneous_processes(main, armed):
    ctx = multiprocessing.get_context("spawn")
    barrier, calls = ctx.Barrier(4), ctx.Value("i", 0)
    processes = [
        ctx.Process(target=worker, args=(main.db.name, barrier, calls))
        for _ in range(4)
    ]
    for p in processes:
        p.start()
    for p in processes:
        p.join(30)
        assert p.exitcode == 0
    assert calls.value == 1
    assert main.db.internal_diagnostics.count_documents({}) == 1
    assert main.db.rate_limits.find_one()["count"] == 1
