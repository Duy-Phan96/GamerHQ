"""Say Thanks on member cards and in ``/profile member`` (owner 2026-12-24).

Next to the event flow in ``progression_appreciation``, without a shared event:
once per calendar day (Berlin, like the Dailies) for each member you thank.
Progression counts it like any other thanks (giver XP, private achievements).
The Host keeps the day's thanks, so a retry sends exactly the same receipt.
"""
import asyncio
from datetime import datetime
from hashlib import sha256
import json
import logging
import time
from weakref import WeakValueDictionary

import discord

from database import db
from services import progression_appreciation as bridge
from services.progression_dailies import TIMEZONE, next_reset, today

log = logging.getLogger(__name__)
CUSTOM_ID = "gamerhq:profile-thanks:"
UNAVAILABLE = "Say Thanks is unavailable right now. Please try again."
_locks = WeakValueDictionary()


class ThanksError(ValueError):
    """A member-facing reason why no thanks was sent."""


def _key(guild_id):
    return f"profile_thanks:{int(guild_id)}"


def _load(guild_id, day):
    """Today's thanks {"giver:recipient": {...}}; earlier days are dropped on the next save."""
    stored = json.loads(db.get_setting(_key(guild_id)) or "{}")
    return stored["pairs"] if stored.get("day") == day else {}


def _save(guild_id, day, pairs):
    db.set_setting(_key(guild_id), json.dumps({"day": day, "pairs": pairs}))


def _evidence(guild_id, giver_id, recipient_id, *, day, epoch, accepted):
    midnight = int(datetime.combine(datetime.fromisoformat(day), datetime.min.time(), TIMEZONE).timestamp())
    occurrence = f"profile-{day}:{max(epoch, midnight)}"
    return {"receiptId": sha256(f"{guild_id}:{occurrence}:{giver_id}:{recipient_id}".encode()).hexdigest(),
            "guildId": guild_id, "occurrenceId": occurrence, "giverId": str(giver_id),
            "recipientId": str(recipient_id), "acceptedAt": accepted, "epoch": epoch}


async def _award(bot, guild, evidence):
    """The same evidence is safe to send twice, so one lost race is retried."""
    for attempt in range(2):
        try:
            return await bridge._call(bot, guild.id, bridge.XP_SKILL, bridge.AWARD, evidence)
        except Exception as exc:
            if attempt:
                log.warning("Profile thanks failed guild=%s error=%s", guild.id, type(exc).__name__)
                raise ThanksError(UNAVAILABLE) from exc


async def send(bot, guild, giver, recipient_id, *, now=None):
    """Thank one member. Returns the giver's XP; raises ThanksError with the reason."""
    now = int(time.time()) if now is None else now
    if giver.bot:
        raise ThanksError("Use Say Thanks as a server member.")
    if giver.id == recipient_id:
        raise ThanksError("You can't thank yourself. Open another member's card to thank them.")
    try:
        recipient = guild.get_member(recipient_id) or await guild.fetch_member(recipient_id)
    except discord.NotFound:
        raise ThanksError("This member is no longer on the server.") from None
    if recipient.bot:
        raise ThanksError("Bots can't be thanked.")
    epoch = await bridge.ready(bot, guild.id, now=now)
    if epoch is None:
        raise ThanksError("Say Thanks is not enabled on this server.")
    async with _locks.setdefault(guild.id, asyncio.Lock()):
        day, pair = today(now), f"{giver.id}:{recipient_id}"
        pairs = _load(guild.id, day)
        entry = pairs.get(pair)
        if entry and entry["sent"]:
            raise ThanksError(f"You already thanked <@{recipient_id}> today. "
                              f"You can thank them again <t:{next_reset(now)}:R>.")
        if entry is None or entry["epoch"] != epoch:
            entry = pairs[pair] = {"accepted": now, "epoch": epoch, "sent": False}
            _save(guild.id, day, pairs)
        evidence = _evidence(guild.id, giver.id, recipient_id, day=day, epoch=epoch, accepted=entry["accepted"])
        result = await _award(bot, guild, evidence)
        if bridge.terminal_result(result, evidence) is None:
            raise ThanksError(UNAVAILABLE)
        entry["sent"] = True
        _save(guild.id, day, pairs)
    await bridge.notify_unlocks(bot, guild, result.get("unlockedAchievements") or ())
    return result.get("originalAwardedXp", result["awardedXp"])


class ProfileThanksButton(discord.ui.DynamicItem[discord.ui.Button], template=CUSTOM_ID + r"(?P<member>[1-9][0-9]{0,19})"):
    """Survives restarts: the custom ID names the member of the card."""

    def __init__(self, member_id):
        super().__init__(discord.ui.Button(label="Say Thanks", emoji="🙏", style=discord.ButtonStyle.secondary,
                                           custom_id=f"{CUSTOM_ID}{member_id}"))
        self.member_id = member_id

    @classmethod
    async def from_custom_id(cls, _interaction, _item, match):
        return cls(int(match["member"]))

    async def callback(self, interaction):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return await interaction.response.send_message("Use Say Thanks on the server.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            xp = await send(interaction.client, interaction.guild, interaction.user, self.member_id)
            text = (f"🙏 Thanks sent to <@{self.member_id}>." + (f" **+{xp} XP** for you." if xp else "")
                    + " You can thank each member once a day.")
        except ThanksError as exc:
            text = str(exc)
        except Exception as exc:
            log.warning("Profile thanks failed guild=%s error=%s", interaction.guild.id, type(exc).__name__)
            text = UNAVAILABLE
        await interaction.followup.send(text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


def view(guild_id, member_id):
    """The button for this member's card, or None while Say Thanks is off."""
    if bridge.cutover(guild_id) is None:
        return None
    result = discord.ui.View(timeout=None)
    result.add_item(ProfileThanksButton(member_id))
    return result


def shown(message):
    """Whether a posted card already has the button."""
    return any((getattr(item, "custom_id", None) or "").startswith(CUSTOM_ID)
               for row in message.components for item in getattr(row, "children", ()))
