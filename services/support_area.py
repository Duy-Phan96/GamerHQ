"""💜 SUPPORT GAMERHQ: Server Boosters, Server Promotion and Donations (owner wish 2026-12-21).

The old single ``#support-gamerhq`` board was retired on 2026-12-18 (#663). The
owner now wants a category of its own with three public, read-only channels:

- ``#server-boosters``: the boost goals and what each unlocks (7: game icons on
  the game roles, 14: custom invite link), live boost count and the rewards (2,500 XP per boost, VIP role).
- ``#vote-for-gamerhq`` (key ``server-promotion``): vote for GamerHQ on server lists (link buttons)
  and **Follow us** with GamerHQ's Twitch, TikTok, YouTube and Reddit (owner 2026-12-24), hidden until
  ``data/support/gamerhq_channels.json`` holds the links.
- ``#donations``: donation buttons. Payment (PayPal, card) is not set up yet; the
  channel says so until links exist in ``data/support/links.json``.

The server template creates the category and channels (blueprint, logical
category key ``support-area`` so it never collides with the retired board's
``support-gamerhq`` settings). This module adopts them, keeps one bot message per
channel current and owns the **VIP** role: members get it while they boost.
Only VIP grants made here are taken back; a VIP role staff gave by hand stays.
"""
from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

import discord

from database import db
from services.onboarding_service import alias

log = logging.getLogger(__name__)

CATEGORY = 'support-area'
CATEGORY_LABEL = '💜 SUPPORT GAMERHQ'
CHANNELS = {
    'server-boosters': '💎・server-boosters',
    'server-promotion': '🗳️・vote-for-gamerhq',
    'donations': '💝・donations',
}
HEADERS = {
    'server-boosters': '# 💎 Server Boosters',
    'server-promotion': '# 📣 Server Promotion',
    'donations': '# 💝 Donations',
}
LINKS = Path(__file__).resolve().parents[1] / 'data' / 'support' / 'links.json'
# Discord: Level 3 (14 boosts) unlocks a custom invite link (vanity URL).
VANITY_GOAL = 14
# Owner 2026-12-26: name every goal and what it is for. Level 2 (7 boosts) unlocks role
# icons; the text says "game icons", not "official logos", because some publishers
# (Riot) do not allow their logos.
BOOST_GOALS = (
    (7, 'Server Level 2, so we can add small game icons to the game roles'),
    (VANITY_GOAL, 'Server Level 3, so GamerHQ can get its own invite link, easy to remember and share'),
)
FOLLOW_EMOJI = {'twitch': '🟣', 'tiktok': '🎵', 'youtube': '▶️', 'reddit': '👽'}
VIP_NAME = 'VIP'
VIP_COLOUR = 0xF47FFF
REASON = 'GamerHQ SUPPORT GAMERHQ: VIP while boosting'


# ---------------------------------------------------------------- resources

def channel_key(guild, name):
    return f'managed_channel:{guild.id}:{name}'


def message_key(guild, name):
    return f'support_area_message:{guild.id}:{name}'


def hash_key(guild, name):
    return f'support_area_hash:{guild.id}:{name}'


def vip_key(guild):
    return f'managed_role:{guild.id}:vip'


def granted_key(guild):
    return f'vip_granted:{guild.id}'


def category(guild):
    raw = db.get_setting(f'managed_category:{guild.id}:{CATEGORY}') or ''
    found = guild.get_channel(int(raw)) if raw.isdecimal() else None
    return found if isinstance(found, discord.CategoryChannel) else None


def channel(guild, name):
    """Stored identity first; a unique same-name channel in the category is adopted."""
    from services.channel_change_service import removed
    if removed(guild, name):
        return None
    raw = db.get_setting(channel_key(guild, name)) or ''
    stored = guild.get_channel(int(raw)) if raw.isdecimal() else None
    if isinstance(stored, discord.TextChannel):
        return stored
    parent = category(guild)
    if parent is None:
        return None
    matches = [c for c in parent.text_channels if alias(c.name) == name]
    if len(matches) > 1:
        raise ValueError(f'MANUAL_REVIEW: several #{name} channels exist. No duplicate was created.')
    if matches:
        db.set_setting(channel_key(guild, name), matches[0].id)
        return matches[0]
    return None


def _private(channel):
    everyone = channel.guild.default_role
    parent = getattr(channel, 'category', None)
    return (channel.overwrites_for(everyone).view_channel is False
            or (parent is not None and parent.overwrites_for(everyone).view_channel is False))


def elsewhere(guild, name):
    """A public same-name text channel outside 💜 SUPPORT GAMERHQ.

    Private channels (e.g. a staff-only #server-promotion in STAFF, owner
    2026-12-21) have another purpose: they are ignored, never adopted or moved.
    """
    parent = category(guild)
    return [c for c in guild.text_channels
            if alias(c.name) == name and (parent is None or c.category_id != parent.id) and not _private(c)]


async def create_missing(guild, name, changed, failed):
    """Apply Template step (RC43 fix): the template skipped a channel; create it here.

    Only when no channel with that name exists anywhere and the owner did not
    delete it on purpose. A same-name channel elsewhere is reported, never moved.
    """
    from types import SimpleNamespace
    from services.channel_change_service import removed
    from services.onboarding_service import guide_overwrites
    parent = category(guild)
    if parent is None or removed(guild, name):
        return None
    found = elsewhere(guild, name)
    if found:
        where = found[0].category.name if found[0].category else 'no category'
        failed.append(f'[SUPPORT] #{found[0].name} exists in {where}. Move it into {CATEGORY_LABEL} '
                      'or delete it, then run Apply Template again.')
        return None
    blank = SimpleNamespace(guild=guild, name=name, id=0, overwrites={},
                            overwrites_for=lambda _target: discord.PermissionOverwrite())
    created = await parent.create_text_channel(CHANNELS[name], overwrites=guide_overwrites(blank),
                                               reason='GamerHQ SUPPORT GAMERHQ channel')
    db.set_setting(channel_key(guild, name), created.id)
    changed.append(f'[SUPPORT] Created #{CHANNELS[name]} in {CATEGORY_LABEL}')
    return created


async def order_channels(guild, changed):
    """Boosters, Promotion, Donations in this order (the template creates them by key)."""
    parent = category(guild)
    if parent is None:
        return
    wanted = [c for c in (channel(guild, name) for name in CHANNELS) if c is not None and c.category_id == parent.id]
    current = sorted(wanted, key=lambda c: (c.position, c.id))
    if [c.id for c in current] == [c.id for c in wanted] or len(wanted) < 2:
        return
    from services.channel_change_service import bulk_positions
    slots = sorted(c.position for c in wanted)
    if len(set(slots)) < len(slots):
        slots = list(range(slots[0], slots[0] + len(slots)))
    await bulk_positions(guild, [{'id': c.id, 'position': p} for c, p in zip(wanted, slots)],
                         reason='GamerHQ SUPPORT GAMERHQ order')
    changed.append('[SUPPORT] Sorted the SUPPORT GAMERHQ channels')


def links(section):
    """Owner-maintained link buttons; a missing or broken file means no buttons."""
    try:
        raw = json.loads(LINKS.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        log.warning('Support links unavailable: %s', LINKS)
        return []
    result = []
    for item in (raw.get(section) or []) if isinstance(raw, dict) else []:
        url = str((item or {}).get('url') or '')
        label = str((item or {}).get('label') or '')[:80]
        if url.startswith('https://') and label:
            result.append({'label': label, 'url': url, 'emoji': (item.get('emoji') or None)})
    return result[:5]


def follow_links():
    """Buttons for GamerHQ's own channels; the same validated file as Get Featured."""
    from services import streamer_reach
    return [{'label': f'Follow on {streamer_reach.NAMES[name]}', 'url': url, 'emoji': FOLLOW_EMOJI[name]}
            for name, url in streamer_reach.links().items()]


def link_view(section):
    rows = [links(section), follow_links() if section == 'promotion' else []]
    if not any(rows):
        return None
    view = discord.ui.View(timeout=None)
    for row, items in enumerate(rows):
        for item in items:
            view.add_item(discord.ui.Button(label=item['label'], url=item['url'], emoji=item['emoji'], row=row))
    return view


# ---------------------------------------------------------------- texts

def progress_bar(count, goal=VANITY_GOAL, width=14):
    filled = max(0, min(width, round(width * min(count, goal) / goal)))
    return '▰' * filled + '▱' * (width - filled)


def boosters_text(guild):
    from services.progression_structure import BOOST_XP
    count = int(getattr(guild, 'premium_subscription_count', 0) or 0)
    if count >= VANITY_GOAL:
        intro = ('We reached all our boost goals. Thank you! Every further boost keeps '
                 'them safe.')
    else:
        intro = 'Boosting helps GamerHQ grow. Help us reach our next goals:'
    lines = [HEADERS['server-boosters'], intro, '',
             '## 🎯 Our boost goals',
             *(f'{"✅" if count >= goal else "🔒"} **{goal} boosts:** {reward}' for goal, reward in BOOST_GOALS),
             '', f'**Boosts:** {count} / {VANITY_GOAL}', progress_bar(count), '',
             '## 🎁 What you get',
             f'• **{BOOST_XP:,} XP** for every boost, see {{xp-progression}}',
             f'• The **{VIP_NAME}** role for as long as you boost',
             '• The **Server Booster** achievement']
    lines += ['', '## 💜 How to boost',
              'Click the server name at the top left → **Server Boost** → **Boost This Server**.',
              '-# Thank you to everyone who boosts GamerHQ! Every boost gets a thank-you below.']
    return '\n'.join(lines)


def promotion_text():
    lines = [HEADERS['server-promotion'],
             'Help more gamers find GamerHQ. It takes one minute:', '',
             '• **Vote** for GamerHQ on the server lists below. Votes push us up, so new players find us.',
             '• **Leave a short review** there and say what you like here.',
             '• **Invite your friends** who are looking for people to play with.']
    if not links('promotion'):
        lines += ['', '-# Vote links follow soon.']
    else:
        lines += ['', '-# Most lists let you vote again every 12 to 24 hours.']
    if follow_links():
        lines += ['', '## 📣 Follow us',
                  'Follow GamerHQ outside Discord too. Every follow helps new players find us.']
    return '\n'.join(lines)


def donations_text():
    lines = [HEADERS['donations'],
             'GamerHQ is free and stays free. If you want to help us grow, you can support us here. '
             'Every bit helps, and nobody has to.', '',
             '## 💜 Everything goes back into the community',
             'We want to build a great community together. That is why we use all donations for GamerHQ:', '',
             '• **Server and bot:** hosting, maintenance and the tools we need every month',
             '• **Community events:** game nights, tournaments and giveaways',
             '• **Our team:** a thank-you for the people who keep GamerHQ running']
    if not links('donations'):
        lines += ['', '-# Donations are not open yet. We are setting up PayPal and card payments.']
    else:
        lines += ['', '-# Donations are voluntary and give no advantage on the server.']
    return '\n'.join(lines)


def text(guild, name):
    if name == 'server-boosters':
        return boosters_text(guild)
    if name == 'server-promotion':
        return promotion_text()
    return donations_text()


def section(name):
    return {'server-promotion': 'promotion', 'donations': 'donations'}.get(name)


# ---------------------------------------------------------------- publish

async def publish(guild, name, *, force=False):
    """Create or edit the one bot message of a channel; unchanged text costs no call."""
    from services.feature_guides import render
    from services.server_service import upsert_fixed_message
    target = channel(guild, name)
    if target is None:
        return False
    content = render(guild, text(guild, name))
    buttons = links(section(name)) if section(name) else []
    if name == 'server-promotion':
        buttons = buttons + follow_links()
    digest = hashlib.sha256((content + json.dumps(buttons, sort_keys=True)).encode()).hexdigest()
    if not force and db.get_setting(hash_key(guild, name)) == digest and db.get_setting(message_key(guild, name)):
        return False
    header = HEADERS[name]
    await upsert_fixed_message(target, setting_key=message_key(guild, name), content=content, pin=False,
                               view=link_view(section(name)) if section(name) else None,
                               recover_match=lambda m: (m.content or '').startswith(header),
                               allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(hash_key(guild, name), digest)
    return True


# ---------------------------------------------------------------- VIP role

def vip_role(guild):
    raw = db.get_setting(vip_key(guild)) or ''
    role = guild.get_role(int(raw)) if raw.isdecimal() else None
    return role


def _granted(guild):
    try:
        value = json.loads(db.get_setting(granted_key(guild)) or '[]')
        return {int(item) for item in value if str(item).isdecimal()}
    except (TypeError, ValueError):
        return set()


def _save_granted(guild, ids):
    db.set_setting(granted_key(guild), json.dumps(sorted(ids)))


async def ensure_vip_role(guild):
    """Adopt a unique permissionless "VIP" role or create one. Returns (role, created)."""
    role = vip_role(guild)
    if role is not None:
        return role, False
    matches = [r for r in guild.roles if alias(r.name) == alias(VIP_NAME)]
    if len(matches) > 1:
        raise ValueError('MANUAL_REVIEW: several VIP roles exist. Keep one and run Server Structure again.')
    if matches:
        role = matches[0]
        if role.managed or role.permissions.value:
            raise ValueError('MANUAL_REVIEW: the existing VIP role has permissions; review it manually.')
        created = False
    else:
        role = await guild.create_role(name=VIP_NAME, colour=discord.Colour(VIP_COLOUR),
                                       permissions=discord.Permissions.none(), hoist=False,
                                       mentionable=False, reason=REASON)
        created = True
    db.set_setting(vip_key(guild), str(role.id))
    return role, created


def is_boosting(member):
    return getattr(member, 'premium_since', None) is not None


def _assignable(guild, role):
    me = getattr(guild, 'me', None)
    return bool(me and role < me.top_role and not role.managed)


async def sync_member(member):
    """VIP for as long as the member boosts. Returns 'added', 'removed' or None."""
    guild = member.guild
    role = vip_role(guild)
    if role is None or getattr(member, 'bot', False) or not _assignable(guild, role):
        return None
    granted = _granted(guild)
    has = any(held.id == role.id for held in member.roles)
    if is_boosting(member) and not has:
        await member.add_roles(role, reason=REASON)
        granted.add(member.id)
        _save_granted(guild, granted)
        return 'added'
    if not is_boosting(member) and has and member.id in granted:
        await member.remove_roles(role, reason='GamerHQ: boost ended, VIP removed')
        granted.discard(member.id)
        _save_granted(guild, granted)
        return 'removed'
    if not has and member.id in granted:
        granted.discard(member.id)  # Staff took it away by hand; forget the grant.
        _save_granted(guild, granted)
    return None


async def sync_vip(guild):
    """All current boosters get VIP; grants of members who stopped boosting end."""
    role = vip_role(guild)
    if role is None or not _assignable(guild, role):
        return 0, 0
    added = removed = 0
    members = {m.id: m for m in getattr(guild, 'premium_subscribers', ()) or ()}
    for member_id in _granted(guild):
        member = guild.get_member(member_id)
        if member is not None:
            members.setdefault(member.id, member)
    for member in members.values():
        try:
            result = await sync_member(member)
        except discord.HTTPException:
            log.warning('VIP role sync failed guild=%s member=%s', guild.id, member.id)
            continue
        added += result == 'added'
        removed += result == 'removed'
    # Members who left the server: forget their grant.
    granted = _granted(guild)
    gone = {mid for mid in granted if guild.get_member(mid) is None}
    if gone:
        _save_granted(guild, granted - gone)
    return added, removed


# ---------------------------------------------------------------- entry points

async def ensure(guild, changed, failed):
    """Apply Template step: adopt the channels, make them read-only, VIP role, texts."""
    from services.onboarding_service import set_read_only
    try:
        if category(guild) is None:
            return
        for name in CHANNELS:
            target = channel(guild, name)
            if target is None:
                target = await create_missing(guild, name, changed, failed)
            if target is None:
                continue
            await set_read_only(target)
            if await publish(guild, name):
                changed.append(f'[SUPPORT] Updated the text in #{name}')
        await order_channels(guild, changed)
        role, created = await ensure_vip_role(guild)
        if created:
            changed.append('[SUPPORT] Created the VIP role for Server Boosters')
        if not _assignable(guild, role):
            failed.append('[SUPPORT] Move the GamerHQ bot role above VIP so boosters get it.')
            return
        added, removed = await sync_vip(guild)
        if added or removed:
            changed.append(f'[SUPPORT] VIP role: {added} booster(s) added, {removed} removed')
    except ValueError as error:
        failed.append(f'[SUPPORT] {str(error)[:200]}')
    except discord.HTTPException:
        failed.append('[SUPPORT] Discord refused a SUPPORT GAMERHQ change. Check GamerHQ permissions.')


async def refresh(guild):
    """Start-up step: texts follow each release; VIP follows boosts missed while offline."""
    for name in CHANNELS:
        try:
            await publish(guild, name)
        except Exception:
            log.warning('Support text not refreshed guild=%s channel=%s', guild.id, name)
    await sync_vip(guild)


def thanks_text(member, count):
    from services.progression_structure import BOOST_XP
    return (f'💎 Thank you {member.mention} for boosting GamerHQ! '
            f'You get **{BOOST_XP:,} XP** and the **{VIP_NAME}** role while you boost.\n'
            f'-# Boosts: {count} / {VANITY_GOAL} · {progress_bar(count)}')


async def thank_booster(member, dedupe):
    """Owner wish 2026-12-21: every boost gets a thank-you in #server-boosters.

    ``dedupe`` names the boost (Discord's boost message ID, or the boost start
    time when Discord posts no boost messages); each boost is thanked once.
    """
    guild = member.guild
    if getattr(member, 'bot', False):
        return None
    target = channel(guild, 'server-boosters')
    key = f'boost_thanks:{guild.id}:{dedupe}'
    if target is None or db.get_setting(key):
        return None
    db.set_setting(key, '1')
    count = int(getattr(guild, 'premium_subscription_count', 0) or 0)
    try:
        return await target.send(thanks_text(member, count),
                                 allowed_mentions=discord.AllowedMentions(users=[member], roles=False, everyone=False))
    except discord.HTTPException:
        db.set_setting(key, '')
        raise


async def on_boost_change(member):
    """Listener step: VIP role and the boost counter follow a boost start or end."""
    await sync_member(member)
    await publish(member.guild, 'server-boosters')
