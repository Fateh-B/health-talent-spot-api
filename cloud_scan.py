"""Cloudmersive standard scan: one reservation, one request, no retries."""

import json
import os
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import HTTPException
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

ENDPOINT = "https://api.cloudmersive.com/virus/scan/file"


def enabled():
    provider = os.getenv("SCAN_PROVIDER", "legacy")
    if provider not in ("legacy", "cloudmersive"):
        raise RuntimeError("Fournisseur antivirus inconnu")
    return provider == "cloudmersive"


def settings():
    key = os.getenv("CLOUDMERSIVE_API_KEY", "").strip()
    limit = os.getenv("CLOUDMERSIVE_MONTHLY_LIMIT", "")
    if not key or not limit.isdecimal() or not 1 <= int(limit) <= 800:
        raise RuntimeError("Clé et budget Cloudmersive obligatoires (1 à 800)")
    if os.getenv("SCAN_URL") or os.getenv("CLAMAV_HOST"):
        raise RuntimeError("Sélectionnez un seul antivirus")
    return key, int(limit)


def reserve(counters, limit):
    # The unique _id makes an upsert past the cap fail, even across workers.
    now = datetime.now(timezone.utc)
    try:
        updated = counters.find_one_and_update(
            {"_id": f"cloudmersive:{now:%Y-%m}", "count": {"$lt": limit}},
            {
                "$inc": {"count": 1},
                "$setOnInsert": {"expiresAt": now + timedelta(days=95)},
            },
            upsert=True,
            projection={"count": 1},
            return_document=ReturnDocument.AFTER,
        )
        if (
            not updated
            or type(updated.get("count")) is not int
            or not 1 <= updated["count"] <= limit
        ):
            raise RuntimeError("Réservation non confirmée")
        return updated["count"]
    except DuplicateKeyError:
        raise HTTPException(429, "Quota d’analyses atteint. Dépôt suspendu.") from None


def unique_fields(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Réponse ambiguë")
    return dict(pairs)


def scan(content: bytes, counters, *, report=None):
    try:
        key, limit = settings()
        count = reserve(counters, limit)
        if report is not None:
            report["count"] = count
        # Keep the exact immutable bytes later stored. Never send the original name.
        with httpx.Client(
            timeout=12, follow_redirects=False, trust_env=False
        ) as client:
            with client.stream(
                "POST",
                ENDPOINT,
                headers={"Apikey": key, "Accept-Encoding": "identity"},
                files={"inputFile": ("document.pdf", content, "application/pdf")},
            ) as response:
                if report is not None:
                    report["http"] = response.status_code
                if (
                    response.status_code != 200
                    or response.headers.get("content-type", "")
                    .split(";")[0]
                    .strip()
                    .lower()
                    != "application/json"
                    or response.headers.get("content-encoding", "identity")
                    != "identity"
                ):
                    raise ValueError
                body = bytearray()
                for chunk in response.iter_raw():
                    if len(body) + len(chunk) > 16384:
                        raise ValueError
                    body.extend(chunk)
                result = json.loads(body, object_pairs_hook=unique_fields)
    except (httpx.HTTPError, PyMongoError, RuntimeError, ValueError, RecursionError):
        raise HTTPException(503, "Analyse indisponible. Document refusé.") from None
    if not isinstance(result, dict) or set(result) != {"CleanResult", "FoundViruses"}:
        raise HTTPException(503, "Résultat antivirus incertain. Document refusé.")
    # VirusScanResult allows a null list. Never treat a missing key as null.
    found = result["FoundViruses"]
    if result["CleanResult"] is not True or (found is not None and found != []):
        if (
            report is not None
            and result["CleanResult"] is False
            and isinstance(found, list)
            and found
        ):
            report["verdict"] = "detected"
        raise HTTPException(422, "Document refusé par le contrôle antivirus.")
    if report is not None:
        report["verdict"] = "clean"
        report["found"] = "null" if found is None else "empty"
