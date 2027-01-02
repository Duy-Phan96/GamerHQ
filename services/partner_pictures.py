"""Official partner pictures in the deal channels. Rules: docs/PARTNERS.md, "Partner pictures".

One picture per channel at a time. Once a week the next one from the list replaces it. Picture
and link are used exactly as the partner provides them. Off until an administrator turns it on
under ``/server manage`` → **Community Features** → **Partner Pictures**.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

import discord

from database import db
from services import ad_label
from services.electricity_offer import HOUR, WEEKDAYS, weekly_slot
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)

PICTURES = json.loads((Path(__file__).resolve().parents[1] / 'data' / 'support' / 'partner-pictures.json')
                      .read_text(encoding='utf-8'))
# Channel key -> weekday. Different days, so members never find several ads at once.
DAYS = {'controller-deals': 1, 'setup-deals': 2, 'ai-tools': 3, 'electricity': 4}
# Turned on or caught up shortly before the weekly date: that post counts for the week.
MIN_GAP = 6 * 24 * 3600
# A second click or the schedule must not post while a first post is still being sent.
_lock = asyncio.Lock()


def setting_key(guild):
    return f'partner_pictures:{guild.id}'


def config(guild):
    raw = db.get_setting(setting_key(guild))
    return {'enabled': False, 'channels': {}, **(json.loads(raw) if raw else {})}


def state(guild, name):
    return {'next': 0, 'message': 0, 'posted': 0, **config(guild)['channels'].get(name, {})}


def save(guild, **changes):
    db.set_setting(setting_key(guild), json.dumps({**config(guild), **changes}))


def save_state(guild, name, **changes):
    save(guild, channels={**config(guild)['channels'], name: {**state(guild, name), **changes}})


def channel(guild, name):
    from services.support_service import resource
    try:
        return resource(guild, name)
    except ServerMessageError:  # Conflicting mapping: Server Check reports it.
        return None


def picture(guild, name):
    return PICTURES[name][state(guild, name)['next'] % len(PICTURES[name])]


def embed(item):
    card = discord.Embed(title=item['title'], url=item['link'], colour=0xFFC53D)
    card.set_image(url=item['image'])
    card.set_footer(text=item['partner'])
    return card


def message(item):
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label=f"Open {item['partner']}", url=item['link']))
    return dict(content=ad_label.PARTNER, embed=embed(item), view=view,
                allowed_mentions=discord.AllowedMentions.none())


def preview(guild):
    """The next picture of every channel, for the administrator only."""
    return dict(content=ad_label.PARTNER, embeds=[embed(picture(guild, name)) for name in DAYS],
                allowed_mentions=discord.AllowedMentions.none())


async def _post(guild, name, target, now):
    """Post the next picture, then remove the previous one."""
    from services import counting
    current = state(guild, name)
    # Reserved first: an uncertain send is not repeated.
    save_state(guild, name, posted=int(now))
    sent = await target.send(**message(picture(guild, name)))
    save_state(guild, name, message=sent.id, next=(current['next'] + 1) % len(PICTURES[name]))
    if current['message']:
        await counting.delete_message(target, current['message'])


async def turn_on(guild, now):
    """Post the first pictures; return the channel keys that did not work."""
    async with _lock:
        if config(guild)['enabled']:
            return []
        failed = []
        for name in DAYS:
            target = channel(guild, name)
            try:
                if target is None:
                    failed.append(name)
                else:
                    await _post(guild, name, target, now)
            except discord.HTTPException as error:
                log.warning('Partner picture refused guild=%s channel=%s status=%s', guild.id, name, error.status)
                failed.append(name)
        if len(failed) == len(DAYS):
            raise ServerMessageError('No picture could be posted. Check that the deal channels exist and '
                                     'GamerHQ may post there.')
        save(guild, enabled=True)
        return failed


async def turn_off(guild):
    from services import counting
    async with _lock:
        save(guild, enabled=False)
        for name in DAYS:
            old, target = state(guild, name)['message'], channel(guild, name)
            save_state(guild, name, message=0)
            if old and target is not None:
                await counting.delete_message(target, old)


def due(guild, name, now):
    return weekly_slot(now, DAYS[name]) - state(guild, name)['posted'] >= MIN_GAP


async def send_due(guild, now):
    """Weekly posts; one channel that fails does not stop the others."""
    async with _lock:
        if not config(guild)['enabled']:
            return 0
        sent = 0
        for name in DAYS:
            target = channel(guild, name)
            if target is None or not due(guild, name, now):
                continue
            try:
                await _post(guild, name, target, now)
                sent += 1
            except Exception as error:
                log.warning('Partner picture skipped guild=%s channel=%s error=%s',
                            guild.id, name, type(error).__name__)
        return sent


def status_text(guild):
    enabled = config(guild)['enabled']
    lines = ['# 🖼️ Partner Pictures',
             'Official pictures of our partners with our partner link, marked as an ad. '
             'One per channel; every week the next one replaces it.', '',
             f"**Status:** {'✅ On' if enabled else 'Off'}"]
    for name, day in DAYS.items():
        target, current = channel(guild, name), state(guild, name)
        line = f'• {target.mention if target else f"`{name}` missing, run Update Server"}: '
        line += f'{WEEKDAYS[day]}, {HOUR}:00 (Berlin) · {len(PICTURES[name])} pictures'
        if enabled and current['posted']:
            line += f" · last post <t:{current['posted']}:R>"
        lines.append(line)
    return '\n'.join(lines)


def now():
    return time.time()
