import pytest
from bson import ObjectId
from io import BytesIO
from pypdf import PdfWriter
import pyotp
import main
from email_delivery import flush
from matching import compare, tfidf_similarity
from tests_support import PROFILE, JOB, ESTABLISHMENT, pharmacy, candidate, login_as


def test_catalog_sorted_dependent_and_admin_only(client, register):
    rows = client.get("/api/catalog").json()["items"]
    assert len({r["id"] for r in rows}) == len(rows)
    assert any(r["id"] == "CABINET_KINESITHERAPIE" for r in rows)
    assert next(r for r in rows if r["id"] == "cardiologie")["professionIds"] == [
        "medecin"
    ]
    register()
    assert (
        client.put(
            "/api/admin/catalog/new",
            json={"id": "new", "kind": "profession", "label": "Test métier"},
        ).status_code
        == 403
    )


def test_full_email_application_workflow_no_internal_messages(client, register):
    recruiter, job = pharmacy(client, register)
    user = candidate(client, register)
    assert (
        client.post(
            "/api/jobs/" + job["id"] + "/apply", json={"consentToShare": False}
        ).status_code
        == 422
    )
    r = client.post(
        "/api/jobs/" + job["id"] + "/apply",
        json={"consentToShare": True, "message": "Bonjour, candidature fictive"},
    )
    assert r.status_code == 201, r.text
    application = r.json()
    assert (
        client.post(
            "/api/jobs/" + job["id"] + "/apply", json={"consentToShare": True}
        ).status_code
        == 409
    )
    assert main.db.email_queue.count_documents({}) == 2
    assert flush(main.db, "test") == 2
    notifications = list(main.db.mail_outbox.find({"queueKey": {"$exists": True}}))
    assert len(notifications) == 2
    assert all("/dashboard?application=" in n["url"] for n in notifications)
    assert all("candidate@example.test" not in n["body"] for n in notifications)
    login_as(client, "pharmacie@example.test", "RECRUITER")
    detail = client.get("/api/applications/" + application["id"])
    assert detail.status_code == 200, detail.text
    assert detail.json()["contactEmail"] == "candidate@example.test"
    assert client.get("/api/candidates/" + user["id"]).status_code == 200
    assert (
        client.patch(
            "/api/applications/" + application["id"] + "/status",
            json={"status": "ENTRETIEN"},
        ).status_code
        == 200
    )
    assert (
        client.get("/api/applications/" + application["id"] + "/messages").status_code
        == 404
    )
    assert (
        client.post(
            "/api/applications/" + application["id"] + "/messages",
            json={"body": "Interdit"},
        ).status_code
        == 404
    )
    stranger = candidate(client, register, "stranger@example.test")
    assert stranger["id"] != user["id"]
    assert client.get("/api/applications/" + application["id"]).status_code == 404
    login_as(client, "candidate@example.test", "CANDIDATE")
    assert client.get("/api/my/applications").json()[0]["status"] == "ENTRETIEN"
    assert (
        client.post("/api/applications/" + application["id"] + "/withdraw").status_code
        == 200
    )
    login_as(client, "pharmacie@example.test", "RECRUITER")
    assert client.get("/api/candidates/" + user["id"]).status_code == 404
    assert (
        "contactEmail"
        not in client.get("/api/applications/" + application["id"]).json()
    )
    assert (
        client.patch(
            "/api/applications/" + application["id"] + "/status",
            json={"status": "ACCEPTEE"},
        ).status_code
        == 409
    )


def test_privacy_private_anonymous_and_identified_cv(client, register):
    recruiter, _ = pharmacy(client, register)
    user = candidate(
        client,
        register,
        name="Identité Privée",
        phone="0555999999",
        about="email-secret@example.test",
        education="École Identifiante",
    )
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    stream = BytesIO()
    writer.write(stream)
    assert (
        client.post(
            "/api/my/cv",
            files={"file": ("cv.pdf", stream.getvalue(), "application/pdf")},
        ).status_code
        == 200
    )
    login_as(client, "pharmacie@example.test", "RECRUITER")
    assert client.get("/api/candidates").json()["total"] == 0
    assert client.get("/api/candidates/" + user["id"] + "/cv").status_code == 404
    login_as(client, "candidate@example.test", "CANDIDATE")
    assert (
        client.put(
            "/api/candidates/" + user["id"],
            json={
                **PROFILE,
                "name": "Identité Privée",
                "visibility": "ANONYMOUS",
                "phone": "0555999999",
                "education": "École Identifiante",
                "about": "email-secret@example.test",
            },
        ).status_code
        == 200
    )
    login_as(client, "pharmacie@example.test", "RECRUITER")
    rows = client.get("/api/candidates").json()["items"]
    assert rows[0]["name"] == "Profil anonyme"
    text = str(rows)
    assert (
        "Identité Privée" not in text
        and "0555999999" not in text
        and "École Identifiante" not in text
        and "email-secret" not in text
    )
    assert client.get("/api/candidates/" + user["id"] + "/cv").status_code == 403
    assert (
        client.get("/api/candidates", params={"q": "Identité Privée"}).json()["total"]
        == 0
    )
    login_as(client, "candidate@example.test", "CANDIDATE")
    assert (
        client.put(
            "/api/candidates/" + user["id"],
            json={
                **PROFILE,
                "visibility": "VERIFIED",
                "allowCV": True,
                "allowContact": False,
            },
        ).status_code
        == 200
    )
    login_as(client, "pharmacie@example.test", "RECRUITER")
    profile = client.get("/api/candidates/" + user["id"]).json()
    assert profile["hasCV"] and profile["contactEmail"] is None
    assert client.get("/api/candidates/" + user["id"] + "/cv").status_code == 200
    register("RECRUITER", "unverified@example.test", verified=False)
    assert client.get("/api/candidates/" + user["id"] + "/cv").status_code == 403


def test_drafts_urgent_search_pagination_and_ownership(client, register):
    user = register("RECRUITER", "pharmacie@example.test")
    assert client.put("/api/my/establishment", json=ESTABLISHMENT).status_code == 200
    r = client.post("/api/joboffers", json={**JOB, "status": "DRAFT"})
    assert r.status_code == 201, r.text
    id = r.json()["id"]
    assert client.get("/api/joboffers").json()["total"] == 0
    assert client.get("/api/my/jobs/" + id).status_code == 200
    assert client.get("/api/joboffers/" + id).status_code == 404
    assert (
        client.patch(
            "/api/my/jobs/" + id + "/status", json={"status": "OPEN"}
        ).status_code
        == 403
    )
    main.db.establishments.update_one(
        {"userId": ObjectId(user["id"])}, {"$set": {"approved": True}}
    )
    assert (
        client.put("/api/my/jobs/" + id, json={**JOB, "urgent": True}).status_code
        == 200
    )
    from loyalty import award

    award(
        main.db,
        ObjectId(user["id"]),
        "search-fixture",
        300,
        "Crédit fictif pour tester la pagination",
    )
    for n in range(3):
        assert (
            client.post(
                "/api/joboffers",
                json={
                    **JOB,
                    "title": "Vendeur " + str(n),
                    "location": "Oran",
                    "commune": "Oran",
                },
            ).status_code
            == 201
        )
    assert client.get("/api/joboffers", params={"urgent": True}).json()["total"] == 1
    assert (
        client.get("/api/joboffers", params={"location": "Oran"}).json()["total"] == 3
    )
    assert (
        len(
            client.get("/api/joboffers", params={"pageSize": 2, "page": 2}).json()[
                "items"
            ]
        )
        == 2
    )
    assert client.get("/api/joboffers", params={"q": ".*"}).json()["total"] == 0
    register("RECRUITER", "other@example.test")
    assert (
        client.patch(
            "/api/my/jobs/" + id + "/status", json={"status": "CLOSED"}
        ).status_code
        == 404
    )
    login_as(client, "pharmacie@example.test", "RECRUITER")
    client.put("/api/my/establishment", json=ESTABLISHMENT)
    assert client.get("/api/joboffers").json()["total"] == 0
    assert (
        client.patch(
            "/api/my/jobs/" + id + "/status", json={"status": "OPEN"}
        ).status_code
        == 403
    )


def test_matching_rules_explanations_and_no_protected_fields():
    profile = {**PROFILE, "verifiedQualificationIds": [], "salaryExpectation": 45000}
    job = {
        **JOB,
        "qualificationIds": [],
        "startDate": "2027-01-01",
        "salaryPeriod": "MOIS",
    }
    first = compare(profile, job, ["Conseil vente stock", "Radiologie échographie"])
    assert first["eligible"] and 0 <= first["score"] <= 100 and first["components"]
    same = compare(
        {**profile, "genderPreference": "FEMME", "age": 30, "religion": "X"},
        job,
        ["Conseil vente stock", "Radiologie échographie"],
    )
    assert same == first
    blocked = compare(profile, {**job, "qualificationIds": ["doctorat-pharmacie"]})
    assert not blocked["eligible"] and blocked["score"] is None
    declared = compare(
        {**profile, "qualificationIds": ["doctorat-pharmacie"]},
        {**job, "qualificationIds": ["doctorat-pharmacie"]},
    )
    assert not declared["eligible"]
    assert tfidf_similarity(
        "radiologie imagerie", "radiologie imagerie", []
    ) > tfidf_similarity("vente comptoir", "radiologie imagerie", [])
    assert not compare({**profile, "establishmentIds": ["CLINIQUE"]}, job)["eligible"]


def test_bidirectional_matching_respects_privacy(client, register):
    _, job = pharmacy(client, register)
    user = candidate(client, register, visibility="ANONYMOUS")
    matches = client.get("/api/matching/jobs").json()
    assert matches["items"][0]["job"]["id"] == job["id"]
    assert "compatible" in matches["items"][0]["match"]
    login_as(client, "pharmacie@example.test", "RECRUITER")
    results = client.get("/api/matching/candidates/" + job["id"]).json()["items"]
    assert results[0]["candidate"]["anonymous"]
    assert results[0]["candidate"]["name"] == "Profil anonyme"
    login_as(client, "candidate@example.test", "CANDIDATE")
    client.put(
        "/api/candidates/" + user["id"], json={**PROFILE, "visibility": "PRIVATE"}
    )
    login_as(client, "pharmacie@example.test", "RECRUITER")
    assert not client.get("/api/matching/candidates/" + job["id"]).json()["items"]


def admin_login(client):
    secret = pyotp.random_base32()
    main.db.users.update_one(
        {"email": "admin@example.test"},
        {
            "$set": {
                "name": "Admin Fictif",
                "role": "ADMIN",
                "passwordHash": main.password_hash("FictifPassword42!"),
                "totpSecret": secret,
                "emailVerified": True,
            },
            "$unset": {"lastTotpStep": ""},
        },
        upsert=True,
    )
    payload = {
        "email": "admin@example.test",
        "password": "FictifPassword42!",
        "role": "ADMIN",
    }
    assert client.post("/api/auth/login", json=payload).status_code == 401
    r = client.post(
        "/api/auth/login", json={**payload, "otp": pyotp.TOTP(secret).now()}
    )
    assert r.status_code == 200, r.text
    client.headers["X-CSRF-Token"] = r.json()["csrfToken"]


def test_reviews_relation_duplicate_moderation_report_and_dispute(client, register):
    _, job = pharmacy(client, register)
    user = candidate(client, register, visibility="VERIFIED")
    a = client.post(
        "/api/jobs/" + job["id"] + "/apply", json={"consentToShare": True}
    ).json()["id"]
    review = {
        "rating": 5,
        "body": "Collaboration fictive professionnelle et ponctuelle.",
    }
    assert (
        client.post("/api/applications/" + a + "/reviews", json=review).status_code
        == 403
    )
    login_as(client, "pharmacie@example.test", "RECRUITER")
    client.patch("/api/applications/" + a + "/status", json={"status": "ACCEPTEE"})
    client.post("/api/applications/" + a + "/collaboration-confirmation")
    assert (
        client.post("/api/applications/" + a + "/reviews", json=review).status_code
        == 403
    )
    login_as(client, "candidate@example.test", "CANDIDATE")
    client.post("/api/applications/" + a + "/collaboration-confirmation")
    login_as(client, "pharmacie@example.test", "RECRUITER")
    r = client.post("/api/applications/" + a + "/reviews", json=review)
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert (
        client.post("/api/applications/" + a + "/reviews", json=review).status_code
        == 409
    )
    assert client.get("/api/reviews/" + user["id"]).json()["summary"]["count"] == 0
    assert (
        client.patch(
            "/api/admin/reviews/" + rid,
            json={"status": "APPROVED", "reason": "Contrôle effectué"},
        ).status_code
        == 403
    )
    admin_login(client)
    assert (
        client.patch(
            "/api/admin/reviews/" + rid,
            json={
                "status": "APPROVED",
                "reason": "Relation fictive vérifiée, contenu conforme",
            },
        ).status_code
        == 200
    )
    login_as(client, "candidate@example.test", "CANDIDATE")
    assert client.get("/api/reviews/" + user["id"]).json()["summary"]["average"] == 5
    assert (
        client.post(
            "/api/reviews/" + rid + "/report",
            json={"reason": "Signalement fictif à vérifier par la modération"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/reviews/" + rid + "/dispute",
            json={"reason": "Je conteste cet avis fictif pour vérification"},
        ).status_code
        == 200
    )
    assert client.get("/api/reviews/" + user["id"]).json()["summary"]["count"] == 0
    assert main.db.reviews.count_documents({}) == 1
    assert main.db.reports.count_documents({"state": "OPEN"}) == 1


def test_admin_catalog_verification_and_moderation_lock(client, register):
    recruiter, job = pharmacy(client, register)
    user = candidate(client, register, qualificationIds=["doctorat-pharmacie"])
    admin_login(client)
    assert client.get("/api/admin/overview").status_code == 200
    row = {
        "id": "new-profession",
        "kind": "profession",
        "label": "Assistant de santé fictif",
        "establishmentIds": ["CLINIQUE"],
    }
    assert client.put("/api/admin/catalog/new-profession", json=row).status_code == 200
    assert (
        client.put(
            "/api/admin/catalog/duplicate", json={**row, "id": "duplicate"}
        ).status_code
        == 409
    )
    assert (
        client.put(
            "/api/admin/catalog/new-profession", json={**row, "active": False}
        ).status_code
        == 200
    )
    assert not any(
        r["id"] == "new-profession" for r in client.get("/api/catalog").json()["items"]
    )
    assert (
        client.put(
            "/api/admin/candidates/" + user["id"] + "/qualifications",
            json={
                "qualificationIds": ["autorisation-exercice"],
                "evidence": "Contrôle fictif des diplômes",
            },
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/admin/candidates/" + user["id"] + "/qualifications",
            json={
                "qualificationIds": ["doctorat-pharmacie"],
                "evidence": "Contrôle fictif des diplômes",
            },
        ).status_code
        == 200
    )
    assert (
        client.patch("/api/admin/jobs/" + job["id"] + "/close", json={}).status_code
        == 200
    )
    login_as(client, "pharmacie@example.test", "RECRUITER")
    assert (
        client.patch(
            "/api/my/jobs/" + job["id"] + "/status", json={"status": "OPEN"}
        ).status_code
        == 403
    )
    assert main.db.audit.count_documents({}) >= 4


def test_multi_sector_validation_and_urgent_optin_email(client, register):
    recruiter = register("RECRUITER", "clinique@example.test")
    est = {
        **ESTABLISHMENT,
        "name": "Cabinet Fictif",
        "establishmentId": "CABINET_MEDICAL",
    }
    assert client.put("/api/my/establishment", json=est).status_code == 200
    main.db.establishments.update_one(
        {"userId": ObjectId(recruiter["id"])}, {"$set": {"approved": True}}
    )
    assert client.post("/api/joboffers", json=JOB).status_code == 422
    medical = {
        **JOB,
        "title": "Médecin cardiologue",
        "professionId": "medecin",
        "specialtyId": "cardiologie",
        "establishmentId": "CABINET_MEDICAL",
        "urgent": True,
    }
    r = client.post("/api/joboffers", json=medical)
    assert r.status_code == 201, r.text
    assert set(r.json()["qualificationIds"]) == {
        "doctorat-medecine",
        "autorisation-exercice",
    }
    user = candidate(
        client,
        register,
        "medecin@example.test",
        professionId="medecin",
        specialtyId="cardiologie",
        establishmentIds=["CABINET_MEDICAL"],
        qualificationIds=["doctorat-medecine", "autorisation-exercice"],
        emailAlerts=True,
    )
    main.db.candidates.update_one(
        {"userId": ObjectId(user["id"])},
        {
            "$set": {
                "verifiedQualificationIds": [
                    "doctorat-medecine",
                    "autorisation-exercice",
                ]
            }
        },
    )
    login_as(client, "clinique@example.test", "RECRUITER")
    r = client.post("/api/joboffers", json=medical)
    assert r.status_code == 201, r.text
    assert main.db.email_queue.count_documents({"userId": ObjectId(user["id"])}) == 1
    assert flush(main.db, "test") == 1
    assert (
        main.db.mail_outbox.find_one({"queueKey": {"$exists": True}})["to"]
        == "medecin@example.test"
    )


def test_queued_alert_revoked_consent_and_retry(client, register, monkeypatch):
    from email_delivery import enqueue, now

    user, job = pharmacy(client, register)
    candidate_user = candidate(client, register, emailAlerts=True)
    account = main.db.users.find_one({"_id": ObjectId(candidate_user["id"])})
    enqueue(
        main.db,
        account,
        "Test",
        "Alerte fictive",
        "/jobs/" + job["id"],
        "alert:" + candidate_user["id"] + ":" + job["id"],
    )
    main.db.candidates.update_one(
        {"userId": account["_id"]}, {"$set": {"emailAlerts": False}}
    )
    assert flush(main.db, "test") == 0
    assert main.db.email_queue.find_one({})["state"] == "CANCELLED"
    enqueue(
        main.db, account, "Test", "Notification fictive", "/dashboard", "retry:test"
    )
    monkeypatch.setenv("MAIL_MODE", "smtp")
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert flush(main.db, "test") == 0
    queued = main.db.email_queue.find_one({"state": "PENDING"})
    assert queued["attempts"] == 1 and "SMTP" in queued["lastError"]
    main.db.email_queue.update_one(
        {"_id": queued["_id"]}, {"$set": {"availableAt": now(), "attempts": 4}}
    )
    assert flush(main.db, "test") == 0
    assert main.db.email_queue.find_one({"_id": queued["_id"]})["state"] == "FAILED"


def test_account_erasure_requires_request_and_admin(client, register):
    u = candidate(client, register)
    main.db.files.insert_one({"userId": ObjectId(u["id"]), "content": b"fake-cv-test"})
    assert (
        client.post(
            "/api/admin/users/" + u["id"] + "/erase",
            json={"reason": "Examen fictif des obligations", "confirm": True},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/account/deletion-request", json={"password": "FictifPassword42!"}
        ).status_code
        == 200
    )
    admin_login(client)
    result = client.post(
        "/api/admin/users/" + u["id"] + "/erase",
        json={
            "reason": "Examen fictif des obligations de conservation",
            "confirm": True,
        },
    )
    assert result.status_code == 200, result.text
    user = main.db.users.find_one({"_id": ObjectId(u["id"])})
    assert (
        user["disabled"]
        and user["erasedAt"]
        and user["email"].endswith("@invalid.local")
    )
    assert "passwordHash" not in user
    assert main.db.files.find_one({"userId": ObjectId(u["id"])})["content"] == b""
    assert main.db.diplomas.find_one({"userId": ObjectId(u["id"])})["content"] == b""
    erased_profile = main.db.candidates.find_one({"userId": ObjectId(u["id"])})
    assert not any(
        key in erased_profile
        for key in ("birthName", "givenNames", "gender", "diplomaIds")
    )
    assert (
        main.db.candidates.find_one({"userId": ObjectId(u["id"])})["visibility"]
        == "PRIVATE"
    )


def test_runtime_configuration_fails_closed(monkeypatch):
    monkeypatch.setattr(main, "ENVIRONMENT", "staging")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    with pytest.raises(RuntimeError):
        main.validate_runtime()
    monkeypatch.setenv("COOKIE_SECURE", "true")
    monkeypatch.setenv("MAIL_MODE", "smtp")
    monkeypatch.setattr(main, "ALLOWED_ORIGINS", ["https://validation.example.test"])
    monkeypatch.setenv("PUBLIC_FRONTEND_URL", "https://validation.example.test")
    for key in ("SMTP_HOST", "SMTP_FROM", "CLAMAV_HOST"):
        monkeypatch.setenv(key, "test-only")
    main.validate_runtime()


def test_password_v3_and_v2_backwards_compatibility():
    import hashlib

    salt = b"0123456789abcdef"
    old = (
        "v2$"
        + salt.hex()
        + "$"
        + hashlib.pbkdf2_hmac("sha256", b"OldPassword42!", salt, 310000).hex()
    )
    assert main.verify_password("OldPassword42!", old)
    fresh = main.password_hash("NewPassword42!")
    assert fresh.startswith("v3$") and main.verify_password("NewPassword42!", fresh)
    assert not main.verify_password("IncorrectPassword42!", fresh)


def test_old_database_is_rejected_before_connection():
    import os
    import subprocess
    import sys
    from pathlib import Path

    result = subprocess.run(
        [sys.executable, "-c", "import main"],
        cwd=Path(main.__file__).parent,
        env={
            **os.environ,
            "APP_ENV": "development",
            "MONGODB_DB": "officine_production",
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "V3 exige une base dédiée" in result.stderr
