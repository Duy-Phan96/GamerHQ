"""Read-only #membercards policy, with no grants to unrelated roles/channels."""
from __future__ import annotations

import discord

from database import db, tenants
from services.server_service import ServerMessageError

MARKER_PREFIX = "GamerHQ · Profile · "  # legacy visible footer (cards before 2026-12-17)
CARD_LINE = "GamerHQ Member Profile"
POSTING = (
    "send_messages", "send_messages_in_threads", "create_public_threads",
    "create_private_threads", "add_reactions",
)


def staff_target(guild, target):
    from services.onboarding_service import is_staff
    return (target in guild.roles and is_staff(target)) or (
        isinstance(target, discord.Member) and any(is_staff(role) for role in target.roles)
    )


def protected_profile_message(message):
    # Protect even an unconfirmed card left behind by a lost send response.
    # This is an exclusion, not proof of ownership for editing/deletion.
    return any(
        (getattr(getattr(embed, "footer", None), "text", None) or "").startswith(MARKER_PREFIX)
        or (getattr(embed, "description", None) or "").endswith("\n" + CARD_LINE)
        for embed in message.embeds
    )


def _public_default(guild, resource):
    base = discord.Permissions(guild.default_role.permissions.value)
    allow, deny = resource.overwrites_for(guild.default_role).pair()
    base.handle_overwrite(allow.value, deny.value)
    return not base.administrator and base.view_channel and base.read_message_history


def check_candidate(guild, channel, category, *, allow_unmapped=False):
    """Refuse stale, private, ambiguous or Skill-owned directory identities."""
    from services.channel_change_service import removed
    from services.shared_event_category import owned_ids, is_skill_channel, configured_parents

    tenants.require_guild(guild.id)
    if removed(guild, "membercards"):
        raise ServerMessageError("#membercards was removed; review its mapping.")
    if (channel.guild.id != guild.id or category.guild.id != guild.id
            or channel.category_id != category.id):
        raise ServerMessageError("#membercards must be in the reviewed COMMUNITY category.")
    expected = (("managed_channel", "membercards", channel.id),
                ("managed_category", "community", category.id))
    with db.connect() as conn:
        for prefix, name, ident in expected:
            key = f"{prefix}:{guild.id}:{name}"
            row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            if (row and row["value"] != str(ident)) or (row is None and not allow_unmapped):
                raise ServerMessageError("Directory mapping needs manual review.")
            if row is None:
                from services.onboarding_service import alias
                resource = channel if prefix == "managed_channel" else category
                if alias(resource.name) != name:
                    raise ServerMessageError("Unmapped directory identity requires manual review.")
            conflicts = conn.execute(
                "SELECT key FROM settings WHERE key LIKE ? AND value=? AND key<>?",
                (f"{prefix}:{guild.id}:%", str(ident), key),
            ).fetchone()
            if conflicts:
                raise ServerMessageError("Conflicting directory resource mappings.")
        if conn.execute("SELECT 1 FROM games WHERE channel_id=?", (channel.id,)).fetchone():
            raise ServerMessageError("A game channel cannot be the member directory.")
    owned = owned_ids(guild)
    if is_skill_channel(channel, owned) or category.id in owned | configured_parents(guild):
        raise ServerMessageError("A Skill resource cannot be the member directory.")
    for resource in (category, channel):
        if not _public_default(guild, resource):
            raise ServerMessageError("Private directory resources require manual review.")


def directory_overwrites(channel):
    """Deny ordinary posting; preserve unrelated custom and staff permissions."""
    guild = channel.guild
    parent = getattr(channel, "category", None)
    if getattr(channel, "id", None):
        if parent is None:
            raise ServerMessageError("#membercards must belong to COMMUNITY.")
        check_candidate(guild, channel, parent, allow_unmapped=True)
    elif parent is not None and not _public_default(guild, parent):
        raise ServerMessageError("Refusing to expose a private directory.")
    result = {target: discord.PermissionOverwrite.from_pair(*value.pair())
              for target, value in channel.overwrites.items()}
    for target in set(result) | {guild.default_role}:
        if (guild.me is not None and target.id == guild.me.id) or staff_target(guild, target):
            continue
        overwrite = result.setdefault(target, discord.PermissionOverwrite())
        for name in POSTING:
            setattr(overwrite, name, False)
        if target == guild.default_role:
            overwrite.view_channel = True
            overwrite.read_message_history = True
    if guild.me is not None:
        bot = result.setdefault(guild.me, channel.overwrites_for(guild.me))
        bot.view_channel = bot.read_message_history = bot.send_messages = bot.embed_links = True
    return result


def verify_read_only(channel, bot):
    guild = channel.guild
    everyone = channel.permissions_for(guild.default_role)
    if (everyone.administrator or not everyone.view_channel or not everyone.read_message_history
            or any(getattr(everyone, name) for name in POSTING)):
        raise ServerMessageError("#membercards is not a public read-only directory.")
    for target, overwrite in channel.overwrites.items():
        if target.id == bot.id or staff_target(guild, target):
            continue
        if any(getattr(overwrite, name) is True for name in POSTING):
            raise ServerMessageError("An ordinary role/member can still post in #membercards.")
    rights = channel.permissions_for(bot)
    if not all(getattr(rights, name) for name in (
        "view_channel", "read_message_history", "send_messages", "embed_links"
    )):
        raise ServerMessageError("The bot lacks directory posting permissions.")
