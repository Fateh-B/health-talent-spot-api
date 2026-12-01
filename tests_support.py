from bson import ObjectId
import main

PROFILE = {
    "name": "Candidat Fictif",
    "professionId": "vendeur-pharmacie",
    "establishmentIds": ["OFFICINE"],
    "location": "Alger",
    "commune": "Kouba",
    "skills": ["Accueil", "Conseil", "Gestion des stocks"],
    "experienceYears": 3,
    "availableFrom": "2026-01-01",
    "contracts": ["CDI"],
    "visibility": "PRIVATE",
    "qualificationIds": [],
}
JOB = {
    "title": "Vendeur en pharmacie",
    "establishmentId": "OFFICINE",
    "professionId": "vendeur-pharmacie",
    "location": "Alger",
    "commune": "Kouba",
    "contractType": "CDI",
    "salary": 50000,
    "requiredSkills": "Accueil conseil gestion des stocks",
    "description": "Accueil et conseil en officine, gestion des commandes et des stocks au sein de notre équipe.",
}
ESTABLISHMENT = {
    "name": "Pharmacie Fictive",
    "establishmentId": "OFFICINE",
    "location": "Alger",
    "commune": "Kouba",
    "address": "10 rue fictive",
    "phone": "0555000000",
    "registrationNumber": "TEST-42",
}


def login_as(client, email, role):
    r = client.post(
        "/api/auth/login",
        json={"email": email, "password": "FictifPassword42!", "role": role},
    )
    assert r.status_code == 200, r.text
    client.headers["X-CSRF-Token"] = r.json()["csrfToken"]
    return r.json()["user"]


def pharmacy(client, register, email="pharmacie@example.test"):
    user = register("RECRUITER", email)
    r = client.put("/api/my/establishment", json=ESTABLISHMENT)
    assert r.status_code == 200, r.text
    main.db.establishments.update_one(
        {"userId": ObjectId(user["id"])}, {"$set": {"approved": True}}
    )
    job = client.post("/api/joboffers", json=JOB)
    assert job.status_code == 201, job.text
    return user, job.json()


def candidate(client, register, email="candidate@example.test", **extra):
    user = register(email=email)
    result = client.put("/api/candidates/" + user["id"], json={**PROFILE, **extra})
    assert result.status_code == 200, result.text
    return user
