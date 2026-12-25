"""File durable d'emails ; aucun CV ni coordonnées d'un tiers dans les notifications."""

import httpx
import os
import smtplib
import hashlib
from datetime import datetime, timezone, timedelta
from email.message import EmailMessage
from pymongo import ReturnDocument


def send_brevo(recipient, subject, body):
    """Ne jamais journaliser la réponse, le lien ou la clé."""
    try:
        response = httpx.post(
            "https://api.brevo.com/v3/smtp/email",
            headers={"api-key": os.environ["BREVO_API_KEY"]},
            json={
                "sender": {"email": os.environ["MAIL_FROM"]},
                "to": [{"email": recipient}],
                "subject": subject,
                "textContent": body,
            },
            timeout=10,
            follow_redirects=False,
        )
        if response.status_code == 201 and response.json().get("messageId"):
            return
    except (httpx.HTTPError, ValueError, KeyError, AttributeError):
        pass
    raise RuntimeError("Envoi email indisponible")


def now():
    return datetime.now(timezone.utc)


def enqueue(db, user, subject, body, url, key):
    if not user or user.get("disabled"):
        return
    digest = hashlib.sha256(key.encode()).hexdigest()
    db.email_queue.update_one(
        {"key": digest},
        {
            "$setOnInsert": {
                "userId": user["_id"],
                "to": user["email"],
                "subject": subject,
                "body": body,
                "url": url,
                "context": key.split(":"),
                "state": "PENDING",
                "attempts": 0,
                "availableAt": now(),
                "createdAt": now(),
            }
        },
        upsert=True,
    )


def flush(db, environment, limit=20):
    """Une réservation atomique et un bail assurent la reprise après interruption."""
    delivered = 0
    for _ in range(limit):
        current = now()
        message = db.email_queue.find_one_and_update(
            {
                "$or": [
                    {"state": "PENDING", "availableAt": {"$lte": current}},
                    {"state": "SENDING", "leaseUntil": {"$lt": current}},
                ]
            },
            {
                "$set": {
                    "state": "SENDING",
                    "leaseUntil": current + timedelta(minutes=2),
                },
                "$inc": {"attempts": 1},
            },
            sort=[("createdAt", 1)],
            return_document=ReturnDocument.AFTER,
        )
        if not message:
            break
        try:
            user = db.users.find_one({"_id": message["userId"]})
            context = message.get("context", [])
            alert_valid = True
            if context and context[0] == "alert":
                from bson import ObjectId

                profile = db.candidates.find_one(
                    {"userId": message["userId"], "emailAlerts": True}
                )
                job = db.joboffers.find_one(
                    {
                        "_id": ObjectId(context[-1]),
                        "status": "OPEN",
                        "moderated": {"$ne": True},
                    }
                )
                alert_valid = bool(profile and job)
            if not user or user.get("disabled") or not alert_valid:
                db.email_queue.update_one(
                    {"_id": message["_id"]}, {"$set": {"state": "CANCELLED"}}
                )
                continue
            if os.getenv("MAIL_MODE") == "local" and environment in (
                "test",
                "development",
            ):
                db.mail_outbox.update_one(
                    {"queueKey": message["key"]},
                    {
                        "$setOnInsert": {
                            **{k: message[k] for k in ("to", "subject", "body", "url")},
                            "createdAt": now(),
                        }
                    },
                    upsert=True,
                )
            elif os.getenv("MAIL_MODE") == "brevo":
                send_brevo(
                    message["to"],
                    message["subject"],
                    message["body"] + "\n\n" + message["url"],
                )
            else:
                if not os.getenv("SMTP_HOST"):
                    raise RuntimeError("SMTP manquant")
                mail = EmailMessage()
                mail["From"] = os.environ["SMTP_FROM"]
                mail["To"] = message["to"]
                mail["Subject"] = message["subject"]
                mail["Message-ID"] = "<" + message["key"] + "@medhire.local>"
                mail.set_content(message["body"] + "\n\n" + message["url"])
                with smtplib.SMTP(
                    os.environ["SMTP_HOST"],
                    int(os.getenv("SMTP_PORT", "587")),
                    timeout=10,
                ) as smtp:
                    smtp.starttls()
                    if os.getenv("SMTP_USER"):
                        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
                    smtp.send_message(mail)
            db.email_queue.update_one(
                {"_id": message["_id"]}, {"$set": {"state": "SENT", "sentAt": now()}}
            )
            delivered += 1
        except (OSError, smtplib.SMTPException, RuntimeError, KeyError):
            attempts = message["attempts"]
            db.email_queue.update_one(
                {"_id": message["_id"]},
                {
                    "$set": {
                        "state": "FAILED" if attempts >= 5 else "PENDING",
                        "availableAt": now() + timedelta(minutes=min(2**attempts, 60)),
                        "lastError": "Envoi indisponible — vérifier le service "
                        + ("Brevo" if os.getenv("MAIL_MODE") == "brevo" else "SMTP"),
                    }
                },
            )
    return delivered
