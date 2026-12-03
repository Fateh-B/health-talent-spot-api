"""Jeu fictif V3 local, ajouts seulement, aucune donnée réelle ou V2."""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if (
    os.getenv("APP_ENV") not in ("test", "development")
    or os.getenv("MONGODB_DB") not in ("medhire_v3_dev_demo", "medhire_v3_test_browser")
    or os.getenv("MONGODB_URI")
    not in ("mongodb://127.0.0.1:27019", "mongodb://mongo:27017")
):
    raise SystemExit("Uniquement bases fictives locales V3 sur 127.0.0.1:27019")
import main  # noqa: E402 — après les garde-fous de la base fictive
from v3_models import Profile, Establishment, Job  # noqa: E402

PROFILE = {
    "birthName": "Fictive",
    "givenNames": "Amel",
    "gender": "FEMME",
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

main.ensure_indexes()
for email, role, name in [
    ("candidat@example.test", "CANDIDATE", "Amel Fictive"),
    ("officine@example.test", "RECRUITER", "Pharmacie Fictive"),
    ("clinique@example.test", "RECRUITER", "Clinique Fictive"),
    ("admin@example.test", "ADMIN", "Administration Fictive"),
]:
    main.db.users.update_one(
        {"email": email},
        {
            "$setOnInsert": {
                "name": name,
                "role": role,
                "passwordHash": main.password_hash("DemoMedHire42!"),
                "emailVerified": True,
                "createdAt": main.utcnow(),
                **({"totpSecret": "JBSWY3DPEHPK3PXP"} if role == "ADMIN" else {}),
            }
        },
        upsert=True,
    )
c = main.db.users.find_one({"email": "candidat@example.test"})
if not main.db.candidates.find_one({"userId": c["_id"]}):
    from cv_pdf import generate

    document = main.db.diplomas.insert_one(
        {
            "userId": c["_id"],
            "qualificationIds": ["OTHER"],
            "content": generate({"name": "JUSTIFICATIF FICTIF — démonstration"}, {}),
        }
    ).inserted_id
    PROFILE["diplomaIds"] = [str(document)]
    main.v3_service.save_profile(
        Profile(
            **{
                **PROFILE,
                "name": c["name"],
                "visibility": "VERIFIED",
                "publicPreview": True,
                "allowContact": True,
                "emailAlerts": True,
            }
        ),
        c,
    )
for email, sector, profession, qualifications, title in [
    (
        "officine@example.test",
        "OFFICINE",
        "vendeur-pharmacie",
        [],
        "Vendeur en pharmacie — démonstration",
    ),
    (
        "clinique@example.test",
        "CLINIQUE",
        "infirmier",
        ["diplome-infirmier"],
        "Infirmier — démonstration",
    ),
]:
    u = main.db.users.find_one({"email": email})
    main.db.establishments.update_one(
        {"userId": u["_id"]},
        {
            "$setOnInsert": {
                **Establishment(
                    **{**ESTABLISHMENT, "name": u["name"], "establishmentId": sector}
                ).model_dump(),
                "approved": True,
            }
        },
        upsert=True,
    )
    # Repair only unchanged, explicitly fictitious seed offers in the guarded local
    # demo databases. Never replace a date entered by the person testing the site.
    demonstration_establishment = main.db.establishments.find_one(
        {
            "userId": u["_id"],
            "name": "Pharmacie Fictive" if sector == "OFFICINE" else "Clinique Fictive",
        }
    )
    if demonstration_establishment:
        main.db.joboffers.update_one(
            {
                "recruiterId": u["_id"],
                "title": title,
                "description": JOB["description"],
                "salary": JOB["salary"],
                "professionId": profession,
                "establishmentId": sector,
                "$or": [
                    {"startDate": {"$exists": False}},
                    {"startDate": None},
                    {"startDate": ""},
                ],
            },
            {"$set": {"startDate": JOB["startDate"]}},
        )
    if not main.db.joboffers.find_one({"recruiterId": u["_id"], "title": title}):
        main.v3_service.save_job(
            Job(
                **{
                    **JOB,
                    "title": title,
                    "establishmentId": sector,
                    "professionId": profession,
                    "qualificationIds": qualifications,
                    "urgent": sector == "OFFICINE",
                }
            ),
            u,
        )
print("Démonstration V3 fictive prête, sans suppression.")
