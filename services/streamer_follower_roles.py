"""Remove the former follower role of each streamer (owner 2026-12-30).

``🔴 Streamer • <name>`` took one of Discord's 250 role slots per streamer, although
following by role has been switched off since the Twitch beta. Nothing creates these
roles any more; **Apply Template** deletes the ones that are left. The Streamer role
itself (``🎥 Streamer``) is never touched. Following works without a role, see
``services/member_follows.py``.
"""
import logging

import discord

from database import db
from services.role_service import _safe_role

log = logging.getLogger(__name__)
PREFIX = '🔴 Streamer • '


def _roles(guild):
    return [role for role in guild.roles if role.name.startswith(PREFIX) and not role.managed]


def pending(guild):
    return [f'Roles: delete follower role {role.name} ({len(role.members)} member(s) lose it)' for role in _roles(guild)]


async def ensure(guild, changed, failed):
    """Template step. Never raises for a refused role; reports into changed/failed."""
    for role in _roles(guild):
        if role.permissions.value or not _safe_role(role, guild):
            failed.append(f'[ROLES] {role.name} has permissions or is above GamerHQ; '
                          'delete it yourself if you do not need it.')
            continue
        try:
            await role.delete(reason='GamerHQ follower roles per streamer retired')
        except discord.HTTPException:
            log.warning('Follower role not deleted guild=%s role=%s', guild.id, role.id, exc_info=True)
            failed.append(f'[ROLES] Could not delete {role.name}; check the bot role position.')
            continue
        db.clear_streamer_follower_role(guild.id, role.id)
        changed.append(f'[ROLES] Deleted follower role {role.name}')
