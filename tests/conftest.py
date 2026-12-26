"""Tests exclusivement sur un serveur MongoDB local et une base aléatoire dédiée."""

import os
import sys
import secrets
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(
    APP_ENV="test",
    MONGODB_URI="mongodb://127.0.0.1:27019",
    MONGODB_DB="medhire_v3_test_" + secrets.token_hex(6),
    SESSION_SECRET=secrets.token_hex(32),
    COOKIE_SECURE="false",
    COOKIE_SAMESITE="lax",
    FRONTEND_ORIGINS="http://localhost:3000",
    MAIL_MODE="local",
)
import pytest
from fastapi.testclient import TestClient
import main


@pytest.fixture(autouse=True)
def clean_test_db():
    assert main.db.name.startswith("medhire_v3_test_")
    for name in main.db.list_collection_names():
        main.db[name].delete_many({})
    main.ensure_indexes()


@pytest.fixture
def client():
    with TestClient(main.app, headers={"Origin": "http://localhost:3000"}) as c:
        yield c


@pytest.fixture
def register(client):
    def create(role="CANDIDATE", email="candidate@example.test", verified=True):
        result = client.post(
            "/api/auth/signup",
            json={
                "email": email,
                "password": "FictifPassword42!",
                "role": role,
                "name": "Compte Fictif",
                "phone": "0555000000",
            },
        )
        assert result.status_code == 201, result.text
        data = result.json()
        client.headers["X-CSRF-Token"] = data["csrfToken"]
        if verified:
            main.db.users.update_one(
                {"email": email}, {"$set": {"emailVerified": True}}
            )
        if role == "CANDIDATE":
            from bson import ObjectId
            from cv_pdf import generate
            from tests_support import PROFILE

            doc = main.db.diplomas.insert_one(
                {
                    "userId": ObjectId(data["user"]["id"]),
                    "qualificationIds": ["OTHER"]
                    + [
                        row["id"]
                        for row in main.db.catalog.find({"kind": "qualification"})
                    ],
                    "content": generate({"name": "JUSTIFICATIF FICTIF"}, {}),
                }
            ).inserted_id
            PROFILE["diplomaIds"] = [str(doc)]
        return data["user"]

    return create


def select_pilot(monkeypatch, user):
    """Explicit local opt-in, never load hosted settings."""
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    monkeypatch.setenv("SCAN_PROVIDER", "cloudmersive")
    monkeypatch.setenv("STAGING_DISABLE_UPLOADS", "false")
    monkeypatch.setenv("STAGING_UPLOAD_PILOT", "true")
    monkeypatch.setenv("STAGING_UPLOAD_ALLOWED_USER_IDS", str(user["id"]))
