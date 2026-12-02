from io import BytesIO
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from bson import ObjectId
from pypdf import PdfReader
import main
from loyalty import award, account, reserve_publication, sync
from tests_support import JOB, PROFILE, ESTABLISHMENT, pharmacy, candidate, login_as


def test_geography_and_dependent_commune_validation(client, register):
    rows = client.get("/api/geography").json()["wilayas"]
    assert len(rows) == 69 and sum(len(w["communes"]) for w in rows) == 1541
    assert [w["code"] for w in rows] == [str(n).zfill(2) for n in range(1, 70)]
    register("RECRUITER")
    assert (
        client.put(
            "/api/my/establishment",
            json={**ESTABLISHMENT, "location": "Oran", "commune": "Kouba"},
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/my/establishment",
            json={**ESTABLISHMENT, "location": "Oran", "commune": "Oran"},
        ).status_code
        == 200
    )


def test_required_fields_latin_and_experience_dates(client, register):
    u = register()
    endpoint = "/api/candidates/" + u["id"]
    assert client.put(endpoint, json={**PROFILE, "name": "اسم عربي"}).status_code == 422
    assert (
        client.put(
            endpoint, json={**PROFILE, "skills": ["Conseil", "إدارة"]}
        ).status_code
        == 422
    )
    for field in ("phone", "availableFrom", "salaryExpectation"):
        data = dict(PROFILE)
        data.pop(field)
        assert client.put(endpoint, json=data).status_code == 422, field
    bad = {
        **PROFILE,
        "professionalExperiences": [
            {**PROFILE["professionalExperiences"][0], "endDate": "2019-01-01"}
        ],
    }
    assert client.put(endpoint, json=bad).status_code == 422
    assert client.put(endpoint, json={**PROFILE, "commune": ""}).status_code == 200
    assert (
        client.put(
            endpoint,
            json={**PROFILE, "experienceYears": 0, "professionalExperiences": []},
        ).status_code
        == 200
    )


def test_extended_specialties_and_no_arbitrary_job_defaults(client, register):
    catalogue = client.get("/api/catalog").json()["items"]
    for id in (
        "medecin",
        "pharmacien",
        "pneumo-phtisiologie",
        "endocrinologie",
        "gastro-enterologie",
        "diabetologie",
        "traumatologie",
    ):
        assert any(r["id"] == id for r in catalogue)
    u = register("RECRUITER")
    client.put("/api/my/establishment", json=ESTABLISHMENT)
    main.db.establishments.update_one(
        {"userId": ObjectId(u["id"])}, {"$set": {"approved": True}}
    )
    for field in ("experienceLevel", "salaryPeriod", "startDate", "contractType"):
        values = {**JOB}
        values.pop(field)
        assert client.post("/api/joboffers", json=values).status_code == 422
    assert (
        client.post(
            "/api/joboffers",
            json={
                **JOB,
                "professionId": "medecin",
                "establishmentId": "CABINET_MEDICAL",
                "specialtyId": "",
            },
        ).status_code
        == 422
    )
    for contract in ("TEMPS_PARTIEL", "VACATION"):
        assert (
            client.post(
                "/api/joboffers", json={**JOB, "contractType": contract}
            ).status_code
            == 422
        )
    r = client.post(
        "/api/joboffers",
        json={
            **JOB,
            "salaryPeriod": "NUIT",
            "experienceLevel": "EXPERIMENTE",
            "minimumExperience": 0,
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["minimumExperience"] > 5
    assert (
        client.put(
            "/api/my/establishment",
            json={**ESTABLISHMENT, "establishmentId": "CABINET_MEDICAL"},
        ).status_code
        == 200
    )
    main.db.establishments.update_one(
        {"userId": ObjectId(u["id"])}, {"$set": {"approved": True}}
    )
    medical = {
        **JOB,
        "title": "Médecin généraliste",
        "professionId": "medecin",
        "establishmentId": "CABINET_MEDICAL",
        "specialtyId": "",
    }
    assert client.post("/api/joboffers", json=medical).status_code == 422
    assert (
        client.post(
            "/api/joboffers", json={**medical, "specialtyId": "medecine-generale"}
        ).status_code
        == 201
    )


def test_latest_publication_before_older_urgent_and_draft(client, register):
    _, old = pharmacy(client, register)
    client.put("/api/my/jobs/" + old["id"], json={**JOB, "urgent": True})
    draft = client.post(
        "/api/joboffers", json={**JOB, "title": "Nouveau brouillon", "status": "DRAFT"}
    ).json()
    main.db.joboffers.update_one(
        {"_id": ObjectId(draft["id"])},
        {"$set": {"createdAt": datetime(2020, 1, 1, tzinfo=timezone.utc)}},
    )
    assert (
        client.patch(
            "/api/my/jobs/" + draft["id"] + "/status", json={"status": "OPEN"}
        ).status_code
        == 200
    )
    rows = client.get("/api/joboffers").json()["items"]
    assert rows[0]["id"] == draft["id"] and rows[1]["urgent"]
    assert rows[0]["commune"] == "Kouba" and rows[0]["startDate"]


def test_two_free_jobs_points_debit_and_idempotent_reopen(client, register):
    u, first = pharmacy(client, register)
    second = client.post("/api/joboffers", json=JOB)
    assert second.status_code == 201
    assert client.post("/api/joboffers", json=JOB).status_code == 409
    draft = main.db.joboffers.find_one(
        {"recruiterId": ObjectId(u["id"]), "status": "DRAFT"}
    )
    assert draft
    award(
        main.db,
        ObjectId(u["id"]),
        "test-validated-event",
        100,
        "Événement fictif validé",
    )
    url = "/api/my/jobs/" + str(draft["_id"]) + "/status"
    assert client.patch(url, json={"status": "OPEN"}).status_code == 200
    assert account(main.db, ObjectId(u["id"]))["balance"] == 25
    assert client.patch(url, json={"status": "SUSPENDED"}).status_code == 200
    assert client.patch(url, json={"status": "OPEN"}).status_code == 200
    assert account(main.db, ObjectId(u["id"]))["balance"] == 25


def test_atomic_publication_prevents_concurrent_overspend(client, register):
    u = register("RECRUITER")
    uid = ObjectId(u["id"])
    user = main.db.users.find_one({"_id": uid})
    award(main.db, uid, "test", 100, "Crédit fictif")

    def run(_):
        try:
            reserve_publication(main.db, user, ObjectId())
            return True
        except Exception as e:
            assert getattr(e, "status_code", None) == 409
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(run, range(12)))
    assert sum(results) == 3
    assert account(main.db, uid)["balance"] == 0


def test_referral_validated_conversion_only_once_and_profile_points(client, register):
    sponsor = candidate(client, register, "sponsor@example.test")
    code = client.get("/api/my/loyalty").json()["referralCode"]
    start = account(main.db, ObjectId(sponsor["id"]))["balance"]
    assert start == 25
    response = client.post(
        "/api/auth/signup",
        json={
            "name": "Filleul Fictif",
            "email": "filleul@example.test",
            "password": "FictifPassword42!",
            "phone": "0555000000",
            "role": "CANDIDATE",
            "referralCode": code,
        },
    )
    assert response.status_code == 201, response.text
    uid = ObjectId(response.json()["user"]["id"])
    main.db.users.update_one({"_id": uid}, {"$set": {"emailVerified": True}})
    main.db.candidates.insert_one({**PROFILE, "userId": uid})
    user = main.db.users.find_one({"_id": uid})
    sync(main.db, user)
    assert account(main.db, ObjectId(sponsor["id"]))["balance"] == start
    main.db.candidates.update_one({"userId": uid}, {"$set": {"profileValidated": True}})
    for _ in range(3):
        sync(main.db, user)
    assert account(main.db, ObjectId(sponsor["id"]))["balance"] == start + 50
    assert account(main.db, uid)["balance"] == 25


def test_legacy_cv_privacy_and_retired_premium(client, register):
    _, job = pharmacy(client, register)
    u = candidate(
        client, register, visibility="VERIFIED", allowCV=True, allowContact=False
    )
    own = client.get("/api/candidates/" + u["id"] + "/cv")
    assert own.status_code == 200
    text = "".join(p.extract_text() for p in PdfReader(BytesIO(own.content)).pages)
    assert (
        "Candidat Fictif" in text
        and "Accueil et conseil" in text
        and "candidate@example.test" in text
    )
    before = account(main.db, ObjectId(u["id"]))["balance"]
    assert client.post("/api/my/premium").status_code == 410
    award(main.db, ObjectId(u["id"]), "test", 100, "Crédit de test")
    assert client.post("/api/my/premium").status_code == 410
    assert account(main.db, ObjectId(u["id"]))["balance"] == before + 100
    login_as(client, "pharmacie@example.test", "RECRUITER")
    allowed = client.get("/api/candidates/" + u["id"] + "/cv")
    assert allowed.status_code == 200
    restricted = "".join(
        p.extract_text() for p in PdfReader(BytesIO(allowed.content)).pages
    )
    assert (
        "candidate@example.test" not in restricted
        and PROFILE["phone"] not in restricted
    )


def test_public_anonymous_preview_requires_separate_consent(client, register):
    u = candidate(client, register, visibility="VERIFIED")
    assert client.get("/api/candidates/preview").json()["total"] == 0
    assert (
        client.put(
            "/api/candidates/" + u["id"],
            json={**PROFILE, "visibility": "VERIFIED", "publicPreview": True},
        ).status_code
        == 200
    )
    result = client.get("/api/candidates/preview").json()
    assert result["total"] == 1
    text = str(result)
    for private in (
        u["id"],
        "candidate@example.test",
        PROFILE["name"],
        PROFILE["phone"],
        "Kouba",
        "Alger",
        "Établissement fictif",
    ):
        assert private not in text
    assert result["items"][0]["title"] == "Vendeur en pharmacie"
    assert (
        client.put(
            "/api/candidates/" + u["id"],
            json={**PROFILE, "visibility": "PRIVATE", "publicPreview": True},
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/candidates/" + u["id"],
            json={**PROFILE, "visibility": "PRIVATE", "publicPreview": False},
        ).status_code
        == 200
    )
    assert client.get("/api/candidates/preview").json()["total"] == 0


def test_annual_quota_resets_and_review_points_are_reversible(
    client, register, monkeypatch
):
    import loyalty

    u = register("RECRUITER")
    uid = ObjectId(u["id"])
    user = main.db.users.find_one({"_id": uid})
    for _ in range(2):
        reserve_publication(main.db, user, ObjectId())
    from fastapi import HTTPException

    with __import__("pytest").raises(HTTPException):
        reserve_publication(main.db, user, ObjectId())

    class NextYear(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2027, 1, 1, tzinfo=timezone.utc)

    monkeypatch.setattr(loyalty, "datetime", NextYear)
    for _ in range(2):
        reserve_publication(main.db, user, ObjectId())
    with __import__("pytest").raises(HTTPException):
        reserve_publication(main.db, user, ObjectId())
    for _ in range(2):
        loyalty.award(main.db, uid, "review:fictif", 10, "Avis approuvé")
    assert account(main.db, uid)["balance"] == 10
    for _ in range(2):
        loyalty.revoke(main.db, uid, "review:fictif", 10)
    assert account(main.db, uid)["balance"] == 0


def test_new_application_shares_profile_without_cv(client, register):
    _, job = pharmacy(client, register)
    user = candidate(client, register, visibility="PRIVATE", allowCV=False)
    result = client.post(
        "/api/jobs/" + job["id"] + "/apply",
        json={"consentToShare": True, "message": "Candidature de test isolée"},
    )
    assert result.status_code == 201, result.text
    application = main.db.applications.find_one({"candidateId": ObjectId(user["id"])})
    assert application["consentScope"] == "PROFILE_ONLY"
    consent = main.db.consents.find_one({"applicationId": application["_id"]})
    assert consent["scope"] == "PROFILE_ONLY"
    login_as(client, "pharmacie@example.test", "RECRUITER")
    profile = client.get("/api/candidates/" + user["id"])
    assert profile.status_code == 200 and profile.json()["name"] == PROFILE["name"]
    assert not profile.json()["hasCV"]
    assert client.get("/api/candidates/" + user["id"] + "/cv").status_code == 403


def test_private_draft_preserves_canonical_profile_and_cannot_change_permissions(
    client, register
):
    user = candidate(client, register, visibility="PRIVATE")
    target = ObjectId(user["id"])
    before = main.db.candidates.find_one({"userId": target})
    assert (
        client.put(
            "/api/my/profile/draft",
            json={"name": "Profil En Cours", "location": "", "visibility": "VERIFIED"},
        ).status_code
        == 200
    )
    assert main.db.candidates.find_one({"userId": target}) == before
    own = client.get("/api/my/profile").json()
    assert (
        own["name"] == PROFILE["name"] and own["draftData"]["name"] == "Profil En Cours"
    )
    assert client.get("/api/candidates/preview").json()["total"] == 0
    for payload in (
        {"approved": True},
        {"name": {"$ne": ""}},
        {"skills": [{"evil": 1}]},
    ):
        assert client.put("/api/my/profile/draft", json=payload).status_code == 422
    register(email="second@example.test")
    assert "draftData" not in client.get("/api/my/profile").json()
    login_as(client, "candidate@example.test", "CANDIDATE")
    assert client.put("/api/candidates/" + user["id"], json=PROFILE).status_code == 200
    assert main.db.profile_drafts.find_one({"_id": target}) is None


def test_recruiter_can_save_incomplete_private_draft(client, register):
    register("RECRUITER", "draft@example.test")
    assert (
        client.put(
            "/api/my/profile/draft",
            json={"name": "Pharmacie En Cours", "registrationNumber": ""},
        ).status_code
        == 200
    )
    own = client.get("/api/my/profile").json()
    assert own["draftData"]["registrationNumber"] == ""
    assert main.db.establishments.count_documents({}) == 0


def test_removed_candidate_free_text_is_not_required(client, register):
    user = register()
    payload = {
        k: v
        for k, v in PROFILE.items()
        if k not in ("about", "education", "availability")
    }
    assert client.put("/api/candidates/" + user["id"], json=payload).status_code == 200
