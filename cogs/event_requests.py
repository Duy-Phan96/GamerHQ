"""From a confirmed event request to a hosted event: link both and hand the event to its host."""
import logging

import discord

from database import db
from services import ticket_service as tickets

log = logging.getLogger(__name__)


async def finish_request(interaction, event, request):
    """After the event team created the event. Returns (event, note for the event team).

    The event exists already, so nothing here may fail the creation.
    """
    from cogs.event_manager import call
    guild = interaction.guild
    if request.get("request_id"):
        # From now on the event counts for the host's limit, not the open request.
        db.set_setting(tickets.request_event_key(guild.id, request["request_id"]), event["id"])
    if not request.get("host") or str(request["host"]) == event.get("ownerId"):
        return event, ""
    try:
        event = (await call(interaction, "official-reassign", {
            "eventId": event["id"], "revision": event["revision"], "organizerId": str(request["host"])}))["event"]
    except Exception as error:
        log.warning("Event not handed to its host guild=%s (%s)", guild.id, type(error).__name__)
        return event, " The host could not be set. Open the event and use **Assign Organizer**."
    item = tickets.get(request["request_id"]) if request.get("request_id") else None
    channel = guild.get_channel(item["channel_id"]) if item and item.get("channel_id") else None
    if channel is not None:
        try:
            await channel.send(
                f"✅ <@{request['host']}> Your event is confirmed and you are the host. Change it or invite players "
                "under **My Events** → **Official Events**.",
                allowed_mentions=discord.AllowedMentions(everyone=False, roles=False,
                                                         users=[discord.Object(int(request["host"]))]))
        except discord.HTTPException:
            log.warning("Event request ticket not informed guild=%s ticket=%s", guild.id, item["id"])
    return event, f" <@{request['host']}> is the host now."
