from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlsplit
import hashlib

import httpx
import pytest
import main
import email_delivery


@pytest.fixture(autouse=True)
def clean_test_db(monkeypatch):
    """Tests isolés sans serveur Mongo, scanner ni fournisseur réel."""
    monkeypatch.setattr(main, "db", MagicMock())
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    monkeypatch.setattr(main, "ALLOWED_ORIGINS", ["https://ui.example.test"])
    for key, value in dict(
        PUBLIC_FRONTEND_URL="https://ui.example.test",
        MAIL_MODE="brevo",
        MAIL_FROM="sender@example.test",
        BREVO_API_KEY="fake",
        COOKIE_SECURE="true",
        SCAN_URL="https://scan.example.test/scan",
        SCAN_TOKEN="fake",
    ).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(httpx, "post", MagicMock())


@pytest.mark.parametrize(
    "key", ["BREVO_API_KEY", "MAIL_FROM", "SCAN_TOKEN", "SCAN_URL"]
)
def test_configuration(monkeypatch, key):
    main.validate_runtime()
    monkeypatch.delenv("CLAMAV_HOST", raising=False)
    monkeypatch.delenv(key)
    with pytest.raises(RuntimeError):
        main.validate_runtime()


@pytest.mark.parametrize("purpose", ["verify", "reset"])
def test_account_link(purpose):
    httpx.post.return_value = httpx.Response(201, json={"messageId": "test"})
    main.issue_email_token({"_id": 1, "email": "test@example.test"}, purpose)
    assert httpx.post.call_args.args == ("https://api.brevo.com/v3/smtp/email",)
    link = httpx.post.call_args.kwargs["json"]["textContent"].splitlines()[-1]
    assert link.startswith("https://ui.example.test/account-action?")
    query = parse_qs(urlsplit(link).query)
    assert query["purpose"] == [purpose]
    record = main.db.tokens.insert_one.call_args.args[0]
    assert record["digest"] == hashlib.sha256(query["token"][0].encode()).hexdigest()
    main.db.users.update_one.assert_not_called()


def test_mail_failure():
    httpx.post.return_value = httpx.Response(429)
    with pytest.raises(main.HTTPException) as error:
        main.issue_email_token({"_id": 1, "email": "test@example.test"}, "verify")
    assert error.value.status_code == 503
    main.db.tokens.insert_one.assert_not_called()


@pytest.mark.parametrize("status", [201, 503])
def test_notifications(status):
    httpx.post.return_value = httpx.Response(status, json={"messageId": "test"})
    queue = main.db.email_queue
    queue.find_one_and_update.return_value = dict(
        _id=1,
        userId=2,
        to="test@example.test",
        subject="Test",
        body="Test",
        url="/jobs",
        attempts=1,
    )
    main.db.users.find_one.return_value = {"_id": 2}
    assert email_delivery.flush(main.db, "staging", 1) == int(status == 201)
    assert queue.update_one.call_args.args[1]["$set"]["state"] == (
        "SENT" if status == 201 else "PENDING"
    )


def test_scan():
    content = b"fixture"
    digest = hashlib.sha256(content).hexdigest()
    for status, verdict, value in [
        (200, "infected", digest),
        (200, "clean", "wrong"),
        (503, "clean", digest),
        (200, "clean", digest),
    ]:
        httpx.post.return_value = httpx.Response(
            status, json={"verdict": verdict, "sha256": value}
        )
        if status == 200 and verdict == "clean" and value == digest:
            main.scan_pdf(content)
        else:
            with pytest.raises(ValueError):
                main.scan_pdf(content)
    assert httpx.post.call_args.kwargs["follow_redirects"] is False


def test_session_cookie():
    response = main.Response()
    main.write_cookie(response, "fake", "csrf")
    cookie = response.headers["set-cookie"]
    assert all(
        part in cookie for part in ["HttpOnly", "SameSite=lax", "Secure", "Path=/"]
    )
    assert "domain=" not in cookie.lower()


def test_gateway(monkeypatch):
    from fastapi.testclient import TestClient
    import scan_gateway

    scanner = MagicMock()
    monkeypatch.setattr(scan_gateway, "scan_clamd", scanner)
    client = TestClient(scan_gateway.app)
    content = b"%PDF-fixture"
    assert client.post("/scan", content=content).status_code == 401
    client.headers.update(
        {"Authorization": "Bearer fake", "Content-Type": "application/pdf"}
    )
    assert client.post("/scan", content=b"x" * 2097153).status_code == 413
    scanner.assert_not_called()
    assert client.post("/scan", content=content).json() == {
        "verdict": "clean",
        "sha256": hashlib.sha256(content).hexdigest(),
    }
    scanner.side_effect = ValueError()
    assert client.post("/scan", content=content).status_code == 503


@pytest.mark.parametrize("reply", [b"stream: OK\0", b"stream: FOUND\0", b"stream: OK"])
def test_clamd(monkeypatch, reply):
    import io
    import antivirus

    monkeypatch.setenv("CLAMAV_HOST", "localhost")
    conn = MagicMock()
    monkeypatch.setattr(antivirus.socket, "create_connection", conn)
    client = conn.return_value.__enter__.return_value
    client.makefile.return_value = io.BytesIO(reply)
    if reply == b"stream: OK\0":
        antivirus.scan_clamd(b"test")
    else:
        with pytest.raises(ValueError):
            antivirus.scan_clamd(b"test")
    assert (
        b"".join(call.args[0] for call in client.sendall.call_args_list)
        == b"zINSTREAM\0\0\0\0\x04test\0\0\0\0"
    )


def test_staging_without_scanner(monkeypatch):
    for key in ("SCAN_URL", "SCAN_TOKEN", "CLAMAV_HOST", "STAGING_DISABLE_UPLOADS"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(RuntimeError):
        main.validate_runtime()
    monkeypatch.setenv("STAGING_DISABLE_UPLOADS", "true")
    main.validate_runtime()
    monkeypatch.delenv("BREVO_API_KEY")
    with pytest.raises(RuntimeError):
        main.validate_runtime()


@pytest.mark.parametrize(
    "env,flag", [("production", "true"), ("staging", "yes"), ("development", "true")]
)
def test_invalid_upload_configuration(monkeypatch, env, flag):
    monkeypatch.setattr(main, "ENVIRONMENT", env)
    monkeypatch.setenv("STAGING_DISABLE_UPLOADS", flag)
    with pytest.raises(RuntimeError):
        main.validate_runtime()


@pytest.mark.parametrize("route", ["/api/my/cv", "/api/my/diplomas"])
def test_block_before_multipart(monkeypatch, route):
    from fastapi.testclient import TestClient
    from starlette.formparsers import MultiPartParser

    monkeypatch.setenv("STAGING_DISABLE_UPLOADS", "true")
    parser = MagicMock(side_effect=AssertionError("unexpected multipart"))
    monkeypatch.setattr(MultiPartParser, "parse", parser)
    client = TestClient(main.app, headers={"Origin": "https://ui.example.test"})
    response = client.post(
        route, files={"file": ("test.pdf", b"%PDF-test", "application/pdf")}
    )
    assert response.status_code == 403
    assert response.json()["detail"] == main.UPLOAD_REFUSAL
    parser.assert_not_called()
    file = MagicMock()
    with pytest.raises(main.HTTPException) as exc:
        main.read_safe_pdf(file)
    assert exc.value.status_code == 403
    file.file.read.assert_not_called()
    httpx.post.assert_not_called()
