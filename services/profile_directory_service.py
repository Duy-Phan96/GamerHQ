"""Opt-in public profile cards. No role, Progression or Skill writes."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from weakref import WeakValueDictionary

import discord

from database import db, member_profiles as store, tenants
from services import profile_thanks
from services.member_profile_service import project_public_gaming
from services.profile_directory_policy import CARD_LINE, MARKER_PREFIX, check_candidate, verify_read_only
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
_locks = WeakValueDictionary()
NO_MENTIONS = discord.AllowedMentions.none()


class DirectoryError(ValueError):
    """A safe, user-facing directory refusal."""


def member_lock(guild_id, member_id):
    return _locks.setdefault((guild_id, member_id), asyncio.Lock())


def actor(interaction):
    guild, user = interaction.guild, interaction.user
    if (guild is None or not isinstance(user, discord.Member)
            or user.guild.id != guild.id or user.bot):
        raise DirectoryError("Use your own member account inside GamerHQ.")
    tenants.require_guild(guild.id)
    routes = getattr(interaction.client, "guild_routes", None)
    if routes is not None:
        from services.tenant_routing import verified_actor
        if verified_actor(guild, user) is None:
            raise DirectoryError("Your server membership could not be verified.")
    else:
        primary = getattr(interaction.client, "legacy_guild_id", None)
        if primary is not None and primary != guild.id:
            raise DirectoryError("This server is unavailable.")
    return guild, user.id


def membership_epoch(member):
    # The join timestamp is operational membership evidence, not public consent.
    joined = member.joined_at
    if joined is None:
        raise DirectoryError("Current membership could not be verified.")
    return joined.isoformat()


async def fresh_member(guild, member_id):
    tenants.require_guild(guild.id)
    member = await guild.fetch_member(member_id)
    if (member.id != member_id or member.guild.id != guild.id or member.bot):
        raise DirectoryError("Current membership could not be verified.")
    membership_epoch(member)
    return member


def current_record(member, record):
    current = store.get(member.guild.id, member.id)
    if (record["guild_id"] != member.guild.id or record["member_id"] != member.id
            or current is None or current["marker"] != record["marker"]
            or current["revision"] != record["revision"]
            or current["membership_epoch"] != membership_epoch(member)):
        raise store.ProfileConflict("Profile or membership changed; reopen Update Profile.")
    return current


def _bounded(value, limit):
    # Prevent mention/timestamp/channel markup; escape Markdown. Count UTF-16
    # units after escaping, not input characters, and never split a surrogate.
    value = discord.utils.escape_markdown(value.replace("<", "‹"))
    value = value.replace("@", "@\u200b")
    result, units = [], 0
    for char in value:
        width = 2 if ord(char) > 0xFFFF else 1
        if units + width > limit:
            break
        result.append(char)
        units += width
    return "".join(result)


def render(member, record):
    if (member.id != record["member_id"] or member.guild.id != record["guild_id"]):
        raise DirectoryError("Profile identity does not match.")
    tenants.require_guild(member.guild.id)
    # Simplified member card: pressing "Show on member card" shares the whole
    # preview (About Me, games, platforms, member since). The private preview
    # is still the exact consent artifact; nothing is posted without it.
    fields = set(store.FIELDS)
    # The clickable mention is the name (owner feedback 2026-12-17: a title with
    # the same name looked doubled, and the username is not wanted). It opens
    # the Discord profile and never pings in an embed.
    embed = discord.Embed(description=f"<@{member.id}>\n{CARD_LINE}")
    avatar = member.display_avatar.url
    if avatar:
        embed.set_thumbnail(url=str(avatar))
    if record["about"]:
        embed.add_field(name="About Me", value=_bounded(record["about"], 1024), inline=False)
    gaming = project_public_gaming(member, fields)
    for key, label in (("games", "Games"), ("platforms", "Platforms")):
        values = gaming[key]
        if values:
            # Preview and public card use exactly the same bounded projection.
            shown = []
            for value in values:
                candidate = ", ".join((*shown, _bounded(value, 1024)))
                remaining = len(values) - len(shown) - 1
                suffix = f" · +{remaining} more" if remaining else ""
                if len((candidate + suffix).encode("utf-16-le")) // 2 > 1024:
                    break
                shown.append(_bounded(value, 1024))
            remaining = len(values) - len(shown)
            summary = ", ".join(shown)
            if remaining:
                summary += f" · +{remaining} more" if shown else f"{remaining} selected"
            embed.add_field(name=label, value=summary, inline=False)
    for key, label in (("interests", "Interests"), ("looking_for", "Looking For")):
        if record[key]:
            embed.add_field(name=label, value=_bounded(record[key], 1024), inline=False)
    if "member_since" in fields:
        embed.add_field(name="Member Since", value=discord.utils.format_dt(member.joined_at, "D"), inline=False)
    # No footer (owner wish 2026-12-17): identity is the stored message ID plus
    # the member line; older cards keep their legacy marker until re-rendered.
    # All individual fields are bounded; also fail closed on total Discord size.
    strings = [embed.title, embed.description, embed.footer.text]
    strings.extend(item for field in embed.fields for item in (field.name, field.value))
    if sum(len(item.encode("utf-16-le")) // 2 for item in strings if item) > 6000:
        raise DirectoryError("Profile is too long; shorten the text.")
    return embed


def is_card(embed, record):
    """The bot's card for this record: legacy footer marker or the member line."""
    footer = getattr(getattr(embed, "footer", None), "text", None)
    if footer:
        return footer == MARKER_PREFIX + record["marker"]
    return embed.description == f"<@{record['member_id']}>\n{CARD_LINE}"


def digest(embed):
    return hashlib.sha256(json.dumps(embed.to_dict(), sort_keys=True,
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def _mapping(guild, kind, name):
    raw = db.get_setting(f"managed_{kind}:{guild.id}:{name}")
    if not raw or not raw.isdecimal() or int(raw) <= 0:
        raise DirectoryError("Member cards are not set up yet. Ask staff to run server setup or repair.")
    return int(raw)


async def directory(guild):
    """Resolve the current admitted, freshly fetched directory and permission policy."""
    tenants.require_guild(guild.id)
    cid, parent_id = _mapping(guild, "channel", "membercards"), _mapping(guild, "category", "community")
    channel = await guild.fetch_channel(cid)
    parent = await guild.fetch_channel(parent_id)
    if (not isinstance(channel, discord.TextChannel) or channel.id != cid
            or not isinstance(parent, discord.CategoryChannel) or parent.id != parent_id):
        raise DirectoryError("The directory identity needs manual review.")
    check_candidate(guild, channel, parent)
    if guild.me is None:
        raise DirectoryError("The bot membership is unavailable.")
    bot = await guild.fetch_member(guild.me.id)
    if bot.guild.id != guild.id or bot.id != guild.me.id:
        raise DirectoryError("The bot membership is unavailable.")
    verify_read_only(channel, bot)
    return channel


async def exact_message(guild, channel, record):
    """Fetch only the known message; never search by name, content or history."""
    mid = record["message_id"]
    if mid is None:
        return None
    if (channel.id != record["channel_id"] or channel.guild.id != guild.id
            or record["guild_id"] != guild.id or guild.me is None):
        raise DirectoryError("The saved profile binding needs manual review.")
    try:
        message = await channel.fetch_message(mid)
    except discord.NotFound as exc:
        # Unknown Message in the verified channel, not an inaccessible channel.
        if exc.code == 10008:
            return None
        raise
    if (message.id != mid or message.channel.id != channel.id
            or message.guild is None or message.guild.id != guild.id
            or message.author.id != guild.me.id or len(message.embeds) != 1
            or not is_card(message.embeds[0], record)):
        raise DirectoryError("The saved profile message needs manual review.")
    return message


async def preview(interaction, record):
    guild, member_id = actor(interaction)
    member = await fresh_member(guild, member_id)
    record = current_record(member, record)
    if record["state"] not in ("draft", "published"):
        raise DirectoryError("A previous publication needs staff review. Do not retry.")
    channel = await directory(guild)
    if record["channel_id"] is not None and record["channel_id"] != channel.id:
        raise DirectoryError("The directory binding changed. Ask staff for help.")
    if not channel.permissions_for(member).view_channel:
        raise DirectoryError("You cannot view the member cards channel.")
    embed = render(member, record)
    return embed, channel.id, digest(embed)


def _mark_uncertain(intent):
    try:
        store.needs_review(intent)
    except Exception as exc:
        # The persisted pending intent is itself fail-closed after a crash.
        log.warning("Profile intent needs review (%s)", type(exc).__name__)


async def publish(interaction, record, channel_id, approved_digest):
    guild, member_id = actor(interaction)
    async with member_lock(guild.id, member_id):
        channel = await directory(guild)
        if channel.id != channel_id:
            raise DirectoryError("The directory changed. Preview the profile again.")
        member = await fresh_member(guild, member_id)
        record = current_record(member, record)
        if record["state"] not in ("draft", "published"):
            raise DirectoryError("A previous publication needs staff review. Do not retry.")
        if record["channel_id"] is not None and record["channel_id"] != channel.id:
            raise DirectoryError("The saved directory binding needs manual review.")
        existing = await exact_message(guild, channel, record)
        # Re-fetch the member after the network preflight. Compare the full
        # projection, so changes to native fields invalidate consent as well.
        member = await fresh_member(guild, member_id)
        record = current_record(member, record)
        if (_mapping(guild, "channel", "membercards") != channel.id
                or _mapping(guild, "category", "community") != channel.category_id
                or not channel.permissions_for(member).view_channel):
            raise DirectoryError("Directory access changed. Preview the profile again.")
        embed = render(member, record)
        if digest(embed) != approved_digest:
            raise DirectoryError("Your profile changed. Preview it again before publishing.")
        await _post(guild, channel, record, embed, approved_digest, existing)


async def _post(guild, channel, record, embed, approved_digest, existing):
    """Create or edit the one card under a durable intent (caller holds the lock)."""
    intent = store.start_publish(record, channel.id, approved_digest,
                                 missing=existing is None and record["message_id"] is not None)
    try:
        # None while Say Thanks is off, which also removes an earlier button.
        view = profile_thanks.view(guild.id, record["member_id"])
        if existing is None:
            message = await channel.send(embed=embed, view=view, allowed_mentions=NO_MENTIONS)
        else:
            message = await existing.edit(embed=embed, view=view, allowed_mentions=NO_MENTIONS)
        if (message.channel.id != channel.id or message.guild is None
                or message.guild.id != guild.id or message.author.id != guild.me.id
                or (existing is not None and message.id != existing.id)
                or len(message.embeds) != 1
                or not is_card(message.embeds[0], record)):
            raise DirectoryError("Discord returned an unexpected message identity.")
        store.finish_publish(intent, message.id)
    except discord.Forbidden:
        store.refused_publish(intent)
        raise DirectoryError("Discord denied publication. Ask staff to review permissions.") from None
    except (Exception, asyncio.CancelledError) as exc:
        _mark_uncertain(intent)
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise DirectoryError("Publication could not be confirmed. Ask staff for review; do not retry.") from None


async def sync_card(guild, member_id):
    """Automatic member card (owner decision 2026-12-16): every non-bot member has one.

    Creates or refreshes the card only when its rendered content or its Say
    Thanks button changed. Never
    retries an uncertain earlier write (state publishing/withdrawing/review).
    Returns "created", "updated", "unchanged", "skipped" or "review".
    """
    tenants.require_guild(guild.id)
    async with member_lock(guild.id, member_id):
        member = await fresh_member(guild, member_id)
        epoch = membership_epoch(member)
        record = store.ensure(guild.id, member_id, epoch)
        if record["membership_epoch"] is None:
            record = store.renew_membership(record, epoch)
        if record["membership_epoch"] != epoch:
            return "skipped"  # An older membership still needs departure cleanup.
        if record["state"] not in ("draft", "published"):
            return "review"
        channel = await directory(guild)
        if record["channel_id"] is not None and record["channel_id"] != channel.id:
            return "review"
        embed = render(member, record)
        approved = digest(embed)
        existing = await exact_message(guild, channel, record)
        if existing is not None and record["state"] == "published" and record["consent_digest"] == approved \
                and profile_thanks.shown(existing) == (profile_thanks.view(guild.id, member_id) is not None):
            return "unchanged"
        created = existing is None
        await _post(guild, channel, record, embed, approved, existing)
        return "created" if created else "updated"


def published_card(member):
    """Another member's current public card for /profile member:<name>.

    Only a card that is already posted in #membercards for the current
    membership is shown, so the private reply never reveals more than the
    public card. Returns (embed, link) or None.
    """
    try:
        if member.bot:
            return None
        guild = member.guild
        record = store.get(guild.id, member.id)
        if (record is None or record["state"] != "published" or record["message_id"] is None
                or record["channel_id"] is None or record["membership_epoch"] != membership_epoch(member)):
            return None
        link = f"https://discord.com/channels/{guild.id}/{record['channel_id']}/{record['message_id']}"
        return render(member, record), link
    except Exception as exc:
        log.debug("Member card lookup skipped (%s)", type(exc).__name__)
        return None


async def card_link(guild, member_id):
    """The member's own current card, for a private preview."""
    record = store.get(guild.id, member_id)
    if record is None or record["state"] != "published" or record["message_id"] is None:
        return None
    return f"https://discord.com/channels/{guild.id}/{record['channel_id']}/{record['message_id']}"


async def _withdraw(guild, record):
    # Withdrawal does not require the directory's posting permissions to remain
    # valid. The original, exact channel and message still need ownership proof.
    if record["state"] == "draft":
        return
    if record["state"] not in ("published", "review", "publishing", "withdrawing") or record["message_id"] is None:
        raise DirectoryError("The prior operation needs staff review before withdrawal.")
    cid = _mapping(guild, "channel", "membercards")
    if record["channel_id"] != cid:
        raise DirectoryError("The directory binding changed. Staff must review the original card.")
    channel = await guild.fetch_channel(cid)
    if not isinstance(channel, discord.TextChannel) or channel.id != cid or channel.guild.id != guild.id:
        raise DirectoryError("The original directory needs manual review.")
    message = await exact_message(guild, channel, record)
    intent = store.start_withdraw(record)
    try:
        if message is not None:
            try:
                await message.delete()
            except discord.NotFound as exc:
                if exc.code != 10008:
                    raise
        store.finish_withdraw(intent)
    except discord.Forbidden:
        store.refused_withdraw(intent, record["state"])
        raise DirectoryError("Discord denied withdrawal. The card was not confirmed removed.") from None
    except (Exception, asyncio.CancelledError) as exc:
        _mark_uncertain(intent)
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise DirectoryError("Withdrawal could not be confirmed. Ask staff for review.") from None


async def withdraw(interaction, record):
    guild, member_id = actor(interaction)
    async with member_lock(guild.id, member_id):
        member = await fresh_member(guild, member_id)
        await _withdraw(guild, current_record(member, record))


async def departure(guild, member_id, *, expected_epoch=None):
    """Trusted departure or exact bounded membership reconciliation; no republish."""
    tenants.require_guild(guild.id)
    async with member_lock(guild.id, member_id):
        record = store.get(guild.id, member_id)
        if record is None or record["membership_epoch"] is None:
            return
        if expected_epoch is not None and record["membership_epoch"] != expected_epoch:
            return  # The observed membership was replaced while checking it.
        record = store.scrub_departed(record)
        try:
            await _withdraw(guild, record)
        except (DirectoryError, ServerMessageError, discord.HTTPException, store.ProfileConflict) as exc:
            current = store.get(guild.id, member_id)
            if current is not None and current["state"] == "published":
                store.flag_review(current)
            log.warning("Departed member's directory card requires review: guild=%s member=%s (%s)",
                        guild.id, member_id, type(exc).__name__)


async def open_draft(interaction):
    return await load_draft(*actor(interaction))


async def load_draft(guild, member_id):
    """The member's own record for the current membership. The caller verified the member."""
    member = await fresh_member(guild, member_id)
    epoch = membership_epoch(member)
    record = store.ensure(guild.id, member_id, epoch)
    if record["membership_epoch"] not in (None, epoch):
        await departure(guild, member_id, expected_epoch=record["membership_epoch"])
    async with member_lock(guild.id, member_id):
        # Refresh both ownership and membership inside the same lock.
        member = await fresh_member(guild, member_id)
        epoch = membership_epoch(member)
        record = store.get(guild.id, member_id)
        if record["membership_epoch"] is None:
            record = store.renew_membership(record, epoch)
        if record["membership_epoch"] != epoch:
            raise DirectoryError("Membership changed. Reopen Update Profile.")
        return record


async def save_text(interaction, record, values):
    return await save_member_text(*actor(interaction), record, values)


async def save_member_text(guild, member_id, record, values):
    async with member_lock(guild.id, member_id):
        member = await fresh_member(guild, member_id)
        return store.save_text(current_record(member, record), **values)


async def save_fields(interaction, record, values):
    guild, member_id = actor(interaction)
    async with member_lock(guild.id, member_id):
        member = await fresh_member(guild, member_id)
        return store.save_fields(current_record(member, record), values)


async def delete_draft(interaction, record):
    guild, member_id = actor(interaction)
    async with member_lock(guild.id, member_id):
        member = await fresh_member(guild, member_id)
        return store.delete_draft(current_record(member, record))
