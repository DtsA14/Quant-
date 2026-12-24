from __future__ import annotations

import base64
import json
import time
from typing import Any, Dict, Optional, Tuple

from fastapi import Header, HTTPException

from app.config import settings

try:
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token as google_id_token
except Exception:
    google_requests = None
    google_id_token = None

try:
    import requests as http_requests
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
except Exception:
    http_requests = None
    hashes = None
    padding = None
    rsa = None

_GH_JWKS_CACHE: Tuple[Dict[str, Any], float] = ({}, 0.0)
_GH_ISSUER = "https://token.actions.githubusercontent.com"


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def _fetch_github_jwks() -> Dict[str, Any]:
    global _GH_JWKS_CACHE
    now = time.time()
    if _GH_JWKS_CACHE[0] and now < _GH_JWKS_CACHE[1]:
        return _GH_JWKS_CACHE[0]
    if http_requests is None:
        return {}
    resp = http_requests.get(f"{_GH_ISSUER}/.well-known/jwks", timeout=8)
    resp.raise_for_status()
    jwks = resp.json()
    keys_by_kid = {k["kid"]: k for k in jwks.get("keys", []) if k.get("kid")}
    _GH_JWKS_CACHE = (keys_by_kid, now + 3600)
    return keys_by_kid


def verify_github_oidc_token(token: str) -> Dict[str, Any]:
    """
    Memverifikasi GitHub Actions OIDC JWT (RS256) langsung terhadap JWKS resmi GitHub
    (nol shared secret di Cloud Run Starter Tier).
    """
    if rsa is None or hashes is None or padding is None:
        raise ValueError("Library cryptography tidak tersedia untuk verifikasi OIDC.")

    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Format JWT OIDC tidak valid.")

    header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
    payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    sig = _b64url_decode(parts[2])

    if header.get("alg") != "RS256":
        raise ValueError("Algoritma OIDC harus RS256.")
    if payload.get("iss") != _GH_ISSUER:
        raise ValueError("Issuer OIDC bukan GitHub Actions.")

    now = time.time()
    if int(payload.get("exp", 0)) <= now:
        raise ValueError("Token OIDC sudah kedaluwarsa.")
    if int(payload.get("nbf", 0)) > now + 60:
        raise ValueError("Token OIDC belum aktif.")

    expected_aud = settings.github_oidc_audience.strip()
    aud = payload.get("aud")
    aud_ok = (aud == expected_aud) if isinstance(aud, str) else (expected_aud in (aud or []))
    if not expected_aud or not aud_ok:
        raise ValueError("Audience OIDC tidak cocok.")

    expected_repo = settings.github_oidc_repo.strip()
    if not expected_repo or payload.get("repository", "").lower() != expected_repo.lower():
        raise ValueError("Repository GitHub OIDC tidak diizinkan.")

    # Hanya izinkan eksekusi dari branch main
    if payload.get("ref") != "refs/heads/main":
        raise ValueError("GitHub OIDC hanya diizinkan dari refs/heads/main.")

    kid = header.get("kid")
    jwks = _fetch_github_jwks()
    jwk = jwks.get(kid)
    if not jwk:
        raise ValueError("Key ID (kid) OIDC tidak ditemukan di JWKS GitHub.")

    n = int.from_bytes(_b64url_decode(jwk["n"]), "big")
    e = int.from_bytes(_b64url_decode(jwk["e"]), "big")
    pub_key = rsa.RSAPublicNumbers(e, n).public_key()
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    pub_key.verify(sig, signing_input, padding.PKCS1v15(), hashes.SHA256())

    return {"auth_type": "github_oidc", "repository": payload.get("repository"), "workflow": payload.get("workflow")}


def verify_scheduler_oidc_token(token: str) -> Dict[str, Any]:
    """NEW-13: token OIDC Google dari Cloud Scheduler, hanya untuk satu service account."""
    if google_id_token is None or google_requests is None:
        raise ValueError("Library google-auth tidak tersedia.")
    if token.endswith("SIGNATURE_REMOVED_BY_GOOGLE"):
        raise ValueError("Tanda tangan token dihapus Cloud Run sebelum sampai ke aplikasi.")
    claims = google_id_token.verify_oauth2_token(token, google_requests.Request(), audience=settings.github_oidc_audience)
    expected = settings.scheduler_service_account.strip().lower()
    if not expected or claims.get("email_verified") is not True or str(claims.get("email", "")).lower() != expected:
        raise ValueError("Service account tidak diizinkan.")
    return {"auth_type": "cloud_scheduler", "email": claims["email"]}


def _peek_jwt_issuer(token: str) -> str:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return ""
        payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
        return str(payload.get("iss", ""))
    except Exception:
        return ""


def verify_pipeline_auth(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> Optional[Dict[str, Any]]:
    """Sama dengan verify_mutation_auth, ditambah Cloud Scheduler. Dipakai hanya oleh endpoint auto-pipeline."""
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ", 1)[1].strip()
        if _peek_jwt_issuer(token) in ("https://accounts.google.com", "accounts.google.com"):
            try:
                return verify_scheduler_oidc_token(token)
            except Exception as exc:
                raise HTTPException(status_code=401, detail=f"Token Cloud Scheduler tidak valid: {exc}")
    return verify_mutation_auth(authorization, x_api_key)


def verify_mutation_auth(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> Optional[Dict[str, Any]]:
    """
    Memverifikasi caller pada endpoint mutasi & AI FastAPI:
    1. Jika ADMIN_API_KEY cocok, izinkan (untuk CLI worker lokal).
    2. Jika Bearer Token berasal dari GitHub Actions OIDC (DtsA14/Quant- refs/heads/main), verifikasi RS256 JWKS.
    3. Jika FIREBASE_PROJECT_ID diset, wajibkan Firebase Auth Bearer ID Token yang valid (OWNER_EMAIL).
    """
    if settings.admin_api_key and x_api_key == settings.admin_api_key:
        return {"auth_type": "api_key"}

    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ", 1)[1].strip()
        if token and _peek_jwt_issuer(token) == _GH_ISSUER:
            try:
                return verify_github_oidc_token(token)
            except Exception as exc:
                raise HTTPException(status_code=401, detail=f"GitHub OIDC Token tidak valid: {exc}")

    if not settings.firebase_project_id:
        if settings.allow_unauthenticated_local_dev and not settings.admin_api_key:
            return {"auth_type": "local_dev_unauthenticated"}
        raise HTTPException(
            status_code=401,
            detail="Unauthorized: Autentikasi mutasi aktif (fail-closed). Diperlukan Firebase ID Token, GitHub OIDC, atau X-API-Key.",
        )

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
