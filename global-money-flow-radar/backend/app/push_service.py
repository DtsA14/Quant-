from __future__ import annotations

import json
import logging
from typing import Any, Dict, List

from app.config import settings

try:
    from pywebpush import WebPushException, webpush
except ImportError:
    webpush = None
    WebPushException = Exception  # type: ignore

logger = logging.getLogger("radar.push")


def is_push_configured() -> bool:
    return bool(webpush is not None and settings.vapid_public_key.strip() and settings.vapid_private_key.strip())


def send_web_push_broadcast(
    subscriptions: List[Dict[str, Any]],
    title: str,
    body: str,
    url: str = "/",
    tag: str = "radar-daily",
) -> Dict[str, Any]:
    """Mengirim Web Push VAPID ke seluruh perangkat PWA yang terdaftar dan mengembalikan endpoint yang sudah kedaluwarsa."""
    if not is_push_configured():
        return {"configured": False, "sent": 0, "failed": 0, "expired_endpoints": []}

    payload = json.dumps(
        {
            "title": title[:110],
            "body": body[:260],
            "url": url,
            "tag": tag,
        },
        ensure_ascii=False,
    )

    sent = 0
    failed = 0
    expired_endpoints: List[str] = []
    vapid_claims = {"sub": settings.vapid_subject or "mailto:admin@money-flow-radar.cloud.run"}

    for sub in subscriptions:
        ep = str(sub.get("endpoint") or "").strip()
        keys = sub.get("keys") or {}
        if not ep or not keys.get("p256dh") or not keys.get("auth"):
            continue
        try:
            webpush(
                subscription_info={
                    "endpoint": ep,
                    "keys": {
                        "p256dh": str(keys["p256dh"]),
                        "auth": str(keys["auth"]),
                    },
                },
                data=payload,
                vapid_private_key=settings.vapid_private_key.strip(),
                vapid_claims=vapid_claims,
                ttl=3600,
            )
            sent += 1
        except WebPushException as exc:  # type: ignore
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            if status_code in (404, 410):
                expired_endpoints.append(ep)
            logger.warning("WebPush gagal (status=%s): %s", status_code, str(exc)[:180])
            failed += 1
        except Exception as exc:
            logger.warning("WebPush error: %s", str(exc)[:180])
            failed += 1

    return {
        "configured": True,
        "sent": sent,
        "failed": failed,
        "expired_endpoints": expired_endpoints,
    }


def build_daily_push_payload(
    brief: Dict[str, Any],
    snapshot: Dict[str, Any],
    stats: Dict[str, Any],
) -> Dict[str, str]:
    """Menyusun 1 notifikasi pagi terpadu (tidak spam): Regime + Headline + Skor Checklist + Alert + Saran."""
    regime = str(brief.get("regime_label") or "MIXED / ROTATIONAL").strip()
    headline = str(brief.get("headline") or "Ringkasan AI Brief & Auto-Checklist siap dibaca.").strip()

    checklist = snapshot.get("checklist_auto") or []
    ok_cnt = sum(1 for c in checklist if c.get("status") == "OK")
    warn_cnt = sum(1 for c in checklist if c.get("status") in ("WATCH", "ACTION"))

    alerts = snapshot.get("alert_triggers") or []
    risk_alerts = [a["ticker"] for a in alerts if a.get("severity") == "RISK"]
    opp_alerts = [a["ticker"] for a in alerts if a.get("severity") == "OPPORTUNITY"]

    parts: List[str] = [headline[:115]]
    if checklist:
        parts.append(f"Checklist {ok_cnt}/{len(checklist)} aman ({warn_cnt} waspada)")
    if risk_alerts:
        parts.append(f"Stop dekat: {', '.join(risk_alerts[:2])}")
    elif opp_alerts:
        parts.append(f"Area pullback: {', '.join(opp_alerts[:2])}")

    sugg_cnt = int(stats.get("suggested_bei_count") or 0)
    quar_cnt = int(stats.get("quarantined_count") or 0)
    extras = []
    if sugg_cnt > 0:
        extras.append(f"{sugg_cnt} saran aset")
    if quar_cnt > 0:
        extras.append(f"{quar_cnt} antrean review")
    if extras:
        parts.append(" • ".join(extras))

    return {
        "title": f"Radar Pagi · {regime}",
        "body": " | ".join(parts)[:250],
        "url": "/",
        "tag": "radar-morning-brief",
    }
