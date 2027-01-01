"""The member's own invite link for friends and its numbers (services/friend_invites.py)."""
import time

import discord

from hosts.gamerhq.public_api import Refused
from services import friend_invites
from services.server_service import ServerMessageError
from services.streamer_invites import LinksFull


async def read(guild, member, _body):
    return {"available": friend_invites.is_enabled(guild.id), **friend_invites.status(guild, member.id)}


async def save(guild, member, body):
    """Creates the link once; asking again answers with the same one."""
    if body != {}:
        raise Refused(400, "invalid", "This change is not valid.")
    if not friend_invites.is_enabled(guild.id):
        raise Refused(409, "not_open", "Friend links are not open right now.")
    try:
        await friend_invites.create(guild, member, time.time())
    except LinksFull:
        raise Refused(409, "links_full", "There is no room for another invite link right now.") from None
    except (ServerMessageError, discord.HTTPException):
        raise Refused(503, "unavailable", "Discord did not create the link. Try again in a moment.") from None
    return await read(guild, member, None)
