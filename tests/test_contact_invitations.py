from bson import ObjectId
import main
from tests_support import JOB, candidate, pharmacy, login_as


def test_invitation_preserves_anonymity_until_explicit_application(client, register):
    employer, job = pharmacy(client, register)
    person = candidate(client, register, visibility="ANONYMOUS", publicPreview=True)
    login_as(client, "pharmacie@example.test", "RECRUITER")
    url = "/api/candidates/" + person["id"] + "/invitations"
    sent = client.post(url, json={"jobId": job["id"]})
    assert sent.status_code == 201, sent.text
    invitation = sent.json()["id"]
    assert client.post(url, json={"jobId": job["id"]}).status_code == 409
    assert client.get("/api/candidates/" + person["id"]).json()["anonymous"]
    assert client.get("/api/candidates/" + person["id"] + "/cv").status_code == 403
    text = str(client.get("/api/my/contact-invitations").json())
    assert (
        "candidate@example.test" not in text
        and "Candidat Fictif" not in text
        and "0555000001" not in text
    )
    queued = main.db.email_queue.find_one(
        {"userId": ObjectId(person["id"]), "context": ["invitation", invitation]}
    )
    assert queued and queued["url"].endswith("/dashboard#invitations")
    assert main.db.notifications.find_one(
        {"recipientId": ObjectId(person["id"]), "title": "Invitation d’un recruteur"}
    )
    register(email="stranger@example.test")
    assert (
        client.post(
            "/api/my/contact-invitations/" + invitation + "/decline"
        ).status_code
        == 404
    )
    login_as(client, "candidate@example.test", "CANDIDATE")
    assert (
        client.get("/api/my/contact-invitations").json()[0]["establishmentName"]
        == "Pharmacie Fictive"
    )
    assert (
        client.post(
            "/api/jobs/" + job["id"] + "/apply", json={"consentToShare": False}
        ).status_code
        == 422
    )
    assert (
        main.db.contact_invitations.find_one({"_id": ObjectId(invitation)})["status"]
        == "PENDING"
    )
    applied = client.post(
        "/api/jobs/" + job["id"] + "/apply", json={"consentToShare": True}
    )
    assert applied.status_code == 201
    assert client.get("/api/my/contact-invitations").json()[0]["status"] == "APPLIED"
    login_as(client, "pharmacie@example.test", "RECRUITER")
    profile = client.get("/api/candidates/" + person["id"]).json()
    assert (
        profile["name"] == "Candidat Fictif"
        and profile["contactEmail"] == "candidate@example.test"
    )
    assert (
        "gender" not in profile and "diplomaIds" not in profile and not profile["hasCV"]
    )
    login_as(client, "candidate@example.test", "CANDIDATE")
    assert (
        client.post(
            "/api/applications/" + applied.json()["id"] + "/withdraw"
        ).status_code
        == 200
    )
    assert client.get("/api/my/contact-invitations").json()[0]["status"] == "WITHDRAWN"
    login_as(client, "pharmacie@example.test", "RECRUITER")
    assert client.get("/api/candidates/" + person["id"]).json()["anonymous"]


def test_decline_permissions_closed_jobs_private_profiles_and_rate_limits(
    client, register
):
    employer, job = pharmacy(client, register)
    person = candidate(client, register, visibility="ANONYMOUS")
    login_as(client, "pharmacie@example.test", "RECRUITER")
    url = "/api/candidates/" + person["id"] + "/invitations"
    main.db.establishments.update_one(
        {"userId": ObjectId(employer["id"])}, {"$set": {"approved": False}}
    )
    assert client.post(url, json={"jobId": job["id"]}).status_code == 403
    main.db.establishments.update_one(
        {"userId": ObjectId(employer["id"])}, {"$set": {"approved": True}}
    )
    main.db.joboffers.update_one(
        {"_id": ObjectId(job["id"])}, {"$set": {"status": "DRAFT"}}
    )
    assert client.post(url, json={"jobId": job["id"]}).status_code == 422
    main.db.joboffers.update_one(
        {"_id": ObjectId(job["id"])}, {"$set": {"status": "OPEN"}}
    )
    main.db.candidates.update_one(
        {"userId": ObjectId(person["id"])}, {"$set": {"visibility": "PRIVATE"}}
    )
    assert client.post(url, json={"jobId": job["id"]}).status_code == 404
    main.db.candidates.update_one(
        {"userId": ObjectId(person["id"])}, {"$set": {"visibility": "ANONYMOUS"}}
    )
    invitation = client.post(url, json={"jobId": job["id"]}).json()["id"]
    assert (
        client.post(
            "/api/my/contact-invitations/" + invitation + "/decline"
        ).status_code
        == 403
    )
    login_as(client, "candidate@example.test", "CANDIDATE")
    assert client.post(url, json={"jobId": job["id"]}).status_code == 403
    assert (
        client.post(
            "/api/my/contact-invitations/" + invitation + "/decline"
        ).status_code
        == 200
    )
    login_as(client, "pharmacie@example.test", "RECRUITER")
    assert client.get("/api/my/contact-invitations").json()[0]["status"] == "DECLINED"
    assert client.get("/api/candidates/" + person["id"]).json()["anonymous"]
    second = client.post("/api/joboffers", json=JOB).json()
    key = f"recipient:{person['id']}:{main.utcnow().date().isoformat()}"
    main.db.invitation_limits.update_one(
        {"_id": key}, {"$set": {"count": 5}}, upsert=True
    )
    assert client.post(url, json={"jobId": second["id"]}).status_code == 429
    client.headers.pop("X-CSRF-Token")
    assert client.post(url, json={"jobId": second["id"]}).status_code == 403


def test_incomplete_offer_cannot_be_published_or_reopened(client, register):
    employer, job = pharmacy(client, register)
    required = (
        "title",
        "professionId",
        "establishmentId",
        "location",
        "commune",
        "salary",
        "salaryPeriod",
        "experienceLevel",
        "startDate",
        "description",
        "requiredSkills",
        "contractType",
    )
    for key in required:
        incomplete = dict(JOB)
        incomplete.pop(key)
        assert client.post("/api/joboffers", json=incomplete).status_code == 422, key
    main.db.joboffers.update_one(
        {"_id": ObjectId(job["id"])},
        {"$set": {"status": "DRAFT"}, "$unset": {"startDate": ""}},
    )
    assert (
        client.patch(
            "/api/my/jobs/" + job["id"] + "/status", json={"status": "OPEN"}
        ).status_code
        == 422
    )
    assert main.db.joboffers.find_one({"_id": ObjectId(job["id"])})["status"] == "DRAFT"
