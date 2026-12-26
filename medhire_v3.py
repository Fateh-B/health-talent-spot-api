"""Services V3 : catalogue, CVthèque privée, offres, emails, matching et avis autorisés."""

import os
import json
import loyalty
import document_store as store
from locations import GEOGRAPHY
import re
from datetime import datetime, timezone
from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query
from pymongo.errors import DuplicateKeyError
from catalog import defaults, normalized
from matching import compare
from email_delivery import enqueue
from v3_models import (
    Erasure,
    ContactInvitation,
    professional_text,
    Profile,
    Establishment,
    Job,
    Application,
    ApplicationStatus,
    JobStatus,
    Review,
    Moderation,
    Report,
    Approval,
    QualificationVerification,
    CatalogRow,
)


def now():
    return datetime.now(timezone.utc)


def encode(value):
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, list):
        return [encode(x) for x in value]
    if isinstance(value, dict):
        return {("id" if k == "_id" else k): encode(v) for k, v in value.items()}
    return value


class MedHireService:
    def __init__(self, db, security):
        self.db = db
        self.s = security

    def setup(self):
        self.db.contact_invitations.create_index(
            [("candidateId", 1), ("jobId", 1)], unique=True
        )
        self.db.users.create_index("referralCode", unique=True, sparse=True)
        self.db.catalog.create_index("id", unique=True)
        self.db.catalog.create_index([("kind", 1), ("normalizedLabel", 1)], unique=True)
        for row in defaults():
            self.db.catalog.update_one(
                {"id": row["id"]},
                {"$setOnInsert": {**row, "normalizedLabel": normalized(row["label"])}},
                upsert=True,
            )
        self.db.establishments.create_index("userId", unique=True)
        self.db.email_queue.create_index("key", unique=True)
        self.db.email_queue.create_index([("state", 1), ("availableAt", 1)])
        self.db.reviews.create_index(
            [("applicationId", 1), ("authorId", 1)], unique=True
        )
        self.db.reports.create_index([("reviewId", 1), ("reporterId", 1)], unique=True)
        self.db.joboffers.create_index(
            [("status", 1), ("professionId", 1), ("location", 1)]
        )
        self.db.candidates.create_index(
            [("visibility", 1), ("professionId", 1), ("location", 1)]
        )

    def catalog(self, all_rows=False):
        rows = list(
            self.db.catalog.find(
                {} if all_rows else {"active": True}, {"_id": 0, "normalizedLabel": 0}
            )
        )
        return sorted(rows, key=lambda x: normalized(x["label"]))

    def row(self, id, kind):
        row = self.db.catalog.find_one({"id": id, "kind": kind, "active": True})
        if not row:
            raise HTTPException(422, "Choix du catalogue invalide : " + kind)
        return row

    def validate(self, values):
        profession = self.row(values["professionId"], "profession")
        if values.get("specialtyId"):
            specialty = self.row(values["specialtyId"], "specialty")
            if values["professionId"] not in specialty.get("professionIds", []):
                raise HTTPException(422, "Spécialité incompatible avec la profession")
        establishments = values.get("establishmentIds", []) or (
            [values["establishmentId"]] if values.get("establishmentId") else []
        )
        for id in establishments:
            self.row(id, "establishment")
            if (
                profession.get("establishmentIds")
                and id not in profession["establishmentIds"]
            ):
                raise HTTPException(
                    422, "Profession incompatible avec cet établissement"
                )
        for id in values.get("qualificationIds", []):
            if id != "OTHER":
                self.row(id, "qualification")
        return profession

    def establishment(self, user, approved=True):
        self.s.require_verified(user)
        result = self.db.establishments.find_one(
            {"userId": user["_id"], **({"approved": True} if approved else {})}
        )
        if not result:
            raise HTTPException(
                403,
                "Votre établissement doit être renseigné et validé par l’administration",
            )
        return result

    def audit(self, user, action, target, **extra):
        self.db.audit.insert_one(
            {
                "actor": str(user["_id"]),
                "action": action,
                "target": str(target),
                "createdAt": now(),
                **extra,
            }
        )

    def send(self, user_id, subject, body, route, key):
        user = self.db.users.find_one({"_id": user_id})
        base = os.getenv("PUBLIC_FRONTEND_URL", "http://localhost:3000").rstrip("/")
        enqueue(self.db, user, "MedHire — " + subject, body, base + route, key)

    def job_document(self, job):
        result = encode(job)
        establishment = self.db.establishments.find_one({"userId": job["recruiterId"]})
        result["establishmentName"] = (
            establishment.get("name", "Établissement")
            if establishment
            else "Établissement"
        )
        result["aboutCompany"] = establishment.get("about", "") if establishment else ""
        result["reviews"] = self.review_summary(job["recruiterId"])
        result.pop("genderPreference", None)
        return result

    def jobs(
        self,
        page=1,
        page_size=12,
        q="",
        profession="",
        specialty="",
        sector="",
        location="",
        commune="",
        contract="",
        urgent=None,
        experience="",
    ):
        query = {"status": "OPEN", "moderated": {"$ne": True}}
        for key, value in [
            ("professionId", profession),
            ("specialtyId", specialty),
            ("establishmentId", sector),
            ("location", location),
            ("contractType", contract),
            ("experienceLevel", experience),
        ]:
            if value:
                query[key] = value
        if commune:
            query["commune"] = {"$regex": re.escape(commune), "$options": "i"}
        if urgent is not None:
            query["urgent"] = urgent
        if q:
            query["$or"] = [
                {field: {"$regex": re.escape(q), "$options": "i"}}
                for field in ("title", "description", "requiredSkills", "commune")
            ]
        total = self.db.joboffers.count_documents(query)
        rows = self.db.joboffers.aggregate(
            [
                {"$match": query},
                {
                    "$addFields": {
                        "publicationDate": {"$ifNull": ["$publishedAt", "$createdAt"]}
                    }
                },
                {"$sort": {"publicationDate": -1, "_id": -1}},
                {"$skip": (page - 1) * page_size},
                {"$limit": page_size},
                {"$project": {"publicationDate": 0}},
            ]
        )
        return {
            "items": [self.job_document(j) for j in rows],
            "total": total,
            "page": page,
            "pageSize": page_size,
        }

    def get_job(self, id, user=None):
        job = self.db.joboffers.find_one({"_id": self.s.identifier(id)})
        if not job or (
            job.get("status") != "OPEN"
            and (not user or user["_id"] != job["recruiterId"])
            and (not user or user["role"] != "ADMIN")
        ):
            raise HTTPException(404, "Offre introuvable")
        return self.job_document(job)

    def save_job(self, data, user, id=None):
        values = data.model_dump()
        profession = self.validate(values)
        owner = self.establishment(user, approved=values["status"] != "DRAFT")
        if owner["establishmentId"] != values["establishmentId"]:
            raise HTTPException(
                422, "Le secteur doit correspondre à votre établissement"
            )
        values["minimumExperience"] = {
            "DEBUTANT": 0,
            "INTERMEDIAIRE": 3,
            "EXPERIMENTE": 5.01,
        }[values["experienceLevel"]]
        values["qualificationIds"] = sorted(
            set(values["qualificationIds"])
            | set(profession.get("requiredQualificationIds", []))
        )
        values.update(
            title=values["title"].strip(),
            sector=values["establishmentId"],
            professionLabel=profession["label"],
            updatedAt=now(),
        )
        requested_status = values["status"]
        if id:
            oid = self.s.identifier(id)
            existing = self.db.joboffers.find_one(
                {"_id": oid, "recruiterId": user["_id"]}
            )
            if existing and existing.get("moderated"):
                raise HTTPException(403, "Offre suspendue par la modération")
            if requested_status == "OPEN":
                values["publishedAt"] = existing.get("publishedAt") or (
                    existing.get("createdAt")
                    if existing.get("status") == "OPEN"
                    else now()
                )
                values["postedDate"] = values["publishedAt"]
                loyalty.reserve_publication(self.db, user, oid)
            if not self.db.joboffers.update_one(
                {"_id": oid, "recruiterId": user["_id"]}, {"$set": values}
            ).matched_count:
                raise HTTPException(404, "Offre introuvable")
        else:
            values.update(
                recruiterId=user["_id"], createdAt=now(), postedDate=now(), applicants=0
            )
            values["status"] = "DRAFT"
            oid = self.db.joboffers.insert_one(values).inserted_id
            if requested_status == "OPEN":
                loyalty.reserve_publication(self.db, user, oid)
                self.db.joboffers.update_one(
                    {"_id": oid},
                    {
                        "$set": {
                            "status": "OPEN",
                            "publishedAt": now(),
                            "postedDate": now(),
                        }
                    },
                )
        job = self.db.joboffers.find_one({"_id": oid})
        if job["status"] == "OPEN":
            self.job_alerts(job)
        return self.job_document(job)

    def job_alerts(self, job):
        for profile in self.db.candidates.find(
            {"emailAlerts": True, "professionId": job["professionId"]}
        ):
            match = compare(profile, job)
            if match["eligible"] and match["score"] >= 65:
                self.send(
                    profile["userId"],
                    "Offre urgente compatible"
                    if job.get("urgent")
                    else "Nouvelle offre compatible",
                    "Une offre correspond à vos critères professionnels. Consultez les détails et vérifiez les conditions.",
                    "/jobs/" + str(job["_id"]),
                    "alert:" + str(profile["userId"]) + ":" + str(job["_id"]),
                )

    def save_profile(self, data, user):
        values = data.model_dump()
        documents = list(
            self.db.diplomas.find(
                {
                    "_id": {"$in": [self.s.identifier(x) for x in data.diplomaIds]},
                    "userId": user["_id"],
                    "content": {"$ne": b""},
                }
            )
        )
        # Les références fournies doivent toujours appartenir au candidat.
        supported = set(data.qualificationIds).issubset(
            {q for d in documents for q in d["qualificationIds"]}
        )
        if len(documents) != len(set(data.diplomaIds)) or (
            not supported and not self.s.uploads_disabled(user)
        ):
            raise HTTPException(
                422,
                "Joignez un justificatif PDF pour chaque diplôme ou autorisation sélectionné",
            )
        profession = self.validate(values)
        for exp in values["professionalExperiences"]:
            if exp["establishmentProfileId"]:
                linked = self.db.establishments.find_one(
                    {
                        "_id": self.s.identifier(exp["establishmentProfileId"]),
                        "approved": True,
                    }
                )
                owner = (
                    self.db.users.find_one(
                        {"_id": linked["userId"], "disabled": {"$ne": True}}
                    )
                    if linked
                    else None
                )
                if not owner:
                    raise HTTPException(422, "Établissement référencé indisponible")
                for field in ("location", "commune", "address"):
                    exp[field] = linked[field]
                exp["company"] = linked["name"]
        values["hasCV"] = True
        values["title"] = profession["label"]
        values["updatedAt"] = now()
        previous = self.db.candidates.find_one({"userId": user["_id"]}) or {}
        identity_changed = any(
            previous.get(k) != values[k]
            for k in (
                "name",
                "birthName",
                "givenNames",
                "usageName",
                "professionId",
                "diplomaIds",
                "otherQualification",
            )
        )
        values["profileValidated"] = (
            supported
            and bool(previous.get("profileValidated"))
            and not identity_changed
            and not any(
                previous.get(k) != values[k]
                for k in (
                    "name",
                    "professionId",
                    "qualificationIds",
                    "otherQualification",
                    "diplomaIds",
                )
            )
        )
        verified = (
            set()
            if identity_changed or not supported
            else set(previous.get("verifiedQualificationIds", []))
        ) & set(values["qualificationIds"])
        values["verifiedQualificationIds"] = sorted(verified)
        with store.write(self.db, user["_id"]) as session:
            store.check_references(self.db, user["_id"], values, session)
            self.db.candidates.update_one(
                {"userId": user["_id"]},
                {"$set": values, "$setOnInsert": {"createdAt": now()}},
                upsert=True,
                session=session,
            )
        self.db.users.update_one(
            {"_id": user["_id"]},
            {"$set": {"name": values["name"], "phone": values["phone"]}},
        )
        privacy = {
            k: values[k]
            for k in (
                "visibility",
                "allowCV",
                "allowContact",
                "emailAlerts",
                "publicPreview",
            )
        }
        if any(previous.get(k) != v for k, v in privacy.items()):
            self.db.consents.insert_one(
                {
                    "userId": user["_id"],
                    "settings": privacy,
                    "version": "v3",
                    "createdAt": now(),
                }
            )
        self.db.profile_drafts.delete_one({"_id": user["_id"]})
        loyalty.sync(self.db, user)
        return encode(self.db.candidates.find_one({"userId": user["_id"]}))

    def participant(self, id, user):
        item = self.db.applications.find_one({"_id": self.s.identifier(id)})
        if not item or user["_id"] not in (item["candidateId"], item["recruiterId"]):
            raise HTTPException(404, "Candidature introuvable")
        return item

    def granted(self, candidate_id, user):
        return bool(
            self.db.applications.find_one(
                {
                    "candidateId": candidate_id,
                    "recruiterId": user["_id"],
                    "consentToShare": True,
                    "status": {"$ne": "RETIREE"},
                }
            )
        )

    def candidate_document(self, profile, user, grant=False):
        owner = self.db.users.find_one({"_id": profile["userId"]})
        if not owner or owner.get("disabled"):
            raise HTTPException(404, "Profil introuvable")
        result = encode(profile)
        if user["_id"] == profile["userId"] or user["role"] == "ADMIN":
            return {**result, "reviews": self.review_summary(profile["userId"])}
        for private_key in (
            "birthName",
            "usageName",
            "givenNames",
            "gender",
            "diplomaIds",
        ):
            result.pop(private_key, None)
        self.establishment(user)
        visibility = profile.get("visibility", "PRIVATE")
        if not grant and visibility == "PRIVATE":
            raise HTTPException(404, "Profil introuvable")
        if not grant and visibility == "ANONYMOUS":
            safe = {
                k: result[k]
                for k in (
                    "id",
                    "professionId",
                    "specialtyId",
                    "title",
                    "location",
                    "experienceYears",
                    "qualificationIds",
                    "verifiedQualificationIds",
                    "contracts",
                    "nationalMobility",
                )
                if k in result
            }
            return {
                **safe,
                "userId": str(profile["userId"]),
                "name": "Profil anonyme",
                "anonymous": True,
                "hasCV": False,
                "experience": "Débutant (0–2 ans)"
                if profile.get("experienceYears", 0) < 3
                else "Intermédiaire (3–5 ans)"
                if profile.get("experienceYears", 0) <= 5
                else "Expérimenté (+ 5 ans)",
                "skills": [],
                "reviews": {"average": None, "count": 0},
            }
        # Legacy profile+CV agreements remain valid; new profile-only agreements
        # never grant file access. An independently opted-in CV remains separate.
        cv_grant = bool(
            self.db.applications.find_one(
                {
                    "candidateId": profile["userId"],
                    "recruiterId": user["_id"],
                    "consentToShare": True,
                    "status": {"$ne": "RETIREE"},
                    "consentScope": {"$ne": "PROFILE_ONLY"},
                }
            )
        )
        result["hasCV"] = bool(profile.get("hasCV")) and (
            cv_grant or (visibility == "VERIFIED" and profile.get("allowCV", False))
        )
        if not grant and not profile.get("allowContact"):
            result.pop("phone", None)
        result["contactEmail"] = (
            owner["email"] if grant or profile.get("allowContact") else None
        )
        result["reviews"] = self.review_summary(profile["userId"])
        return result

    def candidate_detail(self, id, user):
        oid = self.s.identifier(id)
        profile = self.db.candidates.find_one({"userId": oid})
        if not profile:
            raise HTTPException(404, "Profil introuvable")
        if user["role"] == "CANDIDATE" and user["_id"] != oid:
            raise HTTPException(403, "Accès interdit")
        return self.candidate_document(profile, user, self.granted(oid, user))

    def can_cv(self, id, user):
        profile = self.candidate_detail(id, user)
        if (
            user["role"] != "ADMIN"
            and user["_id"] != self.s.identifier(id)
            and not profile.get("hasCV")
        ):
            raise HTTPException(403, "Ce CV privé ne vous est pas accessible")
        return profile

    def candidates(
        self,
        user,
        page=1,
        page_size=12,
        q="",
        profession="",
        specialty="",
        location="",
        minimum=0,
        availability="",
    ):
        self.establishment(user)
        query = {
            "visibility": {"$in": ["ANONYMOUS", "VERIFIED"]},
            "experienceYears": {"$gte": minimum},
        }
        for key, value in [
            ("professionId", profession),
            ("specialtyId", specialty),
            ("location", location),
            ("availableFrom", availability),
        ]:
            if value:
                query[key] = {"$lte": value} if key == "availableFrom" else value
        if q:
            # Searching anonymous free-text could reveal hidden identity through query probes.
            query["$or"] = [
                {"title": {"$regex": re.escape(q), "$options": "i"}},
                {
                    "visibility": "VERIFIED",
                    "skills": {"$regex": re.escape(q), "$options": "i"},
                },
            ]
        items = []
        for p in self.db.candidates.find(query).sort("updatedAt", -1):
            try:
                items.append(self.candidate_document(p, user))
            except HTTPException:
                continue
        return {
            "items": items[(page - 1) * page_size : page * page_size],
            "total": len(items),
            "page": page,
            "pageSize": page_size,
        }

    def complete_job(self, job):
        try:
            data = Job.model_validate(
                {
                    **{k: v for k, v in job.items() if k in Job.model_fields},
                    "status": "OPEN",
                }
            )
        except ValueError:
            raise HTTPException(
                422,
                "Complétez toutes les informations obligatoires de l’offre avant de la publier",
            )
        self.validate(data.model_dump())

    def invite(self, candidate_id, data, user):
        establishment = self.establishment(user)
        target = self.s.identifier(candidate_id)
        profile = self.db.candidates.find_one({"userId": target})
        if not profile:
            raise HTTPException(404, "Profil indisponible")
        self.candidate_document(profile, user)  # checks active owner and visibility
        if profile.get("visibility", "PRIVATE") == "PRIVATE":
            raise HTTPException(404, "Profil indisponible")
        if not self.db.users.find_one(
            {
                "_id": target,
                "role": "CANDIDATE",
                "emailVerified": True,
                "disabled": {"$ne": True},
            }
        ):
            raise HTTPException(
                409,
                "Ce candidat doit confirmer son adresse email avant de recevoir une invitation",
            )
        job = self.db.joboffers.find_one(
            {
                "_id": self.s.identifier(data.jobId),
                "recruiterId": user["_id"],
                "status": "OPEN",
                "moderated": {"$ne": True},
            }
        )
        if not job:
            raise HTTPException(
                422, "Sélectionnez une de vos offres publiées et disponibles"
            )
        self.complete_job(job)
        if self.db.applications.find_one({"candidateId": target, "jobId": job["_id"]}):
            raise HTTPException(409, "Ce candidat a déjà répondu à cette offre")
        if self.db.contact_invitations.find_one(
            {"candidateId": target, "jobId": job["_id"]}
        ):
            raise HTTPException(
                409, "Une invitation existe déjà pour ce profil et cette offre"
            )
        counters = []
        for kind, owner, limit in (
            ("sender", user["_id"], 20),
            ("recipient", target, 5),
        ):
            key = f"{kind}:{owner}:{now().date().isoformat()}"
            self.db.invitation_limits.update_one(
                {"_id": key}, {"$setOnInsert": {"count": 0}}, upsert=True
            )
            if not self.db.invitation_limits.update_one(
                {"_id": key, "count": {"$lt": limit}}, {"$inc": {"count": 1}}
            ).modified_count:
                for reserved in counters:
                    self.db.invitation_limits.update_one(
                        {"_id": reserved}, {"$inc": {"count": -1}}
                    )
                raise HTTPException(
                    429,
                    "La limite quotidienne d’invitations est atteinte. Réessayez demain.",
                )
            counters.append(key)
        try:
            result = self.db.contact_invitations.insert_one(
                {
                    "candidateId": target,
                    "recruiterId": user["_id"],
                    "jobId": job["_id"],
                    "status": "PENDING",
                    "createdAt": now(),
                }
            )
        except Exception as exc:
            for reserved in counters:
                self.db.invitation_limits.update_one(
                    {"_id": reserved}, {"$inc": {"count": -1}}
                )
            if isinstance(exc, DuplicateKeyError):
                raise HTTPException(409, "Invitation déjà envoyée")
            raise
        self.send(
            target,
            "Invitation à consulter une offre",
            f"{establishment['name']} vous invite à consulter une offre. Votre identité et vos coordonnées restent masquées tant que vous ne choisissez pas de postuler avec votre accord.",
            "/dashboard#invitations",
            "invitation:" + str(result.inserted_id),
        )
        self.s.notify(
            target,
            "Invitation d’un recruteur",
            "Retrouvez l’offre et les choix de réponse dans la rubrique Invitations de votre espace.",
        )
        return {"id": str(result.inserted_id), "status": "PENDING"}

    def apply(self, id, data, user):
        self.s.require_verified(user)
        if not data.consentToShare:
            raise HTTPException(
                422, "Votre accord de transmission du profil est nécessaire"
            )
        job = self.db.joboffers.find_one(
            {"_id": self.s.identifier(id), "status": "OPEN", "moderated": {"$ne": True}}
        )
        if not job:
            raise HTTPException(404, "Offre indisponible")
        profile = self.db.candidates.find_one(
            {"userId": user["_id"], "professionId": {"$exists": True}}
        )
        if not profile:
            raise HTTPException(
                422, "Complétez votre profil professionnel avant de postuler"
            )
        record = {
            "candidateId": user["_id"],
            "recruiterId": job["recruiterId"],
            "jobId": job["_id"],
            "message": data.message,
            "consentToShare": True,
            "consentScope": "PROFILE_ONLY",
            "status": "ENVOYEE",
            "createdAt": now(),
            "updatedAt": now(),
            "collaborationConfirmedBy": [],
        }
        try:
            record["_id"] = self.db.applications.insert_one(record).inserted_id
        except DuplicateKeyError:
            raise HTTPException(409, "Vous avez déjà postulé à cette offre")
        self.db.contact_invitations.update_one(
            {
                "candidateId": user["_id"],
                "jobId": job["_id"],
                "status": {"$in": ["PENDING", "DECLINED"]},
            },
            {"$set": {"status": "APPLIED", "respondedAt": now()}},
        )
        self.db.joboffers.update_one({"_id": job["_id"]}, {"$inc": {"applicants": 1}})
        self.db.consents.insert_one(
            {
                "userId": user["_id"],
                "applicationId": record["_id"],
                "purpose": "Transmission du profil à cet établissement ; échanges par email ou téléphone selon les coordonnées communiquées",
                "scope": "PROFILE_ONLY",
                "createdAt": now(),
            }
        )
        self.send(
            job["recruiterId"],
            "Nouvelle candidature",
            "Une candidature a été reçue. Connectez-vous pour la consulter en toute confidentialité.",
            "/dashboard?application=" + str(record["_id"]),
            "received:" + str(record["_id"]),
        )
        self.send(
            user["_id"],
            "Candidature enregistrée",
            "Votre candidature a été enregistrée. Retrouvez son suivi dans votre espace.",
            "/dashboard?application=" + str(record["_id"]),
            "confirmation:" + str(record["_id"]),
        )
        self.s.notify(
            job["recruiterId"],
            "Nouvelle candidature",
            "Consultez la candidature dans votre espace.",
        )
        return encode(record)

    def application_doc(self, app, user, details=False):
        job = self.db.joboffers.find_one({"_id": app["jobId"]})
        candidate = self.db.users.find_one({"_id": app["candidateId"]})
        result = {
            **encode(app),
            "jobTitle": job.get("title", "Offre indisponible")
            if job
            else "Offre indisponible",
        }
        if user["role"] == "RECRUITER":
            result["candidateName"] = (
                candidate.get("name", "Compte fermé")
                if candidate and not candidate.get("disabled")
                else "Compte fermé"
            )
        if details and app["status"] != "RETIREE":
            other_id = (
                app["candidateId"]
                if user["role"] == "RECRUITER"
                else app["recruiterId"]
            )
            other = self.db.users.find_one({"_id": other_id})
            if other and not other.get("disabled"):
                result["contactEmail"] = other["email"]
            if user["role"] == "RECRUITER":
                self.establishment(user)
                profile = self.db.candidates.find_one({"userId": app["candidateId"]})
                if profile:
                    result["profile"] = self.candidate_document(
                        profile, user, grant=True
                    )
        return result

    def matches(self, user, job_id=None):
        corpus = [
            j.get("requiredSkills", "")
            for j in self.db.joboffers.find({"status": "OPEN"}).limit(500)
        ]
        if user["role"] == "CANDIDATE":
            profile = self.db.candidates.find_one({"userId": user["_id"]})
            if not profile:
                return {
                    "items": [],
                    "message": "Complétez votre profil pour obtenir des recommandations.",
                }
            items = []
            excluded = 0
            for job in self.db.joboffers.find(
                {"status": "OPEN", "moderated": {"$ne": True}}
            ).limit(500):
                match = compare(profile, job, corpus)
                if match["eligible"]:
                    items.append({"job": self.job_document(job), "match": match})
                else:
                    excluded += 1
            return {
                "items": sorted(items, key=lambda x: x["match"]["score"], reverse=True)[
                    :50
                ],
                "excluded": excluded,
                "message": "Les qualifications réglementaires doivent être vérifiées. Ces recommandations ne sont pas des décisions de recrutement.",
            }
        self.establishment(user)
        job = self.db.joboffers.find_one(
            {"_id": self.s.identifier(job_id or ""), "recruiterId": user["_id"]}
        )
        if not job:
            raise HTTPException(404, "Offre introuvable")
        items = []
        for profile in self.db.candidates.find(
            {"visibility": {"$in": ["ANONYMOUS", "VERIFIED"]}}
        ).limit(500):
            match = compare(profile, job, corpus)
            if match["eligible"]:
                try:
                    items.append(
                        {
                            "candidate": self.candidate_document(profile, user),
                            "match": match,
                        }
                    )
                except HTTPException:
                    continue
        return {
            "items": sorted(items, key=lambda x: x["match"]["score"], reverse=True)[
                :50
            ],
            "message": "Classement professionnel explicable. Les profils privés ne sont pas recherchés.",
        }

    def review_summary(self, target):
        rows = list(self.db.reviews.find({"targetId": target, "status": "APPROVED"}))
        return {
            "average": round(sum(r["rating"] for r in rows) / len(rows), 1)
            if rows
            else None,
            "count": len(rows),
        }


def register_routes(app, svc):
    router = APIRouter()
    s = svc.s
    db = svc.db

    @router.get("/api/geography")
    def geography():
        return {"wilayas": GEOGRAPHY}

    @router.get("/api/my/loyalty")
    def my_loyalty(user=Depends(s.current_user)):
        return loyalty.dashboard(db, user)

    @router.post("/api/my/premium")
    def premium(user=Depends(s.current_user)):
        s.require_verified(user)
        raise HTTPException(
            410, "L’offre CV Premium n’est plus disponible. Aucun point n’a été débité."
        )

    @router.get("/api/establishments/search")
    def directory(
        q: str = Query("", max_length=120),
        location: str = "",
        user=Depends(s.current_user),
    ):
        query = {"approved": True}
        if q:
            query["name"] = {"$regex": re.escape(q), "$options": "i"}
        if location:
            query["location"] = location
        rows = []
        for est in db.establishments.find(query).sort("name", 1).limit(30):
            if db.users.find_one({"_id": est["userId"], "disabled": {"$ne": True}}):
                rows.append(
                    {
                        "id": str(est["_id"]),
                        **{
                            k: est[k]
                            for k in ("name", "location", "commune", "address")
                        },
                    }
                )
        return {"items": rows}

    @router.get("/api/catalog")
    def catalog():
        return {"items": svc.catalog()}

    @router.get("/api/joboffers")
    def jobs(
        page: int = Query(1, ge=1),
        pageSize: int = Query(12, ge=1, le=50),
        q: str = Query("", max_length=120),
        professionId: str = "",
        specialtyId: str = "",
        sector: str = "",
        location: str = "",
        commune: str = Query("", max_length=100),
        contractType: str = "",
        urgent: bool | None = None,
        experienceLevel: str = "",
    ):
        return svc.jobs(
            page,
            pageSize,
            q,
            professionId,
            specialtyId,
            sector,
            location,
            commune,
            contractType,
            urgent,
            experienceLevel,
        )

    @router.get("/api/joboffers/{id}")
    def job(id: str):
        return svc.get_job(id)

    @router.post("/api/joboffers", status_code=201)
    def create(data: Job, user=Depends(s.role_required("RECRUITER"))):
        return svc.save_job(data, user)

    @router.get("/api/my/jobs")
    def own_jobs(user=Depends(s.role_required("RECRUITER"))):
        return [
            svc.job_document(j)
            for j in db.joboffers.find({"recruiterId": user["_id"]})
            .sort("createdAt", -1)
            .limit(500)
        ]

    @router.get("/api/my/jobs/{id}")
    def own_job(id: str, user=Depends(s.role_required("RECRUITER"))):
        return svc.get_job(id, user)

    @router.put("/api/my/jobs/{id}")
    def edit(id: str, data: Job, user=Depends(s.role_required("RECRUITER"))):
        return svc.save_job(data, user, id)

    @router.patch("/api/my/jobs/{id}/status")
    def job_status(
        id: str, data: JobStatus, user=Depends(s.role_required("RECRUITER"))
    ):
        oid = s.identifier(id)
        record = db.joboffers.find_one({"_id": oid, "recruiterId": user["_id"]})
        if not record:
            raise HTTPException(404, "Offre introuvable")
        if data.status == "OPEN":
            svc.establishment(user)
            if record.get("moderated"):
                raise HTTPException(403, "Offre clôturée par la modération")
        if data.status == "OPEN":
            svc.complete_job(record)
            loyalty.reserve_publication(db, user, oid)
            if not record.get("publishedAt"):
                db.joboffers.update_one(
                    {"_id": oid}, {"$set": {"publishedAt": now(), "postedDate": now()}}
                )
        db.joboffers.update_one(
            {"_id": oid}, {"$set": {"status": data.status, "updatedAt": now()}}
        )
        if data.status == "OPEN":
            svc.job_alerts(db.joboffers.find_one({"_id": oid}))
        return {"ok": True}

    @router.post("/api/my/profile/hide")
    def hide_profile(user=Depends(s.role_required("CANDIDATE"))):
        privacy = {
            "visibility": "PRIVATE",
            "publicPreview": False,
            "allowCV": False,
            "allowContact": False,
        }
        db.candidates.update_one(
            {"userId": user["_id"]}, {"$set": {**privacy, "updatedAt": now()}}
        )
        db.profile_drafts.update_one(
            {"_id": user["_id"]},
            {"$set": {"data." + key: value for key, value in privacy.items()}},
        )
        db.consents.insert_one(
            {
                "userId": user["_id"],
                "settings": privacy,
                "version": "v3-privacy",
                "createdAt": now(),
            }
        )
        return {"ok": True}

    @router.put("/api/my/profile/draft")
    def save_profile_draft(data: dict, user=Depends(s.current_user)):
        if user["role"] not in ("CANDIDATE", "RECRUITER"):
            raise HTTPException(403, "Profil professionnel requis")
        model = Establishment if user["role"] == "RECRUITER" else Profile
        if set(data) - set(model.model_fields):
            raise HTTPException(422, "Champ de brouillon inconnu")
        if len(json.dumps(data, ensure_ascii=False).encode()) > 50000:
            raise HTTPException(413, "Brouillon limité à 50 Ko")
        lists = {
            "establishmentIds",
            "qualificationIds",
            "mobileWilayas",
            "contracts",
            "skills",
            "diplomaIds",
            "professionalExperiences",
        }
        numbers = {"experienceYears", "salaryExpectation"}
        booleans = {
            "nationalMobility",
            "publicPreview",
            "allowCV",
            "allowContact",
            "emailAlerts",
        }
        for key, value in data.items():
            if key in lists:
                valid = isinstance(value, list) and len(value) <= 100
                if valid and key == "professionalExperiences":
                    valid = all(
                        isinstance(row, dict)
                        and all(isinstance(v, (str, bool)) for v in row.values())
                        for row in value
                    )
                elif valid:
                    valid = all(isinstance(v, str) for v in value)
            elif key in numbers:
                valid = value is None or (type(value) in (int, float))
            elif key in booleans:
                valid = isinstance(value, bool)
            else:
                valid = isinstance(value, str)
            if not valid:
                raise HTTPException(422, "Format de brouillon invalide : " + key)
        try:
            values = professional_text(data)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        with store.write(db, user["_id"]) as session:
            store.check_references(db, user["_id"], values, session)
            db.profile_drafts.update_one(
                {"_id": user["_id"]},
                {"$set": {"data": values, "updatedAt": now()}},
                upsert=True,
                session=session,
            )
        return {
            "ok": True,
            "message": "Brouillon enregistré. Il reste privé et ne modifie pas votre profil publié.",
        }

    @router.get("/api/my/profile")
    def own_profile(user=Depends(s.current_user)):
        collection = db.establishments if user["role"] == "RECRUITER" else db.candidates
        doc = collection.find_one({"userId": user["_id"]})
        draft = db.profile_drafts.find_one({"_id": user["_id"]})
        result = (
            encode(doc)
            if doc
            else {
                "name": user.get("name", ""),
                "visibility": "PRIVATE",
                "allowCV": False,
                "allowContact": False,
                "emailAlerts": False,
            }
        )

        if draft:
            result["draftData"] = draft["data"]
            result["draftSavedAt"] = encode(draft["updatedAt"])
        return result

    @router.put("/api/my/establishment")
    def establishment(data: Establishment, user=Depends(s.role_required("RECRUITER"))):
        svc.row(data.establishmentId, "establishment")
        db.establishments.update_one(
            {"userId": user["_id"]},
            {
                "$set": {
                    **data.model_dump(),
                    "approved": False,
                    "validationStatus": "IN_REVIEW",
                    "updatedAt": now(),
                }
            },
            upsert=True,
        )
        db.profile_drafts.delete_one({"_id": user["_id"]})
        db.joboffers.update_many(
            {"recruiterId": user["_id"], "status": "OPEN"},
            {"$set": {"status": "SUSPENDED", "updatedAt": now()}},
        )
        loyalty.sync(db, user)
        return encode(db.establishments.find_one({"userId": user["_id"]}))

    @router.put("/api/candidates/{id}")
    def profile(id: str, data: Profile, user=Depends(s.role_required("CANDIDATE"))):
        if s.identifier(id) != user["_id"]:
            raise HTTPException(403, "Modification d’un autre profil interdite")
        return svc.save_profile(data, user)

    @router.get("/api/candidates")
    def candidates(
        page: int = Query(1, ge=1),
        pageSize: int = Query(12, ge=1, le=50),
        q: str = Query("", max_length=120),
        professionId: str = "",
        specialtyId: str = "",
        location: str = "",
        minimumExperience: float = Query(0, ge=0, le=70),
        availableBefore: str = "",
        user=Depends(s.role_required("RECRUITER")),
    ):
        return svc.candidates(
            user,
            page,
            pageSize,
            q,
            professionId,
            specialtyId,
            location,
            minimumExperience,
            availableBefore,
        )

    @router.get("/api/candidates/preview")
    def public_candidates(
        page: int = Query(1, ge=1), pageSize: int = Query(12, ge=1, le=30)
    ):
        grouped = list(
            db.candidates.aggregate(
                [
                    {
                        "$match": {
                            "publicPreview": True,
                            "visibility": {"$in": ["ANONYMOUS", "VERIFIED"]},
                        }
                    },
                    {
                        "$lookup": {
                            "from": "users",
                            "localField": "userId",
                            "foreignField": "_id",
                            "as": "owner",
                        }
                    },
                    {"$match": {"owner": {"$elemMatch": {"disabled": {"$ne": True}}}}},
                    {
                        "$facet": {
                            "rows": [
                                {"$sort": {"createdAt": -1, "_id": -1}},
                                {"$skip": (page - 1) * pageSize},
                                {"$limit": pageSize},
                            ],
                            "count": [{"$count": "total"}],
                        }
                    },
                ]
            )
        )[0]
        items = []
        for index, profile in enumerate(grouped["rows"]):
            specialty = db.catalog.find_one(
                {"id": profile.get("specialtyId"), "active": True}
            )
            years = profile.get("experienceYears", 0)
            items.append(
                {
                    "id": "preview-" + str((page - 1) * pageSize + index),
                    "userId": "",
                    "name": "Profil anonyme",
                    "title": profile.get("title", "Professionnel de santé"),
                    "location": "Algérie",
                    "experience": "Débutant (0–2 ans)"
                    if years < 3
                    else "Intermédiaire (3–5 ans)"
                    if years <= 5
                    else "Expérimenté (+ 5 ans)",
                    "skills": [specialty["label"]] if specialty else [],
                    "availability": "Aperçu public autorisé",
                    "anonymous": True,
                }
            )
        return {
            "items": items,
            "total": grouped["count"][0]["total"] if grouped["count"] else 0,
            "page": page,
            "pageSize": pageSize,
        }

    @router.post("/api/candidates/{id}/invitations", status_code=201)
    def invite_candidate(
        id: str, data: ContactInvitation, user=Depends(s.role_required("RECRUITER"))
    ):
        return svc.invite(id, data, user)

    @router.get("/api/my/contact-invitations")
    def invitations(user=Depends(s.current_user)):
        if user["role"] not in ("CANDIDATE", "RECRUITER"):
            raise HTTPException(403, "Espace professionnel requis")
        key = "candidateId" if user["role"] == "CANDIDATE" else "recruiterId"
        rows = []
        for item in (
            db.contact_invitations.find({key: user["_id"]})
            .sort("createdAt", -1)
            .limit(100)
        ):
            job = db.joboffers.find_one({"_id": item["jobId"]}) or {}
            employer = db.establishments.find_one({"userId": item["recruiterId"]}) or {}
            owner = db.users.find_one(
                {"_id": item["recruiterId"], "disabled": {"$ne": True}}
            )
            available = bool(
                owner
                and employer.get("approved")
                and job.get("status") == "OPEN"
                and not job.get("moderated")
            )
            rows.append(
                {
                    "id": str(item["_id"]),
                    "jobId": str(item["jobId"]),
                    "jobTitle": job.get("title", "Offre indisponible"),
                    "establishmentName": employer.get(
                        "name", "Établissement indisponible"
                    ),
                    "status": item["status"],
                    "available": available,
                }
            )
        return rows

    @router.post("/api/my/contact-invitations/{id}/decline")
    def decline_invitation(id: str, user=Depends(s.role_required("CANDIDATE"))):
        changed = db.contact_invitations.update_one(
            {"_id": s.identifier(id), "candidateId": user["_id"], "status": "PENDING"},
            {"$set": {"status": "DECLINED", "respondedAt": now()}},
        )
        if not changed.modified_count:
            raise HTTPException(404, "Invitation indisponible ou déjà traitée")
        return {"ok": True}

    @router.get("/api/candidates/{id}")
    def detail(id: str, user=Depends(s.current_user)):
        return svc.candidate_detail(id, user)

    @router.post("/api/jobs/{id}/apply", status_code=201)
    def apply(id: str, data: Application, user=Depends(s.role_required("CANDIDATE"))):
        return svc.apply(id, data, user)

    @router.get("/api/my/applications")
    def applications(user=Depends(s.role_required("CANDIDATE"))):
        return [
            svc.application_doc(a, user)
            for a in db.applications.find({"candidateId": user["_id"]})
            .sort("createdAt", -1)
            .limit(500)
        ]

    @router.get("/api/recruiter/applications")
    def received(user=Depends(s.role_required("RECRUITER"))):
        owner = db.establishments.find_one({"userId": user["_id"], "approved": True})
        if not owner or not user.get("emailVerified"):
            return []
        return [
            svc.application_doc(a, user)
            for a in db.applications.find({"recruiterId": user["_id"]})
            .sort("createdAt", -1)
            .limit(500)
        ]

    @router.get("/api/applications/{id}")
    def application(id: str, user=Depends(s.current_user)):
        return svc.application_doc(svc.participant(id, user), user, True)

    @router.patch("/api/applications/{id}/status")
    def status(
        id: str, data: ApplicationStatus, user=Depends(s.role_required("RECRUITER"))
    ):
        svc.establishment(user)
        a = svc.participant(id, user)
        if a["status"] == "RETIREE":
            raise HTTPException(409, "Candidature retirée par le candidat")
        db.applications.update_one(
            {"_id": a["_id"]}, {"$set": {"status": data.status, "updatedAt": now()}}
        )
        svc.send(
            a["candidateId"],
            "Suivi de votre candidature",
            "Le statut de votre candidature a été mis à jour.",
            "/dashboard?application=" + id,
            "status:" + id + ":" + data.status,
        )
        s.notify(a["candidateId"], "Candidature mise à jour", data.status)
        return {"ok": True}

    @router.post("/api/applications/{id}/withdraw")
    def withdraw(id: str, user=Depends(s.role_required("CANDIDATE"))):
        a = svc.participant(id, user)
        if a["status"] == "RETIREE":
            return {"ok": True}
        db.applications.update_one(
            {"_id": a["_id"]}, {"$set": {"status": "RETIREE", "updatedAt": now()}}
        )
        db.contact_invitations.update_one(
            {"candidateId": user["_id"], "jobId": a["jobId"], "status": "APPLIED"},
            {"$set": {"status": "WITHDRAWN", "respondedAt": now()}},
        )
        svc.send(
            a["recruiterId"],
            "Candidature retirée",
            "Une candidature a été retirée. Les accès associés au profil et au CV sont révoqués.",
            "/dashboard",
            "withdraw:" + id,
        )
        return {"ok": True}

    @router.get("/api/my/saved")
    def saved(user=Depends(s.role_required("CANDIDATE"))):
        ids = [r["jobId"] for r in db.saved_jobs.find({"candidateId": user["_id"]})]
        return [
            svc.job_document(j)
            for j in db.joboffers.find({"_id": {"$in": ids}, "status": "OPEN"})
        ]

    @router.post("/api/jobs/{id}/save")
    def save(id: str, user=Depends(s.role_required("CANDIDATE"))):
        job = svc.get_job(id)
        db.saved_jobs.update_one(
            {"candidateId": user["_id"], "jobId": ObjectId(job["id"])},
            {"$setOnInsert": {"createdAt": now()}},
            upsert=True,
        )
        return {"ok": True}

    @router.delete("/api/jobs/{id}/save")
    def unsave(id: str, user=Depends(s.role_required("CANDIDATE"))):
        db.saved_jobs.delete_one(
            {"candidateId": user["_id"], "jobId": s.identifier(id)}
        )
        return {"ok": True}

    @router.get("/api/matching/jobs")
    def match_jobs(user=Depends(s.role_required("CANDIDATE"))):
        return svc.matches(user)

    @router.get("/api/matching/candidates/{job_id}")
    def match_candidates(job_id: str, user=Depends(s.role_required("RECRUITER"))):
        return svc.matches(user, job_id)

    @router.post("/api/applications/{id}/collaboration-confirmation")
    def collaboration(id: str, user=Depends(s.current_user)):
        a = svc.participant(id, user)
        if a["status"] != "ACCEPTEE":
            raise HTTPException(
                409,
                "La candidature doit être retenue avant de confirmer la collaboration",
            )
        db.applications.update_one(
            {"_id": a["_id"]},
            {"$addToSet": {"collaborationConfirmedBy": str(user["_id"])}},
        )
        return {"ok": True}

    @router.post("/api/applications/{id}/reviews", status_code=201)
    def review(id: str, data: Review, user=Depends(s.current_user)):
        s.require_verified(user)
        a = svc.participant(id, user)
        if a["status"] != "ACCEPTEE" or not {
            str(a["candidateId"]),
            str(a["recruiterId"]),
        }.issubset(set(a.get("collaborationConfirmedBy", []))):
            raise HTTPException(
                403, "La collaboration doit être confirmée par les deux parties"
            )
        target = (
            a["recruiterId"] if user["_id"] == a["candidateId"] else a["candidateId"]
        )
        try:
            record = db.reviews.insert_one(
                {
                    "applicationId": a["_id"],
                    "authorId": user["_id"],
                    "targetId": target,
                    **data.model_dump(),
                    "status": "PENDING",
                    "createdAt": now(),
                }
            )
        except DuplicateKeyError:
            raise HTTPException(
                409, "Une seule évaluation est autorisée par relation et par auteur"
            )
        return {"id": str(record.inserted_id), "status": "PENDING"}

    @router.get("/api/reviews/{target_id}")
    def reviews(target_id: str, user=Depends(s.current_user)):
        target = s.identifier(target_id)
        owner = db.users.find_one({"_id": target})
        if not owner or owner.get("disabled"):
            raise HTTPException(404, "Compte introuvable")
        if owner["role"] == "CANDIDATE":
            profile = svc.candidate_detail(target_id, user)
            if profile.get("anonymous"):
                return {"items": [], "summary": {"average": None, "count": 0}}
        rows = [
            {
                "id": str(r["_id"]),
                "rating": r["rating"],
                "body": r["body"],
                "createdAt": r["createdAt"].isoformat(),
                "authorLabel": "Professionnel — collaboration confirmée",
            }
            for r in db.reviews.find({"targetId": target, "status": "APPROVED"}).limit(
                100
            )
        ]
        return {"items": rows, "summary": svc.review_summary(target)}

    @router.post("/api/reviews/{id}/report")
    def report(id: str, data: Report, user=Depends(s.current_user)):
        s.require_verified(user)
        record = db.reviews.find_one({"_id": s.identifier(id), "status": "APPROVED"})
        if not record:
            raise HTTPException(404, "Avis introuvable")
        target = db.users.find_one({"_id": record["targetId"]})
        if target and target["role"] == "CANDIDATE":
            svc.candidate_detail(str(target["_id"]), user)
        db.reports.update_one(
            {"reviewId": record["_id"], "reporterId": user["_id"]},
            {
                "$setOnInsert": {
                    "reason": data.reason,
                    "state": "OPEN",
                    "createdAt": now(),
                }
            },
            upsert=True,
        )
        return {"ok": True}

    @router.post("/api/reviews/{id}/dispute")
    def dispute(id: str, data: Report, user=Depends(s.current_user)):
        record = db.reviews.find_one({"_id": s.identifier(id), "targetId": user["_id"]})
        if not record:
            raise HTTPException(404, "Avis introuvable")
        db.reviews.update_one(
            {"_id": record["_id"]},
            {"$set": {"status": "CONTESTED", "dispute": data.reason}},
        )
        loyalty.revoke(db, record["authorId"], "review:" + id, loyalty.REVIEW_POINTS)
        svc.audit(user, "review.dispute", id)
        return {"ok": True}

    @router.post("/api/admin/users/{id}/erase")
    def erase(id: str, data: Erasure, user=Depends(s.role_required("ADMIN"))):
        target = s.identifier(id)
        account = db.users.find_one(
            {"_id": target, "disabled": True, "deletionRequestedAt": {"$exists": True}}
        )
        if not account or account["role"] == "ADMIN":
            raise HTTPException(
                409, "Demande de fermeture préalable obligatoire pour ce compte"
            )
        if account.get("erasedAt"):
            return {"ok": True}
        # Pas de suppression de compte ou de collection : identifiant technique conservé,
        # informations personnelles et fichiers retirés après décision administrative.
        db.candidates.update_one(
            {"userId": target},
            {
                "$set": {
                    "name": "Compte supprimé",
                    "visibility": "PRIVATE",
                    "allowCV": False,
                    "allowContact": False,
                    "emailAlerts": False,
                    "hasCV": False,
                    "about": "",
                    "skills": [],
                    "education": "",
                    "professionalExperiences": [],
                    "experience": "",
                    "languages": "",
                    "phone": "",
                    "commune": "",
                    "mobileWilayas": [],
                },
                "$unset": {"cvData": "", "cvText": "", "cvFilename": ""},
            },
        )
        db.files.update_many({"userId": target}, {"$set": {"content": b""}})
        db.establishments.update_one(
            {"userId": target},
            {
                "$set": {
                    "name": "Établissement désactivé",
                    "approved": False,
                    "phone": "",
                    "address": "",
                    "registrationNumber": "",
                    "about": "",
                    "commune": "",
                }
            },
        )
        db.applications.update_many(
            {"$or": [{"candidateId": target}, {"recruiterId": target}]},
            {
                "$set": {
                    "message": "",
                    "consentToShare": False,
                    "consentRevokedAt": now(),
                }
            },
        )
        db.joboffers.update_many(
            {"recruiterId": target},
            {
                "$set": {
                    "status": "CLOSED",
                    "description": "Offre d’un compte désactivé",
                    "requiredSkills": "",
                    "title": "Offre clôturée",
                }
            },
        )
        db.reviews.update_many(
            {"$or": [{"authorId": target}, {"targetId": target}]},
            {
                "$set": {
                    "body": "Avis retiré après effacement du compte",
                    "status": "REJECTED",
                    "dispute": "",
                }
            },
        )
        db.reports.update_many(
            {"reporterId": target}, {"$set": {"reason": "Effacé", "state": "RESOLVED"}}
        )
        db.email_queue.update_many(
            {"userId": target},
            {"$set": {"state": "CANCELLED", "to": "", "body": "", "url": ""}},
        )
        db.mail_outbox.update_many(
            {"to": account["email"]}, {"$set": {"to": "", "body": "", "url": ""}}
        )
        for collection in ("sessions", "tokens"):
            db[collection].delete_many({"userId": target})
        db.diplomas.update_many({"userId": target}, {"$set": {"content": b""}})
        db.candidates.update_one(
            {"userId": target},
            {
                "$unset": {
                    k: ""
                    for k in (
                        "birthName",
                        "usageName",
                        "givenNames",
                        "gender",
                        "otherQualification",
                        "diplomaIds",
                    )
                }
            },
        )
        db.profile_drafts.delete_one({"_id": target})
        svc.audit(user, "account.erasure", target, reason=data.reason)
        db.users.update_one(
            {"_id": target},
            {
                "$set": {
                    "name": "Compte supprimé",
                    "email": "deleted-" + id + "@invalid.local",
                    "erasedAt": now(),
                },
                "$unset": {"passwordHash": "", "phone": "", "totpSecret": ""},
            },
        )
        return {
            "ok": True,
            "message": "Données personnelles effacées ; références techniques conservées",
        }

    @router.get("/api/admin/overview")
    def overview(user=Depends(s.role_required("ADMIN"))):
        return {
            "users": [
                {
                    **s.public_user(u),
                    "disabled": bool(u.get("disabled")),
                    "deletionRequested": bool(u.get("deletionRequestedAt")),
                    "erased": bool(u.get("erasedAt")),
                }
                for u in db.users.find().limit(300)
            ],
            "establishments": [encode(r) for r in db.establishments.find().limit(300)],
            "profiles": [encode(p) for p in db.candidates.find().limit(300)],
            "catalog": svc.catalog(True),
            "reviews": [
                encode(r) for r in db.reviews.find().sort("createdAt", -1).limit(300)
            ],
            "reports": [encode(r) for r in db.reports.find().limit(300)],
            "jobs": [svc.job_document(r) for r in db.joboffers.find().limit(300)],
            "emailQueue": {
                state: db.email_queue.count_documents({"state": state})
                for state in ("PENDING", "SENDING", "SENT", "FAILED")
            },
        }

    @router.patch("/api/admin/establishments/{id}")
    def approve(id: str, data: Approval, user=Depends(s.role_required("ADMIN"))):
        target = s.identifier(id)
        if not db.establishments.update_one(
            {"userId": target},
            {
                "$set": {
                    "approved": data.approved,
                    "validationStatus": "VALIDATED" if data.approved else "TO_VALIDATE",
                    "verifiedAt": now(),
                }
            },
        ).matched_count:
            raise HTTPException(404, "Établissement introuvable")
        if not data.approved:
            db.joboffers.update_many(
                {"recruiterId": target}, {"$set": {"status": "SUSPENDED"}}
            )
        loyalty.sync(db, db.users.find_one({"_id": target}))
        svc.audit(user, "establishment.approval", id, approved=data.approved)
        svc.send(
            target,
            "Vérification de votre établissement",
            "La vérification de votre établissement a été mise à jour.",
            "/settings",
            "approval:" + id + ":" + str(now().timestamp()),
        )
        return {"ok": True}

    @router.put("/api/admin/catalog/{id}")
    def save_catalog(id: str, data: CatalogRow, user=Depends(s.role_required("ADMIN"))):
        if id != data.id:
            raise HTTPException(422, "Identifiant incohérent")
        old = db.catalog.find_one({"id": id})
        if old and old["kind"] != data.kind:
            raise HTTPException(
                422, "Le type d’une entrée existante ne peut pas changer"
            )
        values = data.model_dump()
        for field, kind in [
            ("establishmentIds", "establishment"),
            ("professionIds", "profession"),
            ("requiredQualificationIds", "qualification"),
        ]:
            for ref in values[field]:
                svc.row(ref, kind)
        try:
            db.catalog.update_one(
                {"id": id},
                {
                    "$set": {
                        **values,
                        "normalizedLabel": normalized(data.label),
                        "updatedAt": now(),
                    }
                },
                upsert=True,
            )
        except DuplicateKeyError:
            raise HTTPException(409, "Libellé déjà présent dans cette catégorie")
        svc.audit(user, "catalog.update", id)
        return {"ok": True}

    @router.put("/api/admin/candidates/{id}/qualifications")
    def qualifications(
        id: str, data: QualificationVerification, user=Depends(s.role_required("ADMIN"))
    ):
        profile = db.candidates.find_one({"userId": s.identifier(id)})
        if not profile:
            raise HTTPException(404, "Profil introuvable")
        if not set(data.qualificationIds).issubset(
            set(profile.get("qualificationIds", []))
        ):
            raise HTTPException(
                422, "Seules les qualifications déclarées peuvent être vérifiées"
            )
        docs = list(
            db.diplomas.find(
                {
                    "_id": {
                        "$in": [s.identifier(x) for x in profile.get("diplomaIds", [])]
                    },
                    "userId": profile["userId"],
                    "content": {"$ne": b""},
                }
            )
        )
        if not docs or not set(data.qualificationIds).issubset(
            {q for d in docs for q in d["qualificationIds"]}
        ):
            raise HTTPException(422, "Justificatifs manquants pour cette vérification")
        updated = db.candidates.update_one(
            {
                "_id": profile["_id"],
                "diplomaIds": profile["diplomaIds"],
                "qualificationIds": profile["qualificationIds"],
            },
            {
                "$set": {
                    "verifiedQualificationIds": data.qualificationIds,
                    "profileValidated": bool(data.qualificationIds)
                    and set(data.qualificationIds) == set(profile["qualificationIds"]),
                }
            },
        )
        if not updated.matched_count:
            raise HTTPException(409, "Profil modifié. Actualisez les justificatifs.")
        svc.audit(
            user,
            "qualification.verification",
            id,
            qualificationIds=data.qualificationIds,
            evidence=data.evidence,
        )
        loyalty.sync(db, db.users.find_one({"_id": s.identifier(id)}))
        return {"ok": True}

    @router.patch("/api/admin/reviews/{id}")
    def moderate(id: str, data: Moderation, user=Depends(s.role_required("ADMIN"))):
        record = db.reviews.find_one({"_id": s.identifier(id)})
        if not record:
            raise HTTPException(404, "Avis introuvable")
        if user["_id"] in (record["authorId"], record["targetId"]):
            raise HTTPException(403, "Modération de sa propre relation interdite")
        db.reviews.update_one(
            {"_id": record["_id"]},
            {
                "$set": {
                    "status": data.status,
                    "moderationReason": data.reason,
                    "moderatedAt": now(),
                }
            },
        )
        db.reports.update_many(
            {"reviewId": record["_id"]}, {"$set": {"state": "RESOLVED"}}
        )
        if data.status == "APPROVED":
            loyalty.award(
                db,
                record["authorId"],
                "review:" + id,
                loyalty.REVIEW_POINTS,
                "Avis professionnel approuvé",
            )
        else:
            loyalty.revoke(
                db, record["authorId"], "review:" + id, loyalty.REVIEW_POINTS
            )
        svc.audit(user, "review.moderation", id, status=data.status, reason=data.reason)
        return {"ok": True}

    @router.post("/api/admin/emails/retry")
    def retry_emails(user=Depends(s.role_required("ADMIN"))):
        db.email_queue.update_many(
            {"state": "FAILED"},
            {"$set": {"state": "PENDING", "attempts": 0, "availableAt": now()}},
        )
        svc.audit(user, "email.retry", "queue")
        return {"ok": True}

    @router.get("/api/my/email-status")
    def email_status(user=Depends(s.current_user)):
        return {
            "items": [
                {
                    "subject": r["subject"],
                    "state": r["state"],
                    "createdAt": r["createdAt"].isoformat(),
                }
                for r in db.email_queue.find({"userId": user["_id"]})
                .sort("createdAt", -1)
                .limit(50)
            ]
        }

    @router.get("/api/statistics")
    def statistics():
        return {
            "visibleCandidates": db.candidates.count_documents(
                {"visibility": {"$in": ["VERIFIED", "ANONYMOUS"]}}
            ),
            "openJobs": db.joboffers.count_documents(
                {"status": "OPEN", "moderated": {"$ne": True}}
            ),
            "verifiedEstablishments": db.establishments.count_documents(
                {"approved": True}
            ),
        }

    app.include_router(router)
