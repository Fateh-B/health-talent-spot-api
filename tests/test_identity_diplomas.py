from io import BytesIO
from bson import ObjectId
from pypdf import PdfWriter
import main
from matching import compare
from tests_support import PROFILE, JOB, candidate, pharmacy, login_as
from test_v3 import admin_login


def pdf():
    out = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(out)
    return out.getvalue()


def upload(client, qualification="OTHER", content=None):
    return client.post(
        "/api/my/diplomas",
        data={"qualificationId": qualification},
        files={
            "file": (
                "diplome.pdf",
                pdf() if content is None else content,
                "application/pdf",
            )
        },
    )


def test_identity_and_multiple_mandatory_private_documents(client, register):
    pharmacy(client, register)
    user = candidate(client, register, visibility="VERIFIED")
    one, two = upload(client), upload(client, "doctorat-pharmacie")
    assert one.status_code == two.status_code == 201
    ids = [one.json()["id"], two.json()["id"]]
    payload = {
        **PROFILE,
        "birthName": "ben said",
        "givenNames": "amel ines",
        "usageName": "ben ali",
        "gender": "FEMME",
        "qualificationIds": ["OTHER", "doctorat-pharmacie"],
        "diplomaIds": ids,
        "visibility": "VERIFIED",
    }
    result = client.put("/api/candidates/" + user["id"], json=payload)
    assert result.status_code == 200, result.text
    assert result.json()["name"] == "Amel Ines Ben Ali"
    assert result.json()["birthName"] == "Ben Said"
    assert not result.json()["profileValidated"]
    assert client.get("/api/diplomas/" + ids[0]).content == pdf()
    for key in ("birthName", "givenNames", "gender", "diplomaIds"):
        bad = dict(payload)
        bad.pop(key)
        assert client.put("/api/candidates/" + user["id"], json=bad).status_code == 422
    assert (
        client.put(
            "/api/candidates/" + user["id"], json={**payload, "diplomaIds": ids[:1]}
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/candidates/" + user["id"], json={**payload, "otherQualification": ""}
        ).status_code
        == 422
    )
    login_as(client, "pharmacie@example.test", "RECRUITER")
    public = client.get("/api/candidates/" + user["id"]).json()
    for key in ("birthName", "givenNames", "usageName", "gender", "diplomaIds"):
        assert key not in public
    assert client.get("/api/diplomas/" + ids[0]).status_code == 404
    assert upload(client).status_code == 403
    other = register(email="other@example.test")
    assert client.get("/api/diplomas/" + ids[0]).status_code == 404
    assert client.put("/api/candidates/" + other["id"], json=payload).status_code == 422
    admin_login(client)
    assert client.get("/api/diplomas/" + ids[0]).status_code == 200
    assert (
        client.put(
            "/api/admin/candidates/" + user["id"] + "/qualifications",
            json={
                "qualificationIds": ["doctorat-pharmacie"],
                "evidence": "Deux documents fictifs consultés pendant ce test.",
            },
        ).status_code
        == 200
    )
    assert main.db.candidates.find_one({"userId": ObjectId(user["id"])})[
        "verifiedQualificationIds"
    ] == ["doctorat-pharmacie"]

    login_as(client, "candidate@example.test", "CANDIDATE")
    replacement = upload(client).json()["id"]
    updated = client.put(
        "/api/candidates/" + user["id"],
        json={**payload, "diplomaIds": [*ids, replacement]},
    )
    assert updated.status_code == 200
    assert (
        updated.json()["verifiedQualificationIds"] == []
        and not updated.json()["profileValidated"]
    )


def test_documents_reject_invalid_oversized_active_and_missing_csrf(client, register):
    register()
    assert upload(client, content=b"not a PDF").status_code == 422
    assert (
        upload(client, content=b"%PDF-" + b"x" * (2 * 1024 * 1024)).status_code == 413
    )
    assert upload(client, qualification="invalid-qualification").status_code == 422
    writer, out = PdfWriter(), BytesIO()
    writer.add_blank_page(width=200, height=200)
    from pypdf.generic import DictionaryObject, NameObject, TextStringObject

    writer._root_object[NameObject("/OpenAction")] = DictionaryObject(
        {
            NameObject("/S"): NameObject("/JavaScript"),
            NameObject("/JS"): TextStringObject("app.alert('test')"),
        }
    )
    writer.write(out)
    assert upload(client, content=out.getvalue()).status_code == 422
    writer, out = PdfWriter(), BytesIO()
    for _ in range(11):
        writer.add_blank_page(width=200, height=200)
    writer.write(out)
    assert upload(client, content=out.getvalue()).status_code == 422
    writer, out = PdfWriter(), BytesIO()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("test-only")
    writer.write(out)
    assert upload(client, content=out.getvalue()).status_code == 422
    client.headers.pop("X-CSRF-Token")
    assert upload(client).status_code == 403


def test_gender_and_private_identity_never_change_matching():
    first = compare({**PROFILE, "gender": "FEMME", "birthName": "Nom Un"}, JOB)
    second = compare({**PROFILE, "gender": "HOMME", "birthName": "Nom Deux"}, JOB)
    assert first == second


def test_scanner_failure_is_closed_and_document_quota_is_enforced(
    client, register, monkeypatch
):
    user = register()
    count = main.db.diplomas.count_documents({})
    from conftest import select_pilot

    select_pilot(monkeypatch, user)
    scanned = []

    def scanner(content):
        scanned.append(content)
        raise RuntimeError("Scanner unavailable during test")

    monkeypatch.setattr(main, "scan_pdf", scanner)
    assert upload(client).status_code == 422
    assert len(scanned) == 1 and main.db.diplomas.count_documents({}) == count
    monkeypatch.setattr(main, "ENVIRONMENT", "test")
    main.db.users.update_one(
        {"_id": ObjectId(user["id"])}, {"$set": {"diplomaCount": 19}}
    )
    assert upload(client).status_code == 201
    assert upload(client).status_code == 409
    assert main.db.users.find_one({"_id": ObjectId(user["id"])})["diplomaCount"] == 20


def test_legacy_or_incomplete_profile_can_be_hidden_without_collecting_more_data(
    client, register
):
    user = register()
    main.db.candidates.insert_one(
        {
            "userId": ObjectId(user["id"]),
            "name": "Ancien profil fictif",
            "visibility": "VERIFIED",
            "publicPreview": True,
        }
    )
    assert (
        client.put(
            "/api/my/profile/draft",
            json={"birthName": "", "gender": "", "visibility": "VERIFIED"},
        ).status_code
        == 200
    )
    assert client.post("/api/my/profile/hide").status_code == 200
    stored = main.db.candidates.find_one({"userId": ObjectId(user["id"])})
    assert stored["visibility"] == "PRIVATE" and not stored["publicPreview"]
    assert "birthName" not in stored
    assert client.get("/api/my/profile").json()["draftData"]["visibility"] == "PRIVATE"
    assert client.get("/api/candidates/preview").json()["total"] == 0


def test_staging_application_without_files(client, register, monkeypatch):
    _, job = pharmacy(client, register)
    user = register()
    # La fixture d'inscription crée normalement une pièce fictive.
    main.db.diplomas.delete_many({"userId": ObjectId(user["id"])})
    path = "/api/candidates/" + user["id"]
    payload = {**PROFILE, "diplomaIds": []}
    assert client.put(path, json=payload).status_code == 422
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    monkeypatch.setenv("STAGING_DISABLE_UPLOADS", "true")
    assert client.get("/api/my/diplomas").headers["X-Uploads-Disabled"] == "true"
    assert upload(client).status_code == 403
    assert (
        client.post(
            "/api/my/cv", files={"file": ("cv.pdf", pdf(), "application/pdf")}
        ).status_code
        == 403
    )
    assert not main.db.files.count_documents({})
    assert not main.db.diplomas.count_documents({})
    assert (
        client.put(path, json={**payload, "diplomaIds": [str(ObjectId())]}).status_code
        == 422
    )
    response = client.put(path, json=payload)
    assert response.status_code == 200, response.text
    profile = main.db.candidates.find_one({"userId": ObjectId(user["id"])})
    assert not profile["profileValidated"] and not profile["verifiedQualificationIds"]
    assert (
        client.post(
            "/api/jobs/" + job["id"] + "/apply", json={"consentToShare": True}
        ).status_code
        == 201
    )
    admin_login(client)
    assert (
        client.put(
            "/api/admin/candidates/" + user["id"] + "/qualifications",
            json={
                "qualificationIds": ["OTHER"],
                "evidence": "Contrôle fictif sans pièce",
            },
        ).status_code
        == 422
    )
