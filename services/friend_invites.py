"""Own invite link for every member (owner 2026-12-30): bring friends and see how many stay.

Off until an administrator turns it on under ``/server manage`` → Members → **Friend Links**.
Counting, the seven-day check and the store are shared with ``services/streamer_invites.py``.

The member sees numbers, never names. Returning members, bots and Discord accounts younger than
30 days do not count. A friend's ID is stored until they leave, at most seven days. When the
owner of a link leaves, their link and its numbers are deleted. Discord allows 1,000 invites per
server; friend links stop at ``LIMIT``, so the team and the streamers always get theirs.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace

import discord

from services import minigame_achievements, streamer_invites as invites
from services.server_service import ServerMessageError
from services.streamer_invites import FRIEND

log = logging.getLogger(__name__)
LIMIT = 900


def is_enabled(guild_id):
    return invites.is_enabled(SimpleNamespace(id=int(guild_id)), FRIEND)


def _own(data, member_id):
    return {code: entry for code, entry in data.items()
            if invites.kind_of(entry) == FRIEND and entry['streamer'] == member_id}


def status(guild, member_id):
    """What the member may know: the link, if there is one, and three numbers."""
    code = next((code for code, entry in _own(invites.load(guild), member_id).items() if not entry.get('gone')), None)
    row = invites.totals(guild, kind=FRIEND).get(member_id, {})
    return {'url': f'https://discord.gg/{code}' if code else None, 'joined': row.get('joined', 0),
            'stayed': row.get('stayed', 0), 'open': row.get('waiting', 0)}


async def create(guild, member, now):
    await invites.link_for(guild, member, now, FRIEND, limit=LIMIT)
    return status(guild, member.id)


def links(guild):
    return sum(invites.kind_of(entry) == FRIEND and not entry.get('gone') for entry in invites.load(guild).values())


# ---------------------------------------------------------------- members who leave

async def forget(guild, member_id):
    """Delete the links of a member who left, in Discord and here."""
    if not _own(invites.load(guild), member_id):
        return False
    async with invites.lock(guild.id):
        data = invites.load(guild)
        own = _own(data, member_id)
        for invite in await guild.invites():
            if invite.code in own:
                try:
                    await invite.delete(reason='GamerHQ: the member left')
                except discord.NotFound:
                    pass
        invites._save(guild, {code: entry for code, entry in data.items() if code not in own})
    return True


async def forget_departed(guild):
    """Hourly: members who left while the bot was offline."""
    owners = {entry['streamer'] for entry in invites.load(guild).values() if invites.kind_of(entry) == FRIEND}
    for member_id in owners:
        if not await invites._is_member(guild, member_id):
            await forget(guild, member_id)


# ---------------------------------------------------------------- achievement

async def reward(bot, guild, now):
    """Hourly: **Bring a Friend** for everyone whose first friend stayed; repeated until Progression has it."""
    if not is_enabled(guild.id):
        return
    signal = minigame_achievements.FRIEND['condition']['signal']
    if signal not in minigame_achievements.wanted(guild.id):
        return
    done = [member_id for member_id, row in invites.totals(guild, kind=FRIEND).items() if row['stayed']
            and not any(entry.get('rewarded') for entry in _own(invites.load(guild), member_id).values())
            and await minigame_achievements.send(
                bot, guild.id, [minigame_achievements.friend_stayed(guild.id, member_id, now)])]
    if done:
        async with invites.lock(guild.id):
            data = invites.load(guild)
            for member_id in done:
                for entry in _own(data, member_id).values():
                    entry['rewarded'] = True
            invites._save(guild, data)


# ---------------------------------------------------------------- Discord

def text(own):
    return (f"# 🤝 Invite Friends\nYour own link, it never expires:\n{own['url']}\n\n"
            f"**{own['joined']}** joined · **{own['stayed']}** still here after 7 days · "
            f"**{own['open']}** in their first 7 days\n\n"
            '-# You see numbers, never names. Members who come back and Discord accounts younger than 30 days do not '
            'count. GamerHQ keeps the ID of a friend who joins for up to 7 days, to see who stays. If you leave the '
            'server, your link stops working.')


class InviteButton(discord.ui.Button):
    """In the member's own ``/profile``, only while friend links are on."""

    def __init__(self):
        super().__init__(label='Invite Friends', emoji='🤝')

    async def callback(self, interaction):
        guild = interaction.guild
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not is_enabled(guild.id):
            answer = 'Friend links are not open right now.'
        else:
            try:
                answer = text(await create(guild, interaction.user, interaction.created_at.timestamp()))
            except ServerMessageError as error:
                answer = str(error)
            except discord.HTTPException as error:
                log.warning('Friend link failed guild=%s (%s)', guild.id, type(error).__name__)
                answer = 'Discord did not create the link. Please try again in a moment.'
        await interaction.followup.send(answer, ephemeral=True)
