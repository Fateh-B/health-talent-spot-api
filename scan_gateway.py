"""Service séparé derrière HTTPS, sur l’hôte privé de clamd."""

import hashlib
import os
import secrets

from fastapi import FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from antivirus import scan_clamd

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.post("/scan")
async def scan(request: Request):
    token = os.getenv("SCAN_TOKEN", "")
    if not token.strip() or not secrets.compare_digest(
        request.headers.get("authorization", "").encode(), ("Bearer " + token).encode()
    ):
        raise HTTPException(401)
    if request.headers.get("content-type") != "application/pdf":
        raise HTTPException(415)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 2 * 1024 * 1024:
            raise HTTPException(413)
        data.extend(chunk)
    if not data.startswith(b"%PDF-"):
        raise HTTPException(422)
    try:
        await run_in_threadpool(scan_clamd, data)
    except (ValueError, OSError):
        raise HTTPException(503, "Analyse refusée") from None
    return {"verdict": "clean", "sha256": hashlib.sha256(data).hexdigest()}
