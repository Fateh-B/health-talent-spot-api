"""Récompenses vérifiables et quotas atomiques ; aucun point pour un clic de partage."""

import os
import secrets
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException
from pymongo import ReturnDocument

FREE_JOBS = 2
JOB_COST = int(os.getenv("PREMIUM_JOB_POINTS", "100"))
if JOB_COST < 1:
    raise RuntimeError("Le seuil de points doit être strictement positif")
PROFILE_POINTS = 25
REFERRAL_POINTS = 50
REVIEW_POINTS = 10


def account(db, user_id):
    if not db.loyalty.find_one({"_id": user_id}):
        jobs = list(
            db.joboffers.find({"recruiterId": user_id, "status": {"$ne": "DRAFT"}})
        )
        years = {}
        for job in jobs:
            stamp = job.get("publishedAt") or job.get("createdAt")
            if stamp:
                year = str(stamp.year)
                years[year] = years.get(year, 0) + 1
        db.loyalty.update_one(
            {"_id": user_id},
            {
                "$setOnInsert": {
                    "balance": 0,
                    "keys": [],
                    "history": [],
                    "publishedJobs": [str(j["_id"]) for j in jobs],
                    "years": years,
                }
            },
            upsert=True,
        )
    return db.loyalty.find_one({"_id": user_id})


def award(db, user_id, key, amount, label):
    account(db, user_id)
    db.loyalty.update_one(
        {"_id": user_id, "keys": {"$ne": key}},
        {
            "$inc": {"balance": amount},
            "$addToSet": {"keys": key},
            "$push": {
                "history": {
                    "key": key,
                    "points": amount,
                    "label": label,
                    "at": datetime.now(timezone.utc),
                }
            },
        },
    )


def sync(db, user):
    account(db, user["_id"])
    profile = (
        db.candidates.find_one({"userId": user["_id"]})
        if user["role"] == "CANDIDATE"
        else db.establishments.find_one({"userId": user["_id"]})
    )
    complete = bool(
        profile
        and all(
            profile.get(k)
            for k in (
                [
                    "name",
                    "professionId",
                    "location",
                    "phone",
                    "about",
                    "education",
                    "skills",
                    "contracts",
                    "establishmentIds",
                    "availableFrom",
                    "salaryExpectation",
                ]
                if user["role"] == "CANDIDATE"
                else [
                    "name",
                    "establishmentId",
                    "location",
                    "commune",
                    "phone",
                    "address",
                    "registrationNumber",
                    "about",
                ]
            )
        )
    )
    if complete and user["role"] == "CANDIDATE":
        from v3_models import Profile

        try:
            Profile.model_validate(
                {k: v for k, v in profile.items() if k in Profile.model_fields}
            )
        except ValueError:
            complete = False
    if complete and user.get("emailVerified"):
        award(
            db,
            user["_id"],
            "profile-complete",
            PROFILE_POINTS,
            "Profil complet et email vérifié",
        )
    validated = profile and (
        profile.get("approved")
        if user["role"] == "RECRUITER"
        else profile.get("profileValidated")
    )
    if validated and complete and user.get("emailVerified") and user.get("invitedBy"):
        sponsor = db.users.find_one(
            {"_id": user["invitedBy"], "disabled": {"$ne": True}, "emailVerified": True}
        )
        if sponsor:
            # Plafond de 20 filleuls par année pour limiter les fermes de comptes.
            year = str(datetime.now(timezone.utc).year)
            key = "referral:" + str(user["_id"])
            acc = account(db, sponsor["_id"])
            if key not in acc["keys"]:
                db.loyalty.update_one(
                    {
                        "_id": sponsor["_id"],
                        "keys": {"$ne": key},
                        "$expr": {"$lt": [{"$ifNull": ["$referrals." + year, 0]}, 20]},
                    },
                    {
                        "$inc": {"balance": REFERRAL_POINTS, "referrals." + year: 1},
                        "$addToSet": {"keys": key},
                        "$push": {
                            "history": {
                                "key": key,
                                "points": REFERRAL_POINTS,
                                "label": "Filleul professionnel validé",
                                "at": datetime.now(timezone.utc),
                            }
                        },
                    },
                )


def reserve_publication(db, user, job_id):
    acc = account(db, user["_id"])
    key = str(job_id)
    if key in acc["publishedJobs"]:
        return
    year = str(datetime.now(timezone.utc).year)
    field = "years." + year
    count = {"$ifNull": ["$" + field, 0]}
    paid = {"$gte": [count, FREE_JOBS]}
    result = db.loyalty.find_one_and_update(
        {
            "_id": user["_id"],
            "publishedJobs": {"$ne": key},
            "$expr": {
                "$or": [{"$lt": [count, FREE_JOBS]}, {"$gte": ["$balance", JOB_COST]}]
            },
        },
        [
            {
                "$set": {
                    field: {"$add": [count, 1]},
                    "balance": {
                        "$subtract": ["$balance", {"$cond": [paid, JOB_COST, 0]}]
                    },
                    "publishedJobs": {"$concatArrays": ["$publishedJobs", [key]]},
                    "history": {
                        "$concatArrays": [
                            "$history",
                            [
                                {
                                    "key": "publication:" + key,
                                    "label": "Publication d’une offre",
                                    "points": {"$cond": [paid, -JOB_COST, 0]},
                                    "at": datetime.now(timezone.utc),
                                }
                            ],
                        ]
                    },
                }
            }
        ],
        return_document=ReturnDocument.AFTER,
    )
    if not result and key not in account(db, user["_id"])["publishedJobs"]:
        raise HTTPException(
            409,
            f"Vos {FREE_JOBS} annonces gratuites de cette année sont utilisées. Une annonce supplémentaire nécessite {JOB_COST} points. Les brouillons restent gratuits.",
        )


def dashboard(db, user):
    sync(db, user)
    if user.get("emailVerified"):
        for child in db.users.find(
            {"invitedBy": user["_id"], "disabled": {"$ne": True}}
        ).limit(1000):
            sync(db, child)
    acc = account(db, user["_id"])
    if not user.get("referralCode"):
        code = secrets.token_urlsafe(12)
        db.users.update_one(
            {"_id": user["_id"], "referralCode": {"$exists": False}},
            {"$set": {"referralCode": code}},
        )
        user = db.users.find_one({"_id": user["_id"]})
    year = str(datetime.now(timezone.utc).year)
    return {
        "premiumUntil": acc.get("premiumUntil").isoformat()
        if acc.get("premiumUntil")
        else None,
        "balance": acc["balance"],
        "freeRemaining": max(0, FREE_JOBS - acc["years"].get(year, 0)),
        "year": year,
        "extraJobCost": JOB_COST,
        "referralCode": user["referralCode"],
        "history": [
            {"label": r["label"], "points": r["points"], "at": r["at"].isoformat()}
            for r in acc["history"][-50:]
        ][::-1],
        "policy": "25 points pour un profil complet et un email vérifié ; 50 par filleul professionnel validé (20/an) ; 10 par avis approuvé, quelle que soit sa note. Aucun point pour un clic ou une simple copie de lien.",
    }


def revoke(db, user_id, key, amount):
    account(db, user_id)
    db.loyalty.update_one(
        {"_id": user_id, "keys": key},
        {
            "$inc": {"balance": -amount},
            "$pull": {"keys": key},
            "$push": {
                "history": {
                    "key": "revoke:" + key,
                    "points": -amount,
                    "label": "Avis retiré de la publication",
                    "at": datetime.now(timezone.utc),
                }
            },
        },
    )


def activate_premium(db, user):
    if user["role"] != "CANDIDATE":
        raise HTTPException(403, "Avantage réservé au candidat")
    account(db, user["_id"])
    now = datetime.now(timezone.utc)
    existing = db.loyalty.find_one({"_id": user["_id"], "premiumUntil": {"$gt": now}})
    if existing:
        raise HTTPException(409, "Votre CV Premium est déjà actif")
    result = db.loyalty.find_one_and_update(
        {
            "_id": user["_id"],
            "balance": {"$gte": JOB_COST},
            "$or": [
                {"premiumUntil": {"$exists": False}},
                {"premiumUntil": {"$lte": now}},
            ],
        },
        {
            "$inc": {"balance": -JOB_COST},
            "$set": {"premiumUntil": now + timedelta(days=30)},
            "$push": {
                "history": {
                    "label": "CV Premium pour 30 jours",
                    "points": -JOB_COST,
                    "at": now,
                }
            },
        },
        return_document=ReturnDocument.AFTER,
    )
    if not result:
        raise HTTPException(409, "Points insuffisants pour le CV Premium")
    return {"ok": True, "premiumUntil": result["premiumUntil"].isoformat()}
