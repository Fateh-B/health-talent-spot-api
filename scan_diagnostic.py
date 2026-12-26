"""One-shot startup check. No route, file storage, or automatic rearm."""

import json
import logging
import os
from datetime import datetime, timezone
from io import BytesIO

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError
from pymongo.write_concern import WriteConcern

import cloud_scan

RUN_ID = "cloudmersive-staging-once-v1"
STAGING_DB = "medhire_v3_staging"
log = logging.getLogger("medhire.diagnostic")


def _blank_pdf():
    from pypdf import PdfWriter

    with BytesIO() as buffer:
        writer = PdfWriter()
        writer.add_blank_page(width=595, height=842)
        writer.write(buffer)
        return buffer.getvalue()


def run_once(db):
    if os.getenv("CLOUDMERSIVE_DIAGNOSTIC_ONCE") != "true":
        return
    if (
        os.getenv("APP_ENV") != "staging"
        or os.getenv("STAGING_DISABLE_UPLOADS") != "true"
        or os.getenv("SCAN_PROVIDER") != "cloudmersive"
        or db.name != STAGING_DB
    ):
        log.warning("MEDHIRE_AV_ONCE blocked")
        return

    # Never release the reservation, even on timeout, crash or ambiguous write.
    try:
        wc = WriteConcern(w="majority", wtimeout=5000)
        runs = db.get_collection("internal_diagnostics", write_concern=wc)
        receipt = runs.insert_one(
            {
                "_id": RUN_ID,
                "startedAt": datetime.now(timezone.utc),
                "status": "reserved",
            }
        )
        if not receipt.acknowledged:
            raise RuntimeError
    except DuplicateKeyError:
        log.warning("MEDHIRE_AV_ONCE already_reserved")
        return
    except Exception:
        log.warning("MEDHIRE_AV_ONCE reservation_unconfirmed")
        return

    report = {"status": "failed", "http": None, "count": None, "verdict": "unknown"}
    try:
        counters = db.get_collection("rate_limits", write_concern=wc)
        cloud_scan.scan(_blank_pdf(), counters, report=report)
        report["status"] = "accepted"
    except HTTPException as error:
        report["status"] = {429: "quota_exhausted", 422: "rejected"}.get(
            error.status_code, "unavailable"
        )
    except Exception:
        # Never log exception strings, raw provider data or request headers.
        pass
    log.warning("MEDHIRE_AV_ONCE %s", json.dumps(report, sort_keys=True))
    try:
        runs.update_one({"_id": RUN_ID}, {"$set": report})
    except Exception:
        log.warning("MEDHIRE_AV_ONCE result_write_failed")
