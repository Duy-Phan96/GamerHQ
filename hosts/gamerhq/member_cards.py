"""Member cards for signed-in members on the website: browse, open one, hide the own.

Shows only what the card in #membercards already shows, plus rank, level and achievements
(owner 2026-12-23). Every member can hide their card here; the card in Discord stays.
"""
from __future__ import annotations

import logging
import time

from database import db
from database import member_profiles as store
from hosts.gamerhq import public_api
from hosts.gamerhq.public_api import Refused, _iso
from services import profile_directory_service as directory
from services import progression_ranks, website_consent
from services.role_service import ROLE_GROUPS

log = logging.getLogger(__name__)
CACHE_SECONDS = 30


def _current(guild, record):
    """The member of a posted card, or None after they left or rejoined."""
    member = guild.get_member(record["member_id"])
    if member is None or member.bot or member.joined_at is None:
        return None
    return member if record["membership_epoch"] == directory.membership_epoch(member) else None


def _platforms(guild):
    found = []
    for option in ROLE_GROUPS["🖥️ Platform"]:
        row = db.get_managed_role_by_key("base", option.key)
        if row and guild.get_role(int(row["role_id"])):
            found.append((int(row["role_id"]), option.label))
    return found


class Cards:
    """The list is built once for all viewers and kept briefly."""

    def __init__(self, bot):
        self.bot, self.expires, self.cards = bot, 0.0, []

    async def all(self, guild):
        if time.monotonic() < self.expires:
            return self.cards
        ladder = progression_ranks.display_ladder(
            await progression_ranks.load_ladder(self.bot.skill_runtime, guild.id))
        games = [(int(game["role_id"]), game["name"]) for game in db.get_selector_games()]
        platforms = _platforms(guild)
        hidden = {member.id for member in website_consent.members(website_consent.CARD_HIDDEN, guild)}
        cards = []
        for record in store.published(guild.id):
            member = _current(guild, record)
            if member is None or member.id in hidden:
                continue
            held = {role.id for role in member.roles}
            rank = next((rank.name for rank in reversed(ladder) if rank.role_id in held), None)
            cards.append({
                "id": str(record["message_id"]), "name": member.display_name, "rank": rank,
                "games": [name for role_id, name in games if role_id in held],
                "platforms": [label for role_id, label in platforms if role_id in held],
                "lookingFor": record["looking_for"],
            })
        self.cards = sorted(cards, key=lambda card: card["name"].casefold())
        self.expires = time.monotonic() + CACHE_SECONDS
        return self.cards

    async def read(self, guild, member, _body):
        record = store.get(guild.id, member.id)
        own = str(record["message_id"]) if record and record["state"] == "published" else None
        return {"visible": not website_consent.given(website_consent.CARD_HIDDEN, member), "own": own,
                "cards": await self.all(guild)}

    async def read_one(self, guild, _member, card_id):
        card = next((card for card in await self.all(guild) if card["id"] == card_id), None)
        record = next((row for row in store.published(guild.id) if str(row["message_id"]) == card_id), None)
        member = _current(guild, record) if card and record else None
        if member is None:
            raise Refused(404, "gone", "This card is not available.")
        try:
            progress = await public_api.progress(self.bot, self.bot.skill_runtime, guild, member.id)
        except Exception:
            log.info("Member card without progress for guild=%s", guild.id)
            progress = {}
        return {
            **card, "about": record["about"], "interests": record["interests"], "since": _iso(int(member.joined_at.timestamp())),
            "level": progress.get("level"), "achievements": progress.get("achievements", []),
            "url": f"https://discord.com/channels/{guild.id}/{record['channel_id']}/{record['message_id']}",
        }

    async def save(self, guild, member, body):
        if not isinstance(body, dict) or set(body) != {"visible"} or not isinstance(body["visible"], bool):
            raise Refused(400, "invalid", "This change is not valid.")
        website_consent.set_consent(website_consent.CARD_HIDDEN, member, not body["visible"])
        self.expires = 0.0
