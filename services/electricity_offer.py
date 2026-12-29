"""Weekly electricity offer in #random-coupons (owner 2026-12-29).

One card with a picture and the button that opens the private electricity ticket. Once a week
it is posted again and the old card is removed, so there is never more than one. Apply Template
turns it on once; afterwards the owner decides under ``/server manage`` → **Community Features**
→ **Electricity Offer**. The €10 voucher is not mentioned until the owner confirms that the
partner allows it.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import discord

from database import db
from services import ad_label
from services.server_service import ServerMessageError

BERLIN = ZoneInfo('Europe/Berlin')
HOUR = 18
WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
# A card posted by hand shortly before the weekly date replaces that week's post.
MIN_GAP = 3 * 24 * 3600
# Our own drawing, made with tools/electricity_picture.py.
PICTURE = Path(__file__).resolve().parents[1] / 'data' / 'support' / 'electricity-offer.webp'


def setting_key(guild):
    return f'electricity_offer:{guild.id}'


def configured(guild):
    return bool(db.get_setting(setting_key(guild)))


def config(guild):
    raw = db.get_setting(setting_key(guild))
    return {'enabled': False, 'weekday': 6, 'message': 0, 'posted': 0, **(json.loads(raw) if raw else {})}


def save(guild, **changes):
    db.set_setting(setting_key(guild), json.dumps({**config(guild), **changes}))


def channel(guild):
    from services.support_service import resource
    return resource(guild, 'electricity')


def card():
    embed = discord.Embed(
        title='⚡ Paying too much for electricity?', colour=0xFFC53D,
        description='**For members in Germany 🇩🇪**\n'
                    'Send us your current contract. We look for up to 5 better offers and send them to you '
                    'in a private ticket. You decide if you want one.')
    embed.add_field(name='How it works', inline=False, value=(
        '1️⃣ Press the button, a private ticket opens\n'
        '2️⃣ Send a photo of your contract or last bill and your yearly use in kWh\n'
        '3️⃣ Compare the offers and choose one, or simply keep your contract'))
    embed.add_field(name='🎁 10 € voucher from GamerHQ', inline=False, value=(
        'If you switch through us, you get a voucher for **Amazon** or **Instant Gaming**, your choice. '
        'We send it once our commission has arrived, usually about a month after you sign.'))
    embed.set_image(url=f'attachment://{PICTURE.name}')
    embed.set_footer(text='Offers through our partner · GamerHQ earns a commission if you switch')
    return embed


def message(view=None):
    """Content of the card; the preview passes no view, so its button cannot be pressed."""
    return dict(content=ad_label.LABEL, embed=card(), file=discord.File(PICTURE, filename=PICTURE.name),
                allowed_mentions=discord.AllowedMentions.none(), **({'view': view} if view else {}))


def is_current(interaction):
    """The pressed button belongs to the card the bot posted last, in the mapped channel."""
    from services.ticket_entry_service import _source_ok
    guild, posted = interaction.guild, interaction.message
    if not guild or not _source_ok(guild, posted) or config(guild)['message'] != posted.id:
        return False
    target = channel(guild)
    return target is not None and target.id == interaction.channel_id


async def post(guild, now):
    """Post the card, then remove the previous one."""
    from cogs.tickets import SupportOffers
    from services import counting
    target = channel(guild)
    if target is None:
        raise ServerMessageError('The #random-coupons channel is missing. Run Update Server first.')
    old = config(guild)['message']
    sent = await target.send(**message(SupportOffers('household')))
    save(guild, message=sent.id, posted=int(now))
    if old:
        await counting.delete_message(target, old)


async def turn_on(guild, now):
    await post(guild, now)  # First: without a card the offer does not count as turned on.
    save(guild, enabled=True)


async def turn_off(guild):
    from services import counting
    old, target = config(guild)['message'], channel(guild)
    save(guild, enabled=False, message=0)
    if old and target is not None:
        await counting.delete_message(target, old)


def slot(guild, now):
    """Latest weekly date that has already passed."""
    local = datetime.fromtimestamp(now, BERLIN)
    day = local.replace(hour=HOUR, minute=0, second=0, microsecond=0)
    day -= timedelta(days=(day.weekday() - config(guild)['weekday']) % 7)
    if day > local:
        day -= timedelta(days=7)
    return day.timestamp()


def due(guild, now):
    current = config(guild)
    return current['enabled'] and slot(guild, now) - current['posted'] >= MIN_GAP


async def send_due(guild, now):
    if not due(guild, now) or channel(guild) is None:
        return False
    save(guild, posted=int(now))  # Reserved first: an uncertain send is not repeated.
    await post(guild, now)
    return True


# ---------------------------------------------------------------- Apply Template

def pending(guild):
    target = channel(guild)
    if target is None or configured(guild):
        return []
    return [f'Deals: post the electricity offer in #{target.name}, then every {WEEKDAYS[config(guild)["weekday"]]}']


async def ensure(guild, changed, failed):
    """Once per server; an owner who turns the offer off keeps that decision."""
    target = channel(guild)
    if target is None or configured(guild):
        return
    try:
        await turn_on(guild, now())
        changed.append(f'[DEALS] Posted the weekly electricity offer in #{target.name}')
    except discord.HTTPException as exc:
        failed.append(f'[DEALS] Electricity offer in #{target.name}: {str(exc)[:160]}')


def status_text(guild):
    current, target = config(guild), channel(guild)
    lines = ['# ⚡ Electricity Offer',
             'One card with a button for a private ticket, only for members in Germany. '
             'Every week it is posted again and the old card disappears.', '',
             f"**Status:** {'✅ On' if current['enabled'] else 'Off'}",
             f'**Channel:** {target.mention if target else "missing, run Update Server"}',
             f"**Day:** {WEEKDAYS[current['weekday']]}, {HOUR}:00 (Berlin)"]
    if current['enabled'] and current['posted']:
        lines.append(f"**Last post:** <t:{current['posted']}:R>")
    return '\n'.join(lines)


def now():
    return time.time()
