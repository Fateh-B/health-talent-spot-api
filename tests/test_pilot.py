from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock
import pytest
from bson import ObjectId
from fastapi import HTTPException
import main
import document_store as store
from conftest import select_pilot
from test_cloud_scan import cv
from test_identity_diplomas import pdf, upload
from tests_support import PROFILE


@pytest.fixture
def pilot(register, monkeypatch):
    user = register()
    select_pilot(monkeypatch, user)
    scan = Mock()
    monkeypatch.setattr(main, "scan_pdf", scan)
    return user, scan


@pytest.mark.parametrize(
    "key,value",
    [
        ("STAGING_DISABLE_UPLOADS", "true"),
        ("STAGING_DISABLE_UPLOADS", None),
        ("STAGING_UPLOAD_PILOT", None),
        ("STAGING_UPLOAD_PILOT", "TRUE"),
        ("STAGING_UPLOAD_ALLOWED_USER_IDS", None),
        ("STAGING_UPLOAD_ALLOWED_USER_IDS", ""),
        ("STAGING_UPLOAD_ALLOWED_USER_IDS", "*"),
        ("STAGING_UPLOAD_ALLOWED_USER_IDS", "{id},"),
        ("STAGING_UPLOAD_ALLOWED_USER_IDS", "{id},{id}"),
        ("STAGING_UPLOAD_ALLOWED_USER_IDS", "{id},garbage"),
        ("STAGING_UPLOAD_ALLOWED_USER_IDS", " {id}"),
        ("STAGING_UPLOAD_ALLOWED_USER_IDS", "000000000000000000000000"),
        ("SCAN_PROVIDER", "legacy"),
    ],
)
def test_closed(client, pilot, monkeypatch, key, value):
    u, scan = pilot
    if value is None:
        monkeypatch.delenv(key)
    else:
        monkeypatch.setenv(key, value.format(**u))
    assert client.get("/api/my/diplomas").headers["X-Uploads-Disabled"] == "true"
    assert cv(client, pdf()).status_code == 403
    assert upload(client).status_code == 403
    assert (
        client.delete("/api/my/diplomas/" + PROFILE["diplomaIds"][0]).status_code == 403
    )
    assert client.delete("/api/my/cv/" + str(ObjectId())).status_code == 403
    assert not scan.called
    assert (
        client.put(
            "/api/candidates/" + u["id"], json={**PROFILE, "diplomaIds": []}
        ).status_code
        == 200
    )


def test_private_replacement_and_delete(client, pilot):
    u, _ = pilot
    path = "/api/candidates/" + u["id"]
    assert client.put(path, json=PROFILE).status_code == 200
    old = cv(client, pdf()).json()["id"]
    new = cv(client, pdf()).json()["id"]
    assert client.delete("/api/my/cv/" + old).status_code == 404
    assert client.get("/api/my/diplomas").headers["X-Original-CV"] == new
    assert client.delete("/api/my/cv/" + new).status_code == 200
    assert not main.db.files.find_one()
    assert client.get(path + "/cv").status_code == 200


def test_foreign_deletes(client, pilot, register, monkeypatch):
    u, scan = pilot
    original = cv(client, pdf()).json()["id"]
    doc = upload(client).json()["id"]
    monkeypatch.setattr(main, "ENVIRONMENT", "test")
    other = register(email="other@example.test")
    select_pilot(monkeypatch, other)
    monkeypatch.setenv("STAGING_UPLOAD_ALLOWED_USER_IDS", u["id"] + "," + other["id"])
    assert client.delete("/api/my/cv/" + original).status_code == 404
    assert client.delete("/api/my/diplomas/" + doc).status_code == 404
    assert main.db.diplomas.find_one({"_id": ObjectId(doc)})
    assert main.db.files.find_one({"userId": ObjectId(u["id"])})
    assert scan.call_count == 2


def test_delete_refs(client, pilot):
    u, _ = pilot
    oid = ObjectId(u["id"])
    doc = upload(client).json()["id"]
    path = "/api/my/diplomas/" + doc
    assert (
        client.put(
            "/api/candidates/" + u["id"], json={**PROFILE, "diplomaIds": [doc]}
        ).status_code
        == 200
    )
    main.db.candidates.update_one(
        {"userId": oid},
        {"$set": {"profileValidated": True, "verifiedQualificationIds": ["OTHER"]}},
    )
    draft = {"diplomaIds": [doc]}
    assert client.put("/api/my/profile/draft", json=draft).status_code == 200
    assert client.delete(path, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert client.delete(path).json()["validationRevoked"]
    assert client.get("/api/diplomas/" + doc).status_code == 404
    assert client.delete(path).status_code == 404
    assert client.put("/api/my/profile/draft", json=draft).status_code == 422
    assert not main.db.profile_drafts.find_one()["data"]["diplomaIds"]
    p = main.db.candidates.find_one({"userId": oid})
    assert (
        not p["diplomaIds"]
        and not p["verifiedQualificationIds"]
        and not p["profileValidated"]
    )
    assert p["qualificationIds"] == ["OTHER"]
    assert main.db.users.find_one({"_id": oid})["diplomaCount"] == 1


@pytest.mark.parametrize("global_limit", [False, True])
def test_storage_preflight(client, pilot, monkeypatch, global_limit):
    u, scan = pilot
    owner = ObjectId(u["id"])
    assert cv(client, pdf()).status_code == 200
    old = main.db.files.find_one()
    monkeypatch.setenv(
        "STAGING_UPLOAD_TOTAL_MIB" if global_limit else "UPLOAD_USER_MIB", "1"
    )
    main.db.diplomas.insert_one(
        {"userId": ObjectId() if global_limit else owner, "content": bytes(store.MIB)}
    )
    assert cv(client, pdf()).status_code == 413
    assert upload(client).status_code == 413
    assert main.db.files.find_one() == old
    assert scan.call_count == 1


def test_quota_credit_for_replacement(client, pilot, monkeypatch):
    u, scan = pilot
    monkeypatch.setenv("UPLOAD_USER_MIB", "1")
    main.db.files.insert_one({"userId": ObjectId(u["id"]), "content": bytes(store.MIB)})
    assert cv(client, pdf()).status_code == 200
    assert main.db.files.count_documents({}) == 1
    assert scan.call_count == 1


def test_no_scan_on_invalid_or_full(client, pilot, monkeypatch):
    u, scan = pilot
    assert cv(client, b"%PDF-truncated").status_code == 422
    main.db.users.update_one({"_id": ObjectId(u["id"])}, {"$set": {"diplomaCount": 20}})
    assert upload(client).status_code == 409
    monkeypatch.setenv("UPLOAD_USER_MIB", "-2")
    assert cv(client, pdf()).status_code == 503
    scan.assert_not_called()


def test_concurrent_budget(monkeypatch):
    db = main.db
    monkeypatch.setenv("STAGING_UPLOAD_TOTAL_MIB", "1")
    ids = [
        db.users.insert_one({"email": str(i) + "@example.test"}).inserted_id
        for i in range(2)
    ]

    def attempt(uid):
        try:
            with store.write(db, uid, allocating=True) as session:
                store.check_capacity(db, uid, 700000, False, True, session)
                db.files.insert_one(
                    {"userId": uid, "content": bytes(700000)}, session=session
                )
            return True
        except HTTPException as error:
            assert error.status_code in (413, 503)
            return False

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(attempt, ids)) == 1
    assert db.files.count_documents({}) == 1


def test_unlisted_never_parses_file(client, pilot, monkeypatch):
    from starlette.formparsers import MultiPartParser

    monkeypatch.setenv("STAGING_UPLOAD_ALLOWED_USER_IDS", str(ObjectId()))
    parse = Mock(side_effect=AssertionError("unexpected multipart"))
    monkeypatch.setattr(MultiPartParser, "parse", parse)
    assert upload(client).status_code == cv(client, pdf()).status_code == 403
    parse.assert_not_called()


def test_final_capacity_check_preserves_original(client, pilot, monkeypatch):
    _, scan = pilot
    assert cv(client, pdf()).status_code == 200
    before = main.db.files.find_one()
    monkeypatch.setenv("STAGING_UPLOAD_TOTAL_MIB", "1")
    scan.side_effect = lambda content: main.db.diplomas.insert_one(
        {"userId": ObjectId(), "content": bytes(store.MIB)}
    )
    assert cv(client, pdf()).status_code == 413
    assert main.db.files.find_one() == before


def test_storage_abort_preserves_original(client, pilot, monkeypatch):
    from pymongo.collection import Collection
    from pymongo.errors import OperationFailure

    _, scan = pilot
    assert cv(client, pdf()).status_code == 200
    before = main.db.files.find_one()
    update = Collection.update_one

    def failure(collection, *args, **kwargs):
        if collection.name == "files":
            if kwargs.get("session") is not None:
                update(collection, *args, **kwargs)
            raise OperationFailure("simulated failure")
        return update(collection, *args, **kwargs)

    monkeypatch.setattr(Collection, "update_one", failure)
    assert cv(client, pdf()).status_code == 503
    assert main.db.files.find_one() == before
    assert scan.call_count == 2
