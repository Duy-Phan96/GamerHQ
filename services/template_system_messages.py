"""Owner-reviewed native Discord system-message destination for a template.

Do not change notification flags, rules, Community settings or channel ACLs.
No deletion is authorized by this operation.
"""
import asyncio

import discord

from database import db, tenants
from services.server_service import ServerMessageError
from services import structure_adoption_service as structure
from services.shared_event_category import owned_ids, is_skill_channel
from services.channel_change_service import removed
from services.guild_channels import fetch_channels as _fetch_guild_channels

_locks = {}


async def _authority(guild, owner, client):
    tenants.require_guild(guild.id)
    if owner.id != guild.owner_id:
        raise ServerMessageError("Only the server owner can review system messages.")
    fresh = await client.fetch_guild(guild.id)
    if fresh.id != guild.id or fresh.owner_id != owner.id:
        raise ServerMessageError("Server ownership changed. Reopen setup.")
    # discord.py 2.7.1 fetch_guild returns a Guild without populated channel
    # cache. Its system_channel property can therefore return None even when
    # Discord reports a non-null system_channel_id. Read the stored REST ID;
    # reject an unknown library shape rather than guessing that it is unset.
    if not hasattr(fresh, "_system_channel_id"):
        raise ServerMessageError("System message destination could not be verified.")
    ident = fresh._system_channel_id
    flags = fresh.system_channel_flags.value
    if ((ident is not None and (type(ident) is not int or ident <= 0))
            or type(flags) is not int or flags < 0):
        raise ServerMessageError("System message settings could not be verified.")
    return ident, flags


async def _review(guild, owner, client, template):
    from services.server_templates import TEMPLATES
    if template not in TEMPLATES or not template.system_message_channel:
        raise ServerMessageError("This template has no system message destination.")
    before, flags = await _authority(guild, owner, client)
    name = template.system_message_channel
    raw = db.get_setting(f"managed_channel:{guild.id}:{name}")
    parent_raw = db.get_setting(f"managed_category:{guild.id}:community")
    if (removed(guild, name) or not raw or not str(raw).isdecimal()
            or not parent_raw or not str(parent_raw).isdecimal()
            or db.get_setting(f"managed_category_removed:{guild.id}:community") == "1"):
        raise ServerMessageError("Finish or review the Community channel setup first.")
    inventory = await _fetch_guild_channels(guild)
    if len(inventory) > 600 or any(ch.guild.id != guild.id for ch in inventory):
        raise ServerMessageError("Channel inventory could not be verified.")
    matches = [ch for ch in inventory if ch.id == int(raw)]
    parents = [ch for ch in inventory if ch.id == int(parent_raw)]
    if len(matches) != 1 or len(parents) != 1:
        raise ServerMessageError("The mapped Community destination is missing or ambiguous.")
    channel, parent = matches[0], parents[0]
    if (not isinstance(channel, discord.TextChannel) or channel.is_nsfw()
            or not isinstance(parent, discord.CategoryChannel)
            or channel.category_id != parent.id
            or structure.channel_mapping(guild, channel.id) != name
            or structure.category_mapping(guild, parent.id) != "community"
            or is_skill_channel(channel, owned_ids(guild))
            or not channel.permissions_for(guild.default_role).view_channel
            or not channel.permissions_for(guild.default_role).read_message_history
            or not parent.permissions_for(guild.default_role).view_channel):
        raise ServerMessageError("System messages need a verified public Community text channel.")
    if not guild.me:
        raise ServerMessageError("Host membership could not be verified.")
    member = await guild.fetch_member(guild.me.id)
    if (member.id != guild.me.id or member.guild.id != guild.id
            or not member.guild_permissions.manage_guild):
        raise ServerMessageError("The Host needs Manage Server to update system messages.")
    old = [ch for ch in inventory if ch.id == before]
    if before is not None and len(old) != 1:
        raise ServerMessageError("Current system message channel could not be verified.")
    return {"guild": guild.id, "actor": owner.id, "template": template.key,
            "before": before, "target": channel.id, "flags": flags,
            "beforeName": old[0].name if old else None, "targetName": channel.name}, channel


async def review(guild, owner, client, template):
    plan, _ = await _review(guild, owner, client, template)
    return plan


async def confirm(guild, owner, client, template, plan):
    async with _locks.setdefault(guild.id, asyncio.Lock()):
        current, channel = await _review(guild, owner, client, template)
        if current != plan:
            raise ServerMessageError("System message settings changed. Open a fresh review.")
        if current["before"] == current["target"]:
            return False
        await guild.edit(system_channel=channel, reason="Owner-confirmed GamerHQ template system messages")
        ident, flags = await _authority(guild, owner, client)
        if ident != current["target"] or flags != current["flags"]:
            raise ServerMessageError("System message update was not fully verified. Reopen review; do not retry blindly.")
        return True
