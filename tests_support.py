from bson import ObjectId
import main

PROFILE = {
    "birthName": "Fictif",
    "givenNames": "Candidat",
    "gender": "HOMME",
    "otherQualification": "Formation fictive",
    "diplomaIds": [],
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
    "qualificationIds": ["OTHER"],
    "phone": "0555000001",
    "about": "Profil fictif de démonstration professionnelle.",
    "education": "Formation professionnelle fictive validée.",
    "salaryExpectation": 50000,
    "availability": "Disponible",
    "experience": "Trois ans",
    "professionalExperiences": [
        {
            "position": "Vendeur",
            "company": "Établissement fictif",
            "location": "Alger",
            "commune": "Kouba",
            "address": "10 rue fictive",
            "startDate": "2020-01-01",
            "endDate": "2023-01-01",
            "current": False,
            "establishmentProfileId": "",
            "description": "Accueil et conseil, gestion des stocks.",
        }
    ],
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
    "startDate": "2027-01-15",
    "salaryPeriod": "MOIS",
    "experienceLevel": "DEBUTANT",
}
ESTABLISHMENT = {
    "name": "Pharmacie Fictive",
    "establishmentId": "OFFICINE",
    "location": "Alger",
    "commune": "Kouba",
    "address": "10 rue fictive",
    "phone": "0555000000",
    "registrationNumber": "TEST-42",
    "about": "Établissement fictif de démonstration de recrutement.",
}


def login_as(client, email, role):
    r = client.post(
        "/api/auth/login",
        json={"email": email, "password": "FictifPassword42!", "role": role},
    )
    assert r.status_code == 200, r.text
    client.headers["X-CSRF-Token"] = r.json()["csrfToken"]
    if role == "CANDIDATE":
        PROFILE["diplomaIds"] = [
            str(d["_id"])
            for d in main.db.diplomas.find({"userId": ObjectId(r.json()["user"]["id"])})
        ]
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
