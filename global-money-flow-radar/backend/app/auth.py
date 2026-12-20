from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import Header, HTTPException

from app.config import settings

try:
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token as google_id_token
except Exception:
    google_requests = None
    google_id_token = None


def verify_mutation_auth(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> Optional[Dict[str, Any]]:
    """
    Memverifikasi caller pada endpoint mutasi FastAPI:
    1. Jika ADMIN_API_KEY cocok, izinkan (untuk CLI worker seperti idx_worker.py).
    2. Jika FIREBASE_PROJECT_ID diset, wajibkan Firebase Auth Bearer ID Token yang valid.
    3. Jika OWNER_EMAIL diset, pastikan email terverifikasi cocok dengan pemilik app.
    """
    if settings.admin_api_key and x_api_key == settings.admin_api_key:
        return {"auth_type": "api_key"}

    if not settings.firebase_project_id:
        if settings.admin_api_key:
            raise HTTPException(status_code=401, detail="Unauthorized: X-API-Key atau Firebase ID Token diperlukan.")
        return None

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Sign in dengan Google terlebih dahulu untuk mengubah data.")

    token = authorization.split(" ", 1)[1].strip()
    if not token or google_id_token is None or google_requests is None:
        raise HTTPException(status_code=503, detail="Verifikasi Firebase ID Token tidak tersedia di server.")

    try:
        claims = google_id_token.verify_firebase_token(
            token,
            google_requests.Request(),
            audience=settings.firebase_project_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Firebase ID Token tidak valid: {exc}")

    if not claims or not claims.get("email_verified"):
        raise HTTPException(status_code=403, detail="Email akun Google harus terverifikasi.")

    if settings.owner_email and claims.get("email", "").lower() != settings.owner_email.lower():
        raise HTTPException(status_code=403, detail="Akses tulis global dibatasi untuk pemilik dashboard.")

    return claims
