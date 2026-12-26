"""MedHire V3 — recrutement santé, permissions et données de développement isolées."""

import os
import asyncio
import logging
from contextlib import suppress
from types import SimpleNamespace
from medhire_v3 import MedHireService, register_routes
from email_delivery import flush, send_brevo
import httpx
from cv_pdf import generate
import cloud_scan
import document_store as store
from threading import BoundedSemaphore
from v3_models import professional_text, Profile
import loyalty
import re
import hmac
import base64
import hashlib
import secrets
import json
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Literal
from contextlib import asynccontextmanager
from bson import ObjectId
from fastapi import (
    FastAPI,
    HTTPException,
    Depends,
    Request,
    Response,
    UploadFile,
    File,
    Form,
)
from fastapi.middleware.cors import CORSMiddleware
from pymongo import MongoClient, ASCENDING
from pymongo.errors import DuplicateKeyError
from pydantic import BaseModel, Field, ConfigDict, field_validator
from dotenv import load_dotenv

load_dotenv()


@asynccontextmanager
async def lifespan(app):
    ensure_indexes()
    if ENVIRONMENT == "staging" and uploads_disabled():
        from scan_diagnostic import run_once

        await asyncio.to_thread(run_once, db)

    async def mail_worker():
        while True:
            try:
                await asyncio.to_thread(flush, db, ENVIRONMENT)
            except Exception:
                logging.getLogger("medhire.email").warning(
                    "File email temporairement indisponible"
                )
            await asyncio.sleep(3)

    task = (
        asyncio.create_task(mail_worker())
        if ENVIRONMENT != "test" and os.getenv("EMAIL_WORKER_ENABLED", "true") == "true"
        else None
    )
    try:
        yield
    finally:
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


app = FastAPI(title="MedHire V3 API", version="3.0.0", lifespan=lifespan)
ALLOWED_ORIGINS = [
    x.strip().rstrip("/")
    for x in os.getenv("FRONTEND_ORIGINS", "http://127.0.0.1:3000").split(",")
    if x.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    expose_headers=["X-Uploads-Disabled", "X-Original-CV"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)
DB_NAME = os.getenv("MONGODB_DB", "medhire_v3_dev")
ENVIRONMENT = os.getenv("APP_ENV", "development")
if ENVIRONMENT not in ("test", "development", "staging", "production"):
    raise RuntimeError("APP_ENV invalide")
if ENVIRONMENT in ("staging", "production") and (
    not os.getenv("MONGODB_URI") or not os.getenv("MONGODB_DB")
):
    raise RuntimeError("MongoDB doit être configuré explicitement hors développement")
expected_prefix = {
    "test": "medhire_v3_test",
    "development": "medhire_v3_dev",
    "staging": "medhire_v3_staging",
    "production": "medhire_v3_prod",
}[ENVIRONMENT]
if not DB_NAME.startswith(expected_prefix):
    raise RuntimeError("V3 exige une base dédiée avec le préfixe " + expected_prefix)
db = MongoClient(
    os.environ.get("MONGODB_URI", "mongodb://127.0.0.1:27019"),
    serverSelectionTimeoutMS=5000,
)[DB_NAME]
ROLES = ("CANDIDATE", "RECRUITER")
COOKIE = "medhire_v3_session"


# Ne jamais générer une clé éphémère en prod : provoquer explicitement une erreur si absente.
def secret_key():
    secret = os.getenv("SESSION_SECRET", "")
    if len(secret) < 32 or secret.startswith(("REPLACE_", "CHANGE_ME")):
        raise HTTPException(
            503, "Configuration SESSION_SECRET manquante (32 caractères minimum)"
        )
    return secret.encode()


def uploads_disabled(user=None):
    if ENVIRONMENT != "staging":
        return False
    if user is not None:
        return not store.pilot(user)
    return os.getenv("STAGING_DISABLE_UPLOADS") == "true"


def require_deposit(user):
    if uploads_disabled(user):
        raise HTTPException(403, UPLOAD_REFUSAL)
    require_verified(user)


UPLOAD_REFUSAL = "Dépôt de fichiers désactivé en préproduction."


def validate_runtime():
    secret_key()
    flag = os.getenv("STAGING_DISABLE_UPLOADS", "false")
    if flag not in ("true", "false") or (flag == "true" and ENVIRONMENT != "staging"):
        raise RuntimeError("STAGING_DISABLE_UPLOADS=true est réservé au staging")
    if ENVIRONMENT in ("staging", "production"):
        if os.getenv("COOKIE_SECURE") != "true" or os.getenv(
            "COOKIE_SAMESITE", "lax"
        ) not in ("lax", "strict", "none"):
            raise RuntimeError("Cookies sécurisés obligatoires")
        required = {
            "smtp": ("SMTP_HOST", "SMTP_FROM"),
            "brevo": ("BREVO_API_KEY", "MAIL_FROM"),
        }.get(os.getenv("MAIL_MODE"))
        if not required or not all(os.getenv(key, "").strip() for key in required):
            raise RuntimeError("Configurer le service email transactionnel")
        if not ALLOWED_ORIGINS or any(
            not x.startswith("https://") for x in ALLOWED_ORIGINS
        ):
            raise RuntimeError("Origines HTTPS explicites obligatoires")
        if not os.getenv("PUBLIC_FRONTEND_URL", "").startswith("https://"):
            raise RuntimeError("URL publique HTTPS obligatoire")
        if uploads_disabled():
            return
        if cloud_scan.enabled():
            cloud_scan.settings()
            return
        if os.getenv("SCAN_URL"):
            url = httpx.URL(os.environ["SCAN_URL"])
            if (
                url.scheme != "https"
                or not url.host
                or url.userinfo
                or url.query
                or url.fragment
                or not os.getenv("SCAN_TOKEN", "").strip()
            ):
                raise RuntimeError("Antivirus HTTPS authentifié obligatoire")
        elif not os.getenv("CLAMAV_HOST"):
            raise RuntimeError("Configurer un antivirus")


def utcnow():
    return datetime.now(timezone.utc)


def identifier(value: str):
    if not ObjectId.is_valid(value):
        raise HTTPException(404, "Ressource introuvable")
    return ObjectId(value)


def normalized_email(email: str):
    value = email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value) or len(value) > 254:
        raise HTTPException(422, "Adresse email invalide")
    return value


def verify_password(password: str, stored: str):
    """Accepte les mots de passe v2 et les anciens hash PBKDF2 de l'API initiale."""
    try:
        if stored.startswith(("v2$", "v3$")):
            version, salt, digest = stored.split("$")
            actual = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode(),
                bytes.fromhex(salt),
                600000 if version == "v3" else 310000,
            )
        else:
            salt, digest = stored.split(":")
            # Le code original utilisait les caractères ASCII hexadécimaux
            # du sel, pas les octets résultant de bytes.fromhex().
            actual = hashlib.pbkdf2_hmac(
                "sha256", password.encode(), salt.encode(), 100000
            )
        return hmac.compare_digest(actual, bytes.fromhex(digest))
    except (ValueError, TypeError, AttributeError):
        return False


def password_hash(password: str):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000)
    return "v3$" + salt.hex() + "$" + digest.hex()


def signed_session(user):
    payload = {
        "sub": str(user["_id"]),
        "exp": int((utcnow() + timedelta(days=7)).timestamp()),
        "csrf": secrets.token_urlsafe(24),
        "sid": secrets.token_urlsafe(32),
        "version": user.get("sessionVersion", 0),
    }
    db.sessions.insert_one(
        {
            "sid": payload["sid"],
            "userId": user["_id"],
            "expiresAt": utcnow() + timedelta(days=7),
        }
    )
    body = (
        base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode())
        .decode()
        .rstrip("=")
    )
    sig = hmac.new(secret_key(), body.encode(), hashlib.sha256).hexdigest()
    return body + "." + sig, payload["csrf"]


def session_payload(request: Request):
    token = request.cookies.get(COOKIE, "")
    try:
        body, signature = token.split(".")
        expected = hmac.new(secret_key(), body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("Bad signature")
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if payload["exp"] <= int(utcnow().timestamp()):
            raise ValueError("Expired")
        if not db.sessions.find_one({"sid": payload["sid"]}):
            raise ValueError("Revoked")
        return payload
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(401, "Connexion requise")


def current_user(request: Request):
    payload = session_payload(request)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin", "").rstrip("/")
        # Origin obligatoire pour les modifications depuis un navigateur.
        if origin not in ALLOWED_ORIGINS or not hmac.compare_digest(
            request.headers.get("x-csrf-token", ""), payload["csrf"]
        ):
            raise HTTPException(403, "Contrôle CSRF invalide")
    user = db.users.find_one({"_id": identifier(payload["sub"])})
    if (
        not user
        or user.get("role") not in (*ROLES, "ADMIN")
        or user.get("disabled")
        or payload.get("version") != user.get("sessionVersion", 0)
    ):
        raise HTTPException(401, "Compte indisponible")
    return user


def role_required(role):
    def check(user=Depends(current_user)):
        if user["role"] != role:
            raise HTTPException(403, "Accès interdit pour ce compte")
        return user

    return check


def public_user(u):
    return {
        "id": str(u["_id"]),
        "email": u["email"],
        "name": u.get("name") or "",
        "role": u["role"],
        "phone": u.get("phone") or "",
        "emailVerified": bool(u.get("emailVerified")),
        "emailValidationStatus": "VALIDATED"
        if u.get("emailVerified")
        else u.get("emailValidationStatus", "TO_VALIDATE"),
    }


def serialize(job):
    result = dict(job)
    result["id"] = str(result.pop("_id"))
    for key in (
        "recruiterId",
        "candidateId",
        "jobId",
        "userId",
        "applicationId",
        "recipientId",
    ):
        if isinstance(result.get(key), ObjectId):
            result[key] = str(result[key])
    for key, value in list(result.items()):
        if isinstance(value, datetime):
            result[key] = value.isoformat()
    return result


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("location", check_fields=False)
    @classmethod
    def algerian_wilaya(cls, value):
        from locations import WILAYAS

        if value is None:
            return value

        def norm(text):
            return "".join(
                c
                for c in unicodedata.normalize(
                    "NFD", text.replace("_", " ").replace("’", "'")
                )
                if not unicodedata.combining(c)
            ).lower()

        choices = {norm(w): w for w in WILAYAS}
        if norm(value.strip()) not in choices:
            raise ValueError("Choisissez une wilaya algérienne")
        return choices[norm(value.strip())]

    @field_validator("name", "phone", check_fields=False)
    @classmethod
    def nonempty_name(cls, value):
        if value is not None and len(value.strip()) < 2:
            raise ValueError("Nom trop court")
        return professional_text(value.strip()) if value else value


class Signup(StrictModel):
    email: str
    password: str = Field(min_length=10, max_length=128)
    role: Literal["CANDIDATE", "RECRUITER"]
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=8, max_length=30)
    referralCode: str = Field(default="", pattern=r"^[A-Za-z0-9_-]{0,40}$")


class Login(StrictModel):
    email: str
    password: str = Field(min_length=1, max_length=128)
    otp: str = Field(default="", max_length=6)
    role: Literal["CANDIDATE", "RECRUITER", "ADMIN"]


def ensure_indexes():
    validate_runtime()
    db.files.create_index("userId", unique=True)
    db.diplomas.create_index("userId")
    db.sessions.create_index("expiresAt", expireAfterSeconds=0)
    db.tokens.create_index("expiresAt", expireAfterSeconds=0)
    db.rate_limits.create_index("expiresAt", expireAfterSeconds=0)
    db.notifications.create_index([("recipientId", 1), ("createdAt", -1)])
    db.users.create_index([("email", ASCENDING)], unique=True)
    db.applications.create_index(
        [("candidateId", ASCENDING), ("jobId", ASCENDING)], unique=True
    )
    db.joboffers.create_index([("recruiterId", ASCENDING), ("status", ASCENDING)])
    db.candidates.create_index([("userId", ASCENDING)])
    db.saved_jobs.create_index(
        [("candidateId", ASCENDING), ("jobId", ASCENDING)], unique=True
    )
    v3_service.setup()


def write_cookie(response: Response, token: str, csrf: str):
    response.set_cookie(
        COOKIE,
        token,
        max_age=604800,
        httponly=True,
        secure=os.getenv("COOKIE_SECURE", "true").lower() == "true",
        samesite=os.getenv("COOKIE_SAMESITE", "lax"),
        path="/",
    )
    # Le CSRF est renvoyé explicitement et reste en mémoire côté front.
    return csrf


@app.post("/api/auth/signup", status_code=201)
def signup(data: Signup, response: Response, request: Request):
    throttle(request, "signup", 10)
    email = normalized_email(data.email)
    if db.users.find_one({"email": email}):
        raise HTTPException(409, "Adresse email déjà utilisée")
    document = {
        "email": email,
        "passwordHash": password_hash(data.password),
        "role": data.role,
        "name": data.name.strip(),
        "phone": data.phone,
        "createdAt": utcnow(),
    }
    if data.referralCode:
        sponsor = db.users.find_one(
            {"referralCode": data.referralCode, "disabled": {"$ne": True}}
        )
        if sponsor:
            document["invitedBy"] = sponsor["_id"]
    document["emailValidationStatus"] = "IN_REVIEW"
    try:
        document["_id"] = db.users.insert_one(document).inserted_id
    except DuplicateKeyError:
        raise HTTPException(409, "Adresse email déjà utilisée")
    issue_email_token(document, "verify")
    token, csrf = signed_session(document)
    write_cookie(response, token, csrf)
    return {"user": public_user(document), "csrfToken": csrf}


@app.post("/api/auth/login")
def login(data: Login, response: Response, request: Request):
    throttle(request, "login", 20)
    user = db.users.find_one({"email": normalized_email(data.email)})
    if (
        not user
        or not verify_password(data.password, user.get("passwordHash", ""))
        or user["role"] != data.role
        or user.get("disabled")
    ):
        raise HTTPException(401, "Identifiants incorrects")
    if user["role"] == "ADMIN":
        import pyotp

        if not user.get("totpSecret") or not pyotp.TOTP(user["totpSecret"]).verify(
            data.otp, valid_window=0
        ):
            raise HTTPException(401, "Code de sécurité incorrect")
        step = int(utcnow().timestamp()) // 30
        if not db.users.update_one(
            {"_id": user["_id"], "lastTotpStep": {"$ne": step}},
            {"$set": {"lastTotpStep": step}},
        ).modified_count:
            raise HTTPException(401, "Code déjà utilisé")
    token, csrf = signed_session(user)
    write_cookie(response, token, csrf)
    return {"user": public_user(user), "csrfToken": csrf}


@app.get("/api/auth/me")
def me(request: Request, user=Depends(current_user)):
    return {"user": public_user(user), "csrfToken": session_payload(request)["csrf"]}


@app.post("/api/auth/logout")
def logout(response: Response, request: Request, user=Depends(current_user)):
    db.sessions.delete_one({"sid": session_payload(request)["sid"]})
    response.delete_cookie(
        COOKIE,
        path="/",
        secure=os.getenv("COOKIE_SECURE", "true").lower() == "true",
        samesite=os.getenv("COOKIE_SAMESITE", "lax"),
    )
    return {"ok": True}


@app.get("/health")
def health():
    db.command("ping")
    return {"status": "ok"}


# Les limites sont partagées entre les processus via MongoDB (aucune adresse IP en clair).
def throttle(request, action, limit, *, identity=None):
    fingerprint = hashlib.sha256(
        (identity or (request.client.host if request.client else "unknown")).encode()
    ).hexdigest()
    bucket = int(utcnow().timestamp()) // 900
    key = f"{action}:{fingerprint}:{bucket}"
    item = db.rate_limits.find_one_and_update(
        {"_id": key},
        {
            "$inc": {"count": 1},
            "$setOnInsert": {"expiresAt": utcnow() + timedelta(minutes=30)},
        },
        upsert=True,
        return_document=True,
    )
    if item["count"] > limit:
        raise HTTPException(
            429,
            "Trop de tentatives. Réessayez dans 15 minutes.",
            headers={"Retry-After": "900"},
        )


def require_verified(user):
    if not user.get("emailVerified"):
        raise HTTPException(
            403, "Vérifiez votre adresse email dans les paramètres du compte"
        )


def notify(recipient, title, body):
    db.notifications.insert_one(
        {
            "recipientId": recipient,
            "title": title,
            "body": body,
            "read": False,
            "createdAt": utcnow(),
        }
    )


def issue_email_token(user, purpose):
    import smtplib
    from email.message import EmailMessage
    from urllib.parse import urlencode

    raw = secrets.token_urlsafe(40)
    digest = hashlib.sha256(raw.encode()).hexdigest()
    url = (
        os.getenv("PUBLIC_FRONTEND_URL", "http://localhost:8080").rstrip("/")
        + "/account-action?"
        + urlencode({"purpose": purpose, "token": raw})
    )
    record = {
        "digest": digest,
        "userId": user["_id"],
        "purpose": purpose,
        "expiresAt": utcnow() + timedelta(minutes=30),
    }
    # La boîte locale est exclusivement autorisée dans les bases de test.
    if os.getenv("MAIL_MODE") == "local" and ENVIRONMENT in ("test", "development"):
        db.mail_outbox.insert_one(
            {"to": user["email"], "url": url, "createdAt": utcnow()}
        )
        db.tokens.insert_one(record)
        return
    subject = "MedHire — " + (
        "Vérification de votre adresse"
        if purpose == "verify"
        else "Réinitialisation du mot de passe"
    )
    body = "Ce lien personnel expire dans 30 minutes :\n" + url
    if os.getenv("MAIL_MODE") == "brevo":
        try:
            send_brevo(user["email"], subject, body)
        except RuntimeError:
            raise HTTPException(
                503, "Envoi email indisponible, veuillez réessayer"
            ) from None
    else:
        host = os.getenv("SMTP_HOST")
        if not host:
            raise HTTPException(503, "Le service email n'est pas configuré")
        message = EmailMessage()
        message["From"] = os.environ["SMTP_FROM"]
        message["To"] = user["email"]
        message["Subject"] = subject
        message.set_content(body)
        try:
            with smtplib.SMTP(
                host, int(os.getenv("SMTP_PORT", "587")), timeout=10
            ) as smtp:
                smtp.starttls()
                if os.getenv("SMTP_USER"):
                    smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
                smtp.send_message(message)
        except (OSError, smtplib.SMTPException):
            raise HTTPException(503, "Envoi email indisponible, veuillez réessayer")
    db.tokens.insert_one(record)


class EmailInput(StrictModel):
    email: str = Field(max_length=254)


class TokenInput(StrictModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(default="", max_length=128)


def consume_token(raw, purpose):
    token = db.tokens.find_one_and_delete(
        {
            "digest": hashlib.sha256(raw.encode()).hexdigest(),
            "purpose": purpose,
            "expiresAt": {"$gt": utcnow()},
        }
    )
    if not token:
        raise HTTPException(400, "Lien expiré ou déjà utilisé")
    return token


@app.post("/api/auth/forgot-password")
def forgot_password(data: EmailInput, request: Request):
    throttle(request, "forgot", 5)
    user = db.users.find_one(
        {"email": normalized_email(data.email), "disabled": {"$ne": True}}
    )
    if user:
        issue_email_token(user, "reset")
    return {"message": "Si ce compte existe, un lien vous sera envoyé."}


@app.post("/api/auth/reset-password")
def reset_password(data: TokenInput, request: Request):
    throttle(request, "reset", 10)
    if len(data.password) < 10:
        raise HTTPException(422, "10 caractères minimum")
    token = consume_token(data.token, "reset")
    db.users.update_one(
        {"_id": token["userId"]},
        {
            "$set": {"passwordHash": password_hash(data.password)},
            "$inc": {"sessionVersion": 1},
        },
    )
    db.sessions.delete_many({"userId": token["userId"]})
    return {"ok": True}


@app.post("/api/auth/verify-email")
def verify_email(data: TokenInput, request: Request):
    throttle(request, "verify", 20)
    token = consume_token(data.token, "verify")
    db.users.update_one({"_id": token["userId"]}, {"$set": {"emailVerified": True}})
    loyalty.sync(db, db.users.find_one({"_id": token["userId"]}))
    return {"ok": True}


@app.post("/api/auth/resend-verification")
def resend_verification(request: Request, user=Depends(current_user)):
    throttle(request, "resend", 3)
    if not user.get("emailVerified"):
        issue_email_token(user, "verify")
        db.users.update_one(
            {"_id": user["_id"]}, {"$set": {"emailValidationStatus": "IN_REVIEW"}}
        )
    return {"ok": True}


class PasswordInput(StrictModel):
    currentPassword: str = Field(min_length=1, max_length=128)
    newPassword: str = Field(min_length=10, max_length=128)


@app.put("/api/account/password")
def change_password(data: PasswordInput, user=Depends(current_user)):
    if not verify_password(data.currentPassword, user.get("passwordHash", "")):
        raise HTTPException(403, "Mot de passe actuel incorrect")
    db.users.update_one(
        {"_id": user["_id"]},
        {
            "$set": {"passwordHash": password_hash(data.newPassword)},
            "$inc": {"sessionVersion": 1},
        },
    )
    db.sessions.delete_many({"userId": user["_id"]})
    return {"ok": True}


class DeleteInput(StrictModel):
    password: str = Field(min_length=1, max_length=128)


@app.post("/api/account/deletion-request")
def delete_account(data: DeleteInput, user=Depends(current_user)):
    if not verify_password(data.password, user.get("passwordHash", "")):
        raise HTTPException(403, "Mot de passe incorrect")
    db.users.update_one(
        {"_id": user["_id"]},
        {
            "$set": {"disabled": True, "deletionRequestedAt": utcnow()},
            "$inc": {"sessionVersion": 1},
        },
    )
    db.candidates.update_many(
        {"userId": user["_id"]},
        {
            "$set": {
                "visible": False,
                "visibility": "PRIVATE",
                "allowCV": False,
                "allowContact": False,
            }
        },
    )
    db.joboffers.update_many(
        {"recruiterId": user["_id"]}, {"$set": {"status": "CLOSED"}}
    )
    db.sessions.delete_many({"userId": user["_id"]})
    return {
        "message": "Compte désactivé. La demande d'effacement sera traitée par l'administrateur selon les obligations de conservation."
    }


@app.get("/api/my/notifications")
def notifications(user=Depends(current_user)):
    return [
        serialize(n)
        for n in db.notifications.find({"recipientId": user["_id"]})
        .sort("createdAt", -1)
        .limit(100)
    ]


@app.patch("/api/my/notifications/read")
def mark_notifications_read(user=Depends(current_user)):
    db.notifications.update_many({"recipientId": user["_id"]}, {"$set": {"read": True}})
    return {"ok": True}


_pdf_slot = BoundedSemaphore(1)


def candidate_pdf(file, user, request, *, diploma=False):
    require_deposit(user)
    throttle(request, "pdf", 30)
    throttle(request, "pdf-user", 6, identity=str(user["_id"]))
    if not _pdf_slot.acquire(blocking=False):
        raise HTTPException(503, "Analyse en cours. Réessayez dans un instant.")
    try:
        return read_safe_pdf(file, user, diploma)
    finally:
        _pdf_slot.release()


def read_safe_pdf(file, user=None, diploma=False):
    if not user or uploads_disabled(user):
        raise HTTPException(403, UPLOAD_REFUSAL)

    from io import BytesIO
    from pypdf import PdfReader

    content = file.file.read(2 * 1024 * 1024 + 1)
    if len(content) > 2 * 1024 * 1024:
        raise HTTPException(413, "Document limité à 2 Mo")
    if (
        file.content_type != "application/pdf"
        or not content.startswith(b"%PDF-")
        or b"%%EOF" not in content[-1024:]
    ):
        raise HTTPException(422, "Un fichier PDF valide est requis")
    store.check_capacity(
        db, user["_id"], len(content), diploma, ENVIRONMENT == "staging"
    )
    try:
        if ENVIRONMENT in ("staging", "production"):
            scan_pdf(content)
        reader = PdfReader(BytesIO(content), strict=True)
        if reader.is_encrypted or not 1 <= len(reader.pages) <= 10:
            raise ValueError("PDF non accepté")
        forbidden = {
            "/JavaScript",
            "/JS",
            "/Launch",
            "/OpenAction",
            "/AA",
            "/EmbeddedFiles",
            "/RichMedia",
            "/XFA",
            "/SubmitForm",
            "/ImportData",
        }
        for obj in reader.resolved_objects.values():
            if isinstance(obj, dict) and forbidden.intersection(obj):
                raise ValueError("Contenu actif interdit")
        for page in reader.pages:
            for annotation in page.get("/Annots", []):
                obj = annotation.get_object()
                if "/A" in obj or "/AA" in obj:
                    raise ValueError("Actions interdites")
        root = reader.trailer["/Root"]
        if any(key in root for key in ("/OpenAction", "/AA", "/Names")):
            raise ValueError("Contenu actif interdit")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            422, "PDF invalide, chiffré ou contenant des éléments actifs"
        )
    return content


@app.post("/api/my/diplomas", status_code=201)
def upload_diploma(
    request: Request,
    qualificationId: str = Form(...),
    file: UploadFile = File(...),
    user=Depends(role_required("CANDIDATE")),
):
    require_deposit(user)
    if qualificationId != "OTHER":
        v3_service.row(qualificationId, "qualification")
    content = candidate_pdf(file, user, request, diploma=True)
    owner = user["_id"]
    with store.write(db, owner, allocating=True) as session:
        store.check_capacity(
            db, owner, len(content), True, ENVIRONMENT == "staging", session
        )
        count = db.diplomas.count_documents({"userId": owner}, session=session)
        doc = {
            "userId": owner,
            "qualificationIds": [qualificationId],
            "content": content,
            "createdAt": utcnow(),
        }
        result = db.diplomas.insert_one(doc, session=session)
        db.users.update_one(
            {"_id": owner}, {"$max": {"diplomaCount": count}}, session=session
        )
        db.users.update_one(
            {"_id": owner}, {"$inc": {"diplomaCount": 1}}, session=session
        )
    return {"id": str(result.inserted_id), "qualificationIds": doc["qualificationIds"]}


@app.delete("/api/my/diplomas/{document_id}")
def delete_diploma(document_id: str, user=Depends(role_required("CANDIDATE"))):
    require_deposit(user)
    revoked = store.remove_diploma(db, user["_id"], identifier(document_id))
    return {"ok": True, "validationRevoked": revoked}


@app.get("/api/my/diplomas")
def list_diplomas(response: Response, user=Depends(role_required("CANDIDATE"))):
    response.headers["X-Uploads-Disabled"] = (
        "true" if uploads_disabled(user) else "false"
    )
    if not uploads_disabled(user):
        original = db.files.find_one(
            {"userId": user["_id"], "content": {"$ne": b""}}, {"_id": 1, "revision": 1}
        )
        response.headers["X-Original-CV"] = (
            str(original.get("revision", original["_id"])) if original else ""
        )
    return [
        {"id": str(d["_id"]), "qualificationIds": d["qualificationIds"]}
        for d in db.diplomas.find({"userId": user["_id"]}, {"content": 0})
    ]


@app.get("/api/diplomas/{document_id}")
def download_diploma(document_id: str, user=Depends(current_user)):
    query = {"_id": identifier(document_id)}
    if user["role"] != "ADMIN":
        query["userId"] = user["_id"]
    doc = db.diplomas.find_one(query)
    if not doc or not doc.get("content"):
        raise HTTPException(404, "Justificatif introuvable")
    if user["role"] == "ADMIN":
        v3_service.audit(user, "diploma.read", document_id)
    return Response(
        bytes(doc["content"]),
        media_type="application/pdf",
        headers={
            "Content-Disposition": 'attachment; filename="justificatif.pdf"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.post("/api/my/cv")
def upload_cv(
    request: Request,
    file: UploadFile = File(...),
    user=Depends(role_required("CANDIDATE")),
):
    content = candidate_pdf(file, user, request)
    owner = user["_id"]
    with store.write(db, owner, allocating=True) as session:
        store.check_capacity(
            db, owner, len(content), False, ENVIRONMENT == "staging", session
        )
        revision = ObjectId()
        db.files.update_one(
            {"userId": owner},
            {"$set": {"content": content, "updatedAt": utcnow(), "revision": revision}},
            upsert=True,
            session=session,
        )
    # hasCV describes the generated profile, independent of the private upload.
    return {"ok": True, "id": str(revision)}


@app.delete("/api/my/cv/{document_id}")
def delete_cv(document_id: str, user=Depends(role_required("CANDIDATE"))):
    require_deposit(user)
    owner = user["_id"]
    with store.write(db, owner) as session:
        revision = identifier(document_id)
        result = db.files.delete_one(
            {
                "userId": owner,
                "$or": [
                    {"revision": revision},
                    {"revision": {"$exists": False}, "_id": revision},
                ],
            },
            session=session,
        )
        if not result.deleted_count:
            raise HTTPException(404, "CV original introuvable")
    return {"ok": True}


@app.get("/api/candidates/{candidate_id}/cv")
def download_cv(candidate_id: str, user=Depends(current_user)):
    target = identifier(candidate_id)
    permitted = v3_service.can_cv(candidate_id, user) if target != user["_id"] else None
    profile = db.candidates.find_one({"userId": target})
    owner = db.users.find_one({"_id": target, "disabled": {"$ne": True}})
    if not profile or not owner:
        raise HTTPException(404, "Complétez votre profil pour générer le CV")
    try:
        Profile.model_validate(
            {k: v for k, v in profile.items() if k in Profile.model_fields}
        )
    except ValueError:
        raise HTTPException(
            422,
            "Complétez et enregistrez le profil professionnel avant de générer le CV",
        )
    if permitted is not None and user["role"] != "ADMIN":
        profile = permitted
        owner = {**owner, "email": permitted.get("contactEmail") or ""}
    return Response(
        generate(
            profile,
            owner,
            bool(
                db.loyalty.find_one({"_id": target, "premiumUntil": {"$gt": utcnow()}})
            ),
        ),
        media_type="application/pdf",
        headers={
            "Content-Disposition": "attachment; filename=cv.pdf",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


class DisabledInput(StrictModel):
    disabled: bool


@app.patch("/api/admin/users/{user_id}")
def suspend_user(
    user_id: str, data: DisabledInput, user=Depends(role_required("ADMIN"))
):
    target = identifier(user_id)
    other = db.users.find_one({"_id": target})
    if (
        not other
        or other["role"] == "ADMIN"
        or (other.get("deletionRequestedAt") and not data.disabled)
    ):
        raise HTTPException(403, "Action interdite")
    db.users.update_one(
        {"_id": target},
        {"$set": {"disabled": data.disabled}, "$inc": {"sessionVersion": 1}},
    )
    db.sessions.delete_many({"userId": target})
    if data.disabled:
        db.candidates.update_many(
            {"userId": target},
            {
                "$set": {
                    "visible": False,
                    "visibility": "PRIVATE",
                    "allowCV": False,
                    "allowContact": False,
                }
            },
        )
        db.joboffers.update_many(
            {"recruiterId": target}, {"$set": {"status": "CLOSED"}}
        )
    db.audit.insert_one(
        {
            "actor": str(user["_id"]),
            "action": "user.suspension",
            "target": user_id,
            "disabled": data.disabled,
            "createdAt": utcnow(),
        }
    )
    return {"ok": True}


@app.middleware("http")
async def security_headers(request: Request, call_next):
    if (
        request.method not in ("GET", "HEAD", "OPTIONS")
        and request.headers.get("origin", "").rstrip("/") not in ALLOWED_ORIGINS
    ):
        return Response(
            content='{"detail":"Origine non autorisée"}',
            status_code=403,
            media_type="application/json",
        )
    if (
        request.headers.get("content-length", "0").isdigit()
        and int(request.headers.get("content-length", "0")) > 3 * 1024 * 1024
    ):
        return Response(status_code=413)
    # Refus avant le décodage multipart et la création de fichiers temporaires.
    if (
        ENVIRONMENT == "staging"
        and request.method == "POST"
        and request.url.path.rstrip("/") in {"/api/my/cv", "/api/my/diplomas"}
    ):
        try:
            if uploads_disabled():
                raise HTTPException(403, UPLOAD_REFUSAL)
            # Authenticate before Starlette spools any file. The route rechecks
            # the session and permissions after parsing the multipart body.
            user = await asyncio.to_thread(current_user, request)
            require_deposit(user)
        except HTTPException as error:
            return Response(
                content=json.dumps({"detail": error.detail}),
                status_code=error.status_code,
                media_type="application/json",
                headers={"Cache-Control": "no-store"},
            )
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Cache-Control"] = "no-store"
    return response


def scan_pdf(content):
    """Aucun repli sur un autre fournisseur en cas d’échec."""
    if cloud_scan.enabled():
        return cloud_scan.scan(content, db.rate_limits)
    from antivirus import scan_clamd

    if os.getenv("SCAN_URL"):
        response = httpx.post(
            os.environ["SCAN_URL"],
            headers={
                "Authorization": "Bearer " + os.environ["SCAN_TOKEN"],
                "Content-Type": "application/pdf",
            },
            content=content,
            timeout=12,
            follow_redirects=False,
        )
        if response.status_code != 200 or response.json() != {
            "verdict": "clean",
            "sha256": hashlib.sha256(content).hexdigest(),
        }:
            raise ValueError("Analyse antivirus refusée")
        return

    scan_clamd(content)


@app.patch("/api/admin/jobs/{job_id}/close")
def admin_close_job(job_id: str, user=Depends(role_required("ADMIN"))):
    result = db.joboffers.update_one(
        {"_id": identifier(job_id)},
        {"$set": {"status": "CLOSED", "moderated": True, "updatedAt": utcnow()}},
    )
    if not result.matched_count:
        raise HTTPException(404, "Offre introuvable")
    db.audit.insert_one(
        {
            "actor": str(user["_id"]),
            "action": "job.close",
            "target": job_id,
            "createdAt": utcnow(),
        }
    )
    return {"ok": True}


v3_service = MedHireService(
    db,
    SimpleNamespace(
        identifier=identifier,
        uploads_disabled=uploads_disabled,
        current_user=current_user,
        role_required=role_required,
        require_verified=require_verified,
        public_user=public_user,
        notify=notify,
    ),
)
register_routes(app, v3_service)
