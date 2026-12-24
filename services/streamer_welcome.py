"""Welcome for new streamers (owner 2026-12-24).

When someone gets the Streamer role, the bot greets them in one lasting post, **New
Streamers**, in the private ``#streamer-lounge`` forum and points to ``#streamer-guide``.
Once per member, however the role was given. Streamers who already had the role when this
shipped get no late greeting. No role, channel or permission is changed.
"""
from __future__ import annotations

import asyncio

import discord

from database import db, tenants
from services import streamer_area as area

TITLE = '👋 New Streamers'
STARTER = ('# 👋 New Streamers\n\nEveryone who joins the streamer team is welcomed here. '
           'Say hi, tell us what you play and find people to stream with.')
_locks: dict[int, asyncio.Lock] = {}


def post_key(guild):
    return f'streamer_welcome_post:{guild.id}'


def done_key(member):
    return f'streamer_welcomed:{member.guild.id}:{member.id}'


def text(member):
    return (f'🎥 Welcome to the streamer team, {member.mention}!\n'
            f'Have a look around in {area._at(member.guild, area.GUIDE)} to get started. Have fun!')


async def ensure_post(guild, forum, changed=None):
    """The stored post, or a new one when there is none (or it was deleted)."""
    async with _locks.setdefault(guild.id, asyncio.Lock()):
        raw = db.get_setting(post_key(guild))
        if raw and raw.isdecimal():
            thread = guild.get_thread(int(raw)) if hasattr(guild, 'get_thread') else None
            if thread is None:
                try:
                    thread = await guild.fetch_channel(int(raw))
                except discord.NotFound:
                    thread = None
            if thread is not None and thread.parent_id == forum.id:
                return thread
        # Not the Collab tag: filtering by it must show search cards only.
        tag = next((tag for tag in forum.available_tags if tag.name == 'Growth' and not tag.moderated), None)
        created = await forum.create_thread(
            name=TITLE, content=STARTER, applied_tags=[tag] if tag else [],
            allowed_mentions=discord.AllowedMentions.none(), reason='GamerHQ welcome for new streamers')
        thread = getattr(created, 'thread', created)
        db.set_setting(post_key(guild), thread.id)
        if changed is not None:
            changed.append('[STREAMERS] ✅ Created the post "New Streamers" in #streamer-lounge')
        return thread


async def on_role(before, after):
    """Greet a member who just got the Streamer role. Returns the message or None."""
    guild = after.guild
    rid = area.role_id(guild)
    if (after.bot or not rid or not area.active(guild)
            or any(role.id == rid for role in before.roles) or not area.is_streamer(after)):
        return None
    tenants.require_guild(guild.id)
    forum = area.forum(guild)
    if forum is None or db.get_setting(done_key(after)):
        return None
    db.set_setting(done_key(after), '1')  # First, so a repeated event never greets twice.
    try:
        thread = await ensure_post(guild, forum)
        return await thread.send(content=text(after), allowed_mentions=discord.AllowedMentions(
            everyone=False, roles=False, replied_user=False, users=[after]))
    except discord.HTTPException:
        db.set_setting(done_key(after), '')
        raise
