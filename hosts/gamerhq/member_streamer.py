"""A signed-in streamer's own Streamer Card, saved the same way as Set up Streamer Card in Discord."""
from __future__ import annotations

import asyncio

from hosts.gamerhq.public_api import Refused
from services import streamer_area, website_consent
from services.event_languages import LANGUAGES, LIMIT, clean
from services.server_service import ServerMessageError

FIELDS = tuple(streamer_area.CARD_LIMITS)
_saving = asyncio.Lock()  # Two first saves at once would post two cards.


def _invalid():
    return Refused(400, "invalid", "This change is not valid.")


def _require_streamer(member):
    if not streamer_area.is_streamer(member):
        raise Refused(403, "not_streamer", "Streamer cards are for members with the Streamer role.")


async def read(guild, member, _body):
    visible = website_consent.given(website_consent.STREAMER, member)
    if not streamer_area.is_streamer(member):
        return {"streamer": False, "visible": visible}
    data, target = streamer_area.load_card(guild.id, member.id), streamer_area.channel(guild, "streamer-cards")
    card = None
    if data:
        posted = target is not None and data.get("message_id")
        card = {**{field: data[field] for field in FIELDS}, "languages": list(clean(data.get("languages"))),
                "url": f"https://discord.com/channels/{guild.id}/{target.id}/{data['message_id']}" if posted else None}
    return {
        "streamer": True, "visible": visible, "ready": target is not None, "card": card,
        "limits": {**streamer_area.CARD_LIMITS, "languages": LIMIT},
        "languages": [{"code": code, "name": name} for code, (_flag, name, _own) in LANGUAGES.items()],
    }


async def save(guild, member, body):
    if not isinstance(body, dict) or set(body) != {*FIELDS, "languages"}:
        raise _invalid()
    if not all(isinstance(body[field], str) for field in FIELDS) or not isinstance(body["languages"], list) \
            or list(clean(body["languages"])) != body["languages"]:
        raise _invalid()
    _require_streamer(member)
    values = {field: body[field].replace("\r\n", "\n").strip() for field in FIELDS}
    if not all(values.values()):
        raise Refused(400, "missing", "Fill in every field.")
    if any(len(values[field]) > limit for field, limit in streamer_area.CARD_LIMITS.items()):
        raise Refused(400, "too_long", "This text is too long.")
    try:
        streamer_area.validate_link(values["link"])
    except (ValueError, ServerMessageError):
        raise Refused(400, "link", "Use your Twitch, YouTube, Kick or TikTok channel link.") from None
    if streamer_area.channel(guild, "streamer-cards") is None:
        raise Refused(409, "not_ready", "Streamer cards are not set up yet.")
    data = streamer_area.card_payload(**values, languages=", ".join(body["languages"]))
    async with _saving:
        message = await streamer_area.save_card(guild, member, data)
    return {"saved": True, "url": message.jump_url}


async def show(guild, member, body):
    """The same choice as Card on Website: everyone on the internet may see the card, or nobody."""
    if not isinstance(body, dict) or set(body) != {"visible"} or not isinstance(body["visible"], bool):
        raise _invalid()
    if body["visible"]:
        _require_streamer(member)
    website_consent.set_consent(website_consent.STREAMER, member, body["visible"])
