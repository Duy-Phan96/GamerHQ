"""Applications from website visitors who are not on the server (owner 2026-12-28).

Members keep Apply as … with its private ticket. Everyone else leaves a contact: an
e-mail address, the Discord account they signed in with, or both. The staff-only message
is the only record. Nothing goes into the database, the ticket log or the bot log, so
deleting the message deletes the application. Off until the owner switches it on.
"""
import logging
import re
import time

import discord

from database import db, tenants
from services import ticket_service as tickets
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
CHANNEL_NAME = '📨・website-applications'
TOPIC = ('Applications from the website by people who are not on the server. Contact details are private: '
         'never copy them to another channel, and press Delete once they are no longer needed.')
TITLE = '# 📨 Website Application'
KEEP_DAYS = (1, 184)  # Up to six months.
EMAIL_LIMIT = 254
PER_HOUR, PER_DAY = 10, 30
_EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_{|}~-]{1,64}@(?:[A-Za-z0-9-]{1,63}\.)+[A-Za-z]{2,63}")
_DELETE_AT = re.compile(r'<t:(\d+):R>')
_accepted = {}


class TooMany(Exception):
    """The server-wide limit, or the same contact again for the same position."""


def _key(guild, name):
    tenants.require_guild(guild.id)
    return f'website_applications:{guild.id}:{name}'


def enabled(guild):
    return db.get_setting(_key(guild, 'enabled')) == '1'


def keep_days(guild):
    raw = db.get_setting(_key(guild, 'keep_days'))
    return int(raw) if raw and raw.isdecimal() else None


def valid_email(value):
    return len(value) <= EMAIL_LIMIT and _EMAIL.fullmatch(value) is not None


def saved_channel(guild):
    raw = db.get_setting(_key(guild, 'channel'))
    channel = guild.get_channel(int(raw)) if raw and raw.isdecimal() else None
    return channel if channel in guild.text_channels else None


def destination(guild):
    """The saved channel, only while nobody but Staff can see it."""
    channel = saved_channel(guild)
    if channel is None:
        raise ServerMessageError('Website applications have no channel. Run `/applications website` again.')
    tickets.check_private(channel)
    return channel


async def configure(guild, actor, on, days):
    """Owner only. Creates the private channel once, before anything is switched on."""
    tickets.recruitment_owner(guild, actor)
    if type(days) is not int or not KEEP_DAYS[0] <= days <= KEEP_DAYS[1]:
        raise ValueError(f'Choose {KEEP_DAYS[0]} to {KEEP_DAYS[1]} days.')
    if on:
        channel = saved_channel(guild)
        if channel is None:
            category = tickets.mapped(guild, 'support-tickets', True)
            # A lost answer from Discord must not lead to a second channel.
            found = [c for c in guild.text_channels if c.name == CHANNEL_NAME and category and c.category_id == category.id]
            if len(found) > 1:
                raise ServerMessageError('More than one website applications channel exists. Keep one and try again.')
            if found:
                channel = found[0]
            else:
                problem = tickets.creation_problem(guild, category)
                if problem:
                    raise ServerMessageError(problem)
                channel = await category.create_text_channel(
                    CHANNEL_NAME, topic=TOPIC, overwrites=tickets.private(guild, parent=category),
                    reason='GamerHQ private website applications')
        tickets.check_private(channel)
        db.set_setting(_key(guild, 'channel'), str(channel.id))
    db.set_setting(_key(guild, 'keep_days'), str(days))
    db.set_setting(_key(guild, 'enabled'), '1' if on else '0')


def _reserve(guild, kind, contacts):
    now = time.monotonic()
    recent = [entry for entry in _accepted.get(guild.id, ()) if entry[0] > now - 86400]
    if (len(recent) >= PER_DAY or sum(at > now - 3600 for at, _ in recent) >= PER_HOUR
            or any(keys & {(kind, contact) for contact in contacts} for _, keys in recent)):
        raise TooMany
    entry = (now, frozenset((kind, contact) for contact in contacts))
    _accepted[guild.id] = [*recent, entry]
    return entry


def _text(guild, kind, motivation, contribution, email, user_id, user_name):
    def clean(value):
        return discord.utils.escape_markdown(discord.utils.escape_mentions(value))
    lines = [f'{TITLE} · {tickets.TEAM_APPLICATIONS[kind][0]}',
             f'<@{guild.owner_id}> New application from someone without server membership. Answer them through this contact.', '']
    if email:
        lines.append(f'**E-mail:** `{email}` (not confirmed)')
    if user_id:
        lines.append(f'**Discord:** {clean(user_name) + " · " if user_name else ""}`{user_id}` (signed in)')
    delete_at = int(time.time()) + keep_days(guild) * 86400
    return '\n'.join([*lines, '', clean(tickets.application_description(kind, motivation, contribution)), '',
                      f'-# Deleted automatically <t:{delete_at}:R>, or earlier with the button.'])


async def submit(guild, kind, motivation, contribution, *, email=None, user_id=None, user_name=None):
    """Post one application. ValueError for unusable answers, TooMany for the limits."""
    channel = destination(guild)
    if keep_days(guild) is None:
        raise ServerMessageError('Website applications have no retention time.')
    text = _text(guild, kind, motivation, contribution, email, user_id, user_name)
    contacts = [value for value in (email and email.casefold(), user_id) if value]
    entry = _reserve(guild, kind, contacts)
    from cogs.website_applications import WebsiteApplicationActions
    try:
        await channel.send(content=text, view=WebsiteApplicationActions(), suppress_embeds=True,
                           allowed_mentions=discord.AllowedMentions(
                               everyone=False, roles=False, users=[discord.Object(guild.owner_id)]))
    except Exception:
        _accepted[guild.id].remove(entry)
        raise


def owns(guild, message):
    return (message.author.id == guild.me.id and str(message.channel.id) == db.get_setting(_key(guild, 'channel'))
            and (message.content or '').startswith(TITLE))


async def delete_expired(guild):
    """Delete at the time named in the message, or sooner after the owner shortened it.

    Also runs while the switch is off: what was collected still has to go in time.
    """
    channel, days = saved_channel(guild), keep_days(guild)
    if channel is None or days is None:
        return 0
    deleted, now = 0, time.time()
    async for message in channel.history(limit=None):
        if not owns(guild, message):
            continue
        promised = [int(at) for at in _DELETE_AT.findall(message.content)[-1:]]
        if now >= min([message.created_at.timestamp() + days * 86400, *promised]):
            await message.delete()
            deleted += 1
    return deleted
