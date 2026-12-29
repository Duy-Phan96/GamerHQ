"""Extended achievement catalogue: setup contract, local time, Collector and the member texts.

Progression 0.6.0 owns thresholds, unlocks and XP. When a hidden achievement is
reached is not in this repository, see ``services/private_achievements.py``.

All times are community local time (``Europe/Berlin``).
"""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo('Europe/Berlin')
CATALOG = 'gamerhq-extended-v1'
CATALOG_SETUP_API = 'progression.catalog-setup.v1'

GAMES_FOR_COLLECTOR = 10


def local(moment) -> datetime:
    if isinstance(moment, (int, float)):
        moment = datetime.fromtimestamp(moment, timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(LOCAL_TZ)


def _signal(member_id, signal, key, occurred_at, provider):
    return {'memberId': int(member_id), 'provider': provider, 'signal': signal,
            'dedupeKey': key[:160], 'occurredAt': int(occurred_at)}


def collector_signal(guild_id, member_id, before_games: int, after_games: int, occurred_at) -> dict | None:
    if before_games >= GAMES_FOR_COLLECTOR or after_games < GAMES_FOR_COLLECTOR:
        return None
    return _signal(member_id, 'games_collected_10', f'profile:games_collected_10:{guild_id}:{member_id}',
                   occurred_at, 'profile')


def celebration_text(member, achievement) -> str | None:
    """Public line for special unlocks (GamerHQ Legend); None for all others."""
    import discord
    name = discord.utils.escape_markdown(discord.utils.escape_mentions(str(achievement.get('name') or '')))[:60]
    emoji = str(achievement.get('emoji') or '')[:16]
    who = getattr(member, 'mention', None) or 'Someone'
    if not name:
        return None
    if achievement.get('kind') == 'special':
        return f'🏅 {who} unlocked {emoji} **{name}**! Every achievement collected. Respect.'
    return None


def discovery_text(guild, achievements) -> str:
    """Direct message for newly discovered hidden achievements."""
    import discord

    def safe(value, limit):
        return discord.utils.escape_markdown(discord.utils.escape_mentions(str(value or '')))[:limit]
    lines = [f"{str(item.get('emoji') or '🏆')[:16]} **{safe(item.get('name'), 60)}**"
             + (f" · +{int(item['xp']):,} XP" if item.get('xp') else '') for item in achievements[:10]]
    title = 'a hidden achievement' if len(lines) == 1 else f'{len(lines)} hidden achievements'
    return '\n'.join([f'🎉 You discovered {title} in **{safe(guild.name, 100)}**!', '', *lines, '',
                      '-# See it in `/profile` → **My Progression** → **My Achievements**.'])
