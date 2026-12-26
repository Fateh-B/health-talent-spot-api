"""Private PDF storage. No network scans inside database transactions."""

from contextlib import contextmanager
import os
import re
from threading import RLock

from fastapi import HTTPException
from pymongo.errors import PyMongoError
from pymongo.write_concern import WriteConcern

MIB = 1024 * 1024
_LOCAL = RLock()


def pilot(user):
    """IDs are an operator-maintained list of explicitly selected test accounts."""
    raw = os.getenv("STAGING_UPLOAD_ALLOWED_USER_IDS", "")
    ids = raw.split(",")
    return (
        os.getenv("STAGING_DISABLE_UPLOADS") == "false"
        and os.getenv("STAGING_UPLOAD_PILOT") == "true"
        and os.getenv("SCAN_PROVIDER") == "cloudmersive"
        and 1 <= len(ids) <= 10
        and len(set(ids)) == len(ids)
        and all(re.fullmatch("[0-9a-f]{24}", value) for value in ids)
        and user.get("role") == "CANDIDATE"
        and user.get("emailVerified") is True
        and not user.get("disabled")
        and str(user["_id"]) in ids
    )


@contextmanager
def write(db, owner, *, allocating=False):
    """Serialize conflicting commits. No standalone fallback on hosted databases."""
    try:
        if (
            db.name.startswith(("medhire_v3_test_", "medhire_v3_dev"))
            and db.client.topology_description.topology_type_name == "Single"
        ):
            # The local standalone test/dev database has only one API process.
            with _LOCAL:
                yield None
            return
        with (
            db.client.start_session() as session,
            session.start_transaction(write_concern=WriteConcern("majority")),
        ):
            if allocating:
                db.document_limits.update_one(
                    {"_id": "total"},
                    {"$inc": {"revision": 1}},
                    upsert=True,
                    session=session,
                )
            active = db.users.update_one(
                {"_id": owner, "disabled": {"$ne": True}},
                {"$inc": {"documentRevision": 1}},
                session=session,
            )
            if active.matched_count != 1:
                raise HTTPException(403, "Compte indisponible")
            yield session
    except PyMongoError:
        raise HTTPException(
            503, "Stockage indisponible ou opération concurrente. Actualisez la page."
        ) from None


def check_capacity(db, owner, size, diploma, staging, session=None):
    """Compute actual binary sizes, including pre-pilot files, on the server."""
    limits = []
    for key, default in [("UPLOAD_USER_MIB", 8), ("STAGING_UPLOAD_TOTAL_MIB", 100)]:
        raw = os.getenv(key, str(default))
        if not re.fullmatch(r"[1-9][0-9]{0,2}", raw) or int(raw) > default:
            raise HTTPException(503, "Configuration du stockage invalide")
        limits.append(int(raw) * MIB)
    personal, total = limits
    if diploma:
        account = db.users.find_one(
            {"_id": owner}, {"diplomaCount": 1}, session=session
        )
        if (
            not account
            or account.get("diplomaCount", 0) >= 20
            or db.diplomas.count_documents({"userId": owner}, session=session) >= 20
        ):
            raise HTTPException(409, "Limite de 20 justificatifs atteinte.")
    used = own = size
    for collection in (db.files, db.diplomas):
        match = {} if staging else {"userId": owner}
        if not diploma and collection.name == "files":
            # A replacement supersedes precisely this owner's existing CV.
            if not staging:
                continue
            match = {"userId": {"$ne": owner}}
        for row in collection.aggregate(
            [
                {"$match": match},
                {
                    "$group": {
                        "_id": {"$eq": ["$userId", owner]},
                        "bytes": {"$sum": {"$binarySize": "$content"}},
                    }
                },
            ],
            session=session,
        ):
            used += row["bytes"]
            if row["_id"]:
                own += row["bytes"]
    if own > personal or (staging and used > total):
        raise HTTPException(
            413,
            "Espace PDF insuffisant. Supprimez un document ou contactez l’administration.",
        )


def remove_diploma(db, owner, oid):
    with write(db, owner) as session:
        query = {"userId": owner, "_id": oid}
        if not db.diplomas.find_one(query, {"_id": 1}, session=session):
            raise HTTPException(404, "Justificatif introuvable")
        # Older profiles may store uppercase ObjectId strings.
        ref = re.compile("^" + str(oid) + "$", re.IGNORECASE)
        profile = db.candidates.update_one(
            {"userId": owner, "diplomaIds": ref},
            {
                "$pull": {"diplomaIds": ref},
                "$set": {"profileValidated": False, "verifiedQualificationIds": []},
            },
            session=session,
        )
        db.profile_drafts.update_one(
            {"_id": owner, "data.diplomaIds": ref},
            {"$pull": {"data.diplomaIds": ref}},
            session=session,
        )
        remaining = db.diplomas.count_documents({"userId": owner}, session=session) - 1
        db.users.update_one(
            {"_id": owner}, {"$set": {"diplomaCount": remaining}}, session=session
        )
        db.diplomas.delete_one(query, session=session)
        return bool(profile.matched_count)


def check_references(db, owner, values, session):
    from bson import ObjectId

    refs = values.get("diplomaIds", [])
    if not refs:
        return
    if not all(ObjectId.is_valid(ref) for ref in refs):
        raise HTTPException(422, "Justificatif invalide")
    ids = [ObjectId(ref) for ref in refs]
    if db.diplomas.count_documents(
        {"_id": {"$in": ids}, "userId": owner, "content": {"$ne": b""}}, session=session
    ) != len(set(ids)):
        raise HTTPException(422, "Justificatif supprimé ou indisponible")
    values["diplomaIds"] = [str(oid) for oid in ids]
