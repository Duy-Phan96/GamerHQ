"""Admin-supplied partner promotions; no product scraping or automatic pricing."""
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import ipaddress
import logging
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import discord
import config
from database import affiliate_deals
from services import ad_label
from services.game_area_cleanup import authorized
from services.instant_gaming_service import resolve
from services.managed_message_service import validate_url
from services.server_service import ServerMessageError
from services.gocdkeys_service import manual_partner_url, promotion_link, import_identity

PARTNERS = {
    'amazon': ('Amazon', '🛒', 'View on Amazon'),
    'instant-gaming': ('Instant Gaming', '🎮', 'View on Instant Gaming'),
    'gocdkeys': ('GoCDKeys', '💰', 'Compare / View on GoCDKeys'),
    'other': ('Partner', '🔗', 'View Deal'),
}
AMAZON_HOSTS = {'amazon.' + suffix for suffix in ('de', 'com', 'co.uk', 'fr', 'it', 'es', 'nl',
                'pl', 'se', 'com.be', 'com.au', 'ca', 'co.jp', 'in', 'com.br', 'com.mx')}

# What a deal is about -> stored key of its channel. The first one is the default.
CATEGORIES = {
    'Games': 'gaming-deals', 'Anime': 'anime-deals', 'Headsets': 'amazon', 'Mouse & Keyboard': 'setup-deals',
    'Controllers': 'controller-deals', 'Monitors': 'monitor-deals', 'PC Parts': 'tech-deals',
}
DEFAULT_CATEGORY = next(iter(CATEGORIES))
TIME_ZONE = ZoneInfo('Europe/Berlin')
MAX_DAYS = 365


def app_note(adults_only):
    """What the previews say, so a forgotten mark is noticed before posting."""
    return '🔞 Marked 18+: not shown in the app.' if adults_only else 'Not marked 18+. If the product is, cancel and set `adults_only`.'


def last_day(value):
    """The date typed in ``ends`` as YYYY-MM-DD; empty stays empty."""
    value = value.strip()
    if not value:
        return ''
    try:
        day = datetime.strptime(value, '%Y-%m-%d').date()
    except ValueError:
        raise ServerMessageError('Enter the last day as YYYY-MM-DD, e.g. 2027-01-31.') from None
    today = datetime.now(TIME_ZONE).date()
    if not today <= day <= today + timedelta(days=MAX_DAYS):
        raise ServerMessageError('The last day must be today or later, at most one year ahead.')
    return day.isoformat()


def ends_at(day):
    """The deal is valid through its last day, Berlin time."""
    return int(datetime.combine(date.fromisoformat(day) + timedelta(days=1), time(), TIME_ZONE).timestamp())


def public_url(value):
    value = value.strip()
    validate_url(value)
    host = urlsplit(value).hostname.lower()
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not host.endswith(('.local', '.localhost', '.internal')):
            return value
    raise ServerMessageError('Use a public HTTPS domain, not a local address or IP.')


def partner_url(partner, value):
    value = public_url(value)
    if partner == 'gocdkeys':
        return manual_partner_url(value)
    host = urlsplit(value).hostname.lower()
    domains = {'amazon': AMAZON_HOSTS | {'amzn.to', 'amzn.eu'},
               'instant-gaming': {'instant-gaming.com'}, 'gocdkeys': {'gocdkeys.com'}}
    if partner in domains and not any(host == d or host.endswith('.' + d) for d in domains[partner]):
        raise ServerMessageError('The URL domain does not match the selected partner.')
    return value


def price(value, *, optional=False):
    value = value.strip()
    if optional and not value:
        return None
    if not re.fullmatch(r'\d{1,7}(?:[.,]\d{1,2})?', value):
        raise ServerMessageError('Enter a non-negative EUR amount, e.g. 99.99 (no currency symbol or thousands separators).')
    return Decimal(value.replace(',', '.')).quantize(Decimal('0.01'))


@dataclass(frozen=True)
class Deal:
    partner: str
    title: str
    current_price: str
    regular_price: str
    url: str
    note: str = ''
    image_url: str = ''
    promotion_type: str = 'DEAL'
    prize: str = ''
    end_date: str = ''  # giveaways, free text
    category: str = DEFAULT_CATEGORY
    ends_on: str = ''  # deals, YYYY-MM-DD
    adults_only: bool = False  # 18+: posted in Discord, never in the app


def validate(deal):
    if deal.partner not in PARTNERS or not 1 <= len(deal.title.strip()) <= 200 or len(deal.note) > 500:
        raise ServerMessageError('Choose a supported partner, a title of 1–200 characters and a note up to 500 characters.')
    if deal.promotion_type not in ('DEAL', 'GIVEAWAY'):
        raise ServerMessageError('Choose DEAL or GIVEAWAY.')
    if deal.category not in CATEGORIES:
        raise ServerMessageError('Choose one of the listed categories.')
    if deal.promotion_type == 'GIVEAWAY':
        if len(deal.prize) > 200 or len(deal.end_date) > 200:
            raise ServerMessageError('Prize and end date must be at most 200 characters.')
        url = promotion_link(deal.url, 'GIVEAWAY')[0] if deal.partner == 'gocdkeys' else partner_url(deal.partner, deal.url)
        return replace(deal, title=deal.title.strip(), url=url, current_price='', regular_price='',
                       image_url=public_url(deal.image_url) if deal.image_url else '')
    if deal.partner == 'gocdkeys' and re.fullmatch(r'/(?:gewinnspiele|giveaways)/[^/]+/?', urlsplit(deal.url.strip()).path):
        raise ServerMessageError('Choose GIVEAWAY for this giveaway URL.')
    current, regular = price(deal.current_price), price(deal.regular_price, optional=True)
    if regular is not None and (regular <= 0 or current > regular):
        raise ServerMessageError('Regular price must be above zero and at least the current price, or leave it empty.')
    return Deal(deal.partner, deal.title.strip(), str(current), str(regular) if regular is not None else '',
                partner_url(deal.partner, deal.url), deal.note.strip(), public_url(deal.image_url) if deal.image_url else '',
                category=deal.category, ends_on=last_day(deal.ends_on), adults_only=deal.adults_only)


def render(deal):
    deal = validate(deal)
    label, emoji, button = PARTNERS[deal.partner]
    embed = discord.Embed(title=f'{emoji} {label} Deal', description=discord.utils.escape_markdown(deal.title),
                          color=0x5865F2)
    if deal.promotion_type == 'GIVEAWAY':
        emoji, button = '🎁', 'Enter Giveaway'
        embed.title = '🎁 ' + discord.utils.escape_markdown(deal.title)
        embed.description = 'A new partner giveaway is available.'
        for name, value in [('Prize', deal.prize), ('End date', deal.end_date)]:
            if value:
                embed.add_field(name=name, value=discord.utils.escape_markdown(value), inline=False)
    else:
        embed.add_field(name='Now', value=deal.current_price + ' €')
    if deal.regular_price:
        regular, current = Decimal(deal.regular_price), Decimal(deal.current_price)
        embed.add_field(name='Regular', value=deal.regular_price + ' €')
        if current < regular:
            discount = ((regular-current) / regular * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
            embed.add_field(name='Save', value=f'≈ {discount}%')
    if deal.ends_on:
        embed.add_field(name='Ends', value=f'<t:{ends_at(deal.ends_on) - 1}:D>')
    if deal.note:
        embed.add_field(name='Note', value=discord.utils.escape_markdown(deal.note), inline=False)
    if deal.image_url:
        embed.set_image(url=deal.image_url)
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label=button, emoji=emoji, url=deal.url))
    return dict(content=ad_label.AMAZON if deal.partner == 'amazon' else ad_label.PARTNER, embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())


def authorize(guild, actor):
    if not guild or guild.id != config.GUILD_ID or not authorized(guild, actor):
        raise ServerMessageError('Owner or administrator access required in the configured server.')


def target(guild, actor, promotion_type='DEAL', category=DEFAULT_CATEGORY):
    authorize(guild, actor)
    if promotion_type not in ('DEAL', 'GIVEAWAY'):
        raise ServerMessageError('Choose DEAL or GIVEAWAY.')
    if category not in CATEGORIES:
        raise ServerMessageError('Choose one of the listed categories.')
    name = 'giveaways' if promotion_type == 'GIVEAWAY' else CATEGORIES[category]
    channel = resolve(guild, name, mapped_only=True)
    if not channel or not guild.me or not all(getattr(channel.permissions_for(guild.me), bit)
            for bit in ('view_channel', 'send_messages', 'embed_links')):
        label = 'giveaways' if promotion_type == 'GIVEAWAY' else f'{category} deals'
        raise ServerMessageError(f'Managed {label} channel or GamerHQ posting permissions missing. Run /server health.')
    return channel


async def publish(guild, actor, draft_id, expected_channel_id, deal):
    channel = target(guild, actor, deal.promotion_type, deal.category)
    if channel.id != expected_channel_id:
        raise ServerMessageError('The managed target changed. Create a fresh preview.')
    deal = validate(deal)
    payload = render(deal)
    if deal.promotion_type == 'GIVEAWAY':
        identity = import_identity(deal.url)
        # Same key as imports: manual creation and imports cannot race into duplicate giveaways.
        draft_id = f'gocdkeys-import:{guild.id}:' + hashlib.sha256(identity.encode()).hexdigest()
    return await deliver(guild, actor, draft_id, channel, payload, asdict(deal))


async def deliver(guild, actor, draft_id, channel, payload, data):
    """Shared at-most-once delivery for curated cards and manual link imports."""
    if not affiliate_deals.claim_curated(draft_id, guild.id, channel.id, actor.id, data):
        return 'retained'
    try:
        message = await channel.send(**payload)
    except Exception as exc:
        affiliate_deals.finish_curated(draft_id, 'uncertain')
        logging.getLogger(__name__).warning('Curated deal delivery uncertain (%s); do not blindly retry.', type(exc).__name__)
        return 'uncertain'
    affiliate_deals.finish_curated(draft_id, 'posted', message.id)
    return 'posted'
