"""Deals for the app: only what staff posted with ``/deals`` and what is still running.

Feeds of other bots are not stored, so they are not here. Amazon is left out for now
(owner 2026-12-29). The app is rated 12, so deals marked 18+ stay in Discord (owner 2026-12-31).
A deal ends after its last day, or after MAX_AGE_DAYS without one.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import urlsplit

from database import affiliate_deals
from services import curated_deal_service as curated

MAX_AGE_DAYS = 14
LIMIT = 50
AMAZON_HOSTS = curated.AMAZON_HOSTS | {"amzn.to", "amzn.eu"}


def _iso(timestamp):
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _amazon(data):
    host = (urlsplit(data["url"]).hostname or "").lower()
    return data.get("partner") == "amazon" or any(host == known or host.endswith("." + known) for known in AMAZON_HOSTS)


def _discount(price, regular):
    if not price or not regular or Decimal(price) >= Decimal(regular):
        return None
    return int(((1 - Decimal(price) / Decimal(regular)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _deal(row, data, ends):
    price, regular = data.get("current_price"), data.get("regular_price")
    category = data.get("category")
    return {
        # The stored key can contain the server ID.
        "id": hashlib.sha256(row["id"].encode()).hexdigest()[:16],
        "title": data["title"],
        "category": category if category in curated.CATEGORIES else curated.DEFAULT_CATEGORY,
        "partner": curated.PARTNERS.get(data.get("partner"), curated.PARTNERS["other"])[0],
        "price": float(price) if price else None,
        "regularPrice": float(regular) if regular else None,
        "currency": "EUR",
        "discount": _discount(price, regular),
        "note": data.get("note") or None,
        "url": data["url"],
        "image": data.get("image_url") or None,
        "postedAt": _iso(row["created_at"]),
        "endsAt": _iso(ends) if ends else None,
    }


def read(guild, now=None):
    now = time.time() if now is None else now
    found = []
    for row in affiliate_deals.posted_curated(guild.id, int(now) - (curated.MAX_DAYS + 1) * 86400):
        data = json.loads(row["data_json"])
        if data.get("promotion_type", "DEAL") != "DEAL" or _amazon(data):
            continue
        # Posted before the mark existed: nobody decided, so it stays out too.
        if data.get("adults_only") is not False:
            continue
        ends = curated.ends_at(data["ends_on"]) if data.get("ends_on") else 0
        if (ends or row["created_at"] + MAX_AGE_DAYS * 86400) <= now:
            continue
        found.append(_deal(row, data, ends))
    return {"deals": found[:LIMIT]}
