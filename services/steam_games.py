"""Find games on Steam by name, for searches for players in games without their own role (owner 2027-01-01).

Only the typed game name or a Steam app ID goes to the public Steam store. Results are kept in
memory for a while, because a slash command asks again after every few letters.
"""
from __future__ import annotations

import asyncio
import logging
import time

import aiohttp

log = logging.getLogger(__name__)
STORE = "https://store.steampowered.com"
KEEP = 3600
KEPT = 500
ADULT = {3, 4}  # Steam: adult only sexual content, frequent nudity or sexual content
_kept = {}  # request -> (time, answer)
_busy = asyncio.Semaphore(5)


class Unavailable(Exception):
    """Steam did not answer in time."""


def link(app_id):
    return f"{STORE}/app/{app_id}"


async def _get(path, timeout, **params):
    key, now = (path, *sorted(params.items())), time.monotonic()
    if key in _kept and now - _kept[key][0] < KEEP:
        return _kept[key][1]
    try:
        async with asyncio.timeout(timeout), _busy, aiohttp.ClientSession() as session:
            async with session.get(STORE + path, params=params, allow_redirects=False) as response:
                if response.status != 200:
                    raise Unavailable(response.status)
                answer = await response.json()
    except (aiohttp.ClientError, TimeoutError, ValueError) as error:
        log.info("Steam did not answer error=%s", type(error).__name__)
        raise Unavailable from None
    _kept.pop(key, None)
    _kept[key] = now, answer
    while len(_kept) > KEPT:
        del _kept[next(iter(_kept))]
    return answer


async def search(text, *, timeout=2.0):
    """[(app ID, name)]; the default timeout fits the three seconds Discord gives for suggestions."""
    text = " ".join(str(text).split())[:80]
    if len(text) < 3:
        return []
    answer = await _get("/api/storesearch/", timeout, term=text.casefold(), l="english", cc="US")
    items = answer.get("items") if isinstance(answer, dict) else None
    return [(item["id"], str(item["name"])) for item in items or ()
            if isinstance(item, dict) and item.get("type") == "app" and isinstance(item.get("id"), int) and item.get("name")]


async def name(app_id, *, timeout=8.0):
    """The name of a game, or None for anything that is no game or for adults only."""
    answer = await _get("/api/appdetails", timeout, appids=str(app_id), l="english", filters="basic,content_descriptors")
    entry = answer.get(str(app_id)) if isinstance(answer, dict) else None
    data = entry.get("data") if isinstance(entry, dict) and entry.get("success") else None
    if not isinstance(data, dict) or data.get("type") not in ("game", "demo") or not data.get("name"):
        return None
    descriptors = data.get("content_descriptors")
    if ADULT & set((descriptors.get("ids") if isinstance(descriptors, dict) else None) or ()):
        return None
    return str(data["name"])[:100]
