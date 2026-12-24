"""Announce a public event in #events, next to its card (separate from #announcements).

The event team presses **Announce Event** in the event menu. The bot prepares
the text and shows a private preview in the Staff ``server-log``; like release
announcements, the server owner can **Edit**, **Send** or **Skip** it. Nothing
is posted publicly without that Send. One preview per event session.

Until 2026-12-22 these posts had their own #event-announcements channel; it was
merged into #events and is never created again.
"""
from __future__ import annotations

import discord

from database import tenants

CHANNEL = "public-events"  # Logical key of #events.


def channel_overwrites(guild, current):
    """Members read and react; only the bot posts. Unrelated overwrites are kept."""
    rights = dict(current)
    everyone = rights.get(guild.default_role, discord.PermissionOverwrite())
    everyone.update(view_channel=True, read_message_history=True, send_messages=False,
                    create_public_threads=False, create_private_threads=False)
    rights[guild.default_role] = everyone
    bot = rights.get(guild.me, discord.PermissionOverwrite())
    bot.update(view_channel=True, send_messages=True, embed_links=True, read_message_history=True)
    rights[guild.me] = bot
    return rights


def _safe(value, limit):
    return discord.utils.escape_mentions(str(value or "")).replace("\n---", "\n—")[:limit]


def post_id(guild_id, event_id, start_at):
    from services.public_event_cards import card_token
    return f"event-{card_token(guild_id, event_id)[:16]}-{start_at}"


def text(guild, state, start_at, place=None, card_url=None):
    config = state["config"]
    title = _safe(config.get("name"), 180).replace("\n", " ")
    lines = []
    if config.get("description"):
        lines += [_safe(config["description"], 2500), ""]
    repeat = " · every week" if config.get("kind") == "recurring" else ""
    lines.append(f"🗓️ **When:** <t:{start_at}:F> (<t:{start_at}:R>){repeat}")
    lines.append("-# Shown in your own time zone.")
    if place is not None:
        lines.append(f"🔊 **Where:** <#{place.id}>")
    from services import event_cohosts
    hosts = event_cohosts.mentions(state.get("ownerId"), event_cohosts.get(guild.id, state["id"]) if guild is not None else ())
    if hosts:
        lines.append(f"👤 **{'Host' if len(hosts) == 1 else 'Hosts'}:** {', '.join(hosts)}")
    if config.get("game"):
        lines.append(f"🎮 **Game:** {_safe(config['game'], 100)}")
    from services import event_languages
    spoken = event_languages.label(event_languages.for_state(guild.id, state)) if guild is not None else ""
    if spoken:
        lines.append(f"💬 **Language:** {spoken}")
    if card_url:
        lines += ["", f"👉 [Open the event]({card_url}) to join and get a reminder."]
    return f"---\nchannel: {CHANNEL}\n---\n# 📣 {title}\n\n" + "\n".join(lines) + "\n"


async def announce(interaction, state):
    from services import bot_posts, event_reminders, event_voice_place
    guild = interaction.guild
    tenants.require_guild(guild.id)
    if state.get("status") != "active" or state["config"].get("visibility") != "public":
        raise ValueError("Only active public events can be announced.")
    start_at = (state.get("nextSession") or {}).get("startAt")
    if type(start_at) is not int:
        raise ValueError("This event has no upcoming session to announce.")
    if bot_posts.target_channel(guild, CHANNEL) is None:
        raise ValueError("The bot can't post in #events. Ask the owner to review its permissions.")
    place = event_voice_place.resolve(guild, state["id"])
    body = text(guild, state, start_at, place, event_reminders.public_card_url(guild, state["id"]))
    preview = await bot_posts.offer_event(guild, post_id(guild.id, state["id"], start_at), body)
    if preview is None:
        return await interaction.followup.send("An announcement for this session was already prepared. "
                                               "Check the Staff server-log.", ephemeral=True)
    await interaction.followup.send(f"✅ Preview ready in the Staff server-log: {preview.jump_url}\n"
                                    "The server owner can edit it there and press **Send**.", ephemeral=True)
