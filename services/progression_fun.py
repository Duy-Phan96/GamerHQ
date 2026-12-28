"""Fun and holiday achievement signals (owner wish 2026-12-17).

The Host only observes *when* something happened and sends one bounded,
deduplicated Progression signal per day, night, event or year. Progression
0.6.0 owns thresholds, unlocks and XP. Nothing here stores message content;
voice presence is sampled from the existing minute loop and kept in memory.

All times are community local time (``Europe/Berlin``).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo('Europe/Berlin')
PROVIDER = 'fun'
CATALOG = 'gamerhq-extended-v1'
CATALOG_SETUP_API = 'progression.catalog-setup.v1'

NIGHT_HOURS = range(2, 5)          # 02:00–04:59
NIGHT_MINUTES = 60                 # one hour in voice per night
EARLY_HOURS = range(5, 8)          # events starting 05:00–07:59
MARATHON_MINUTES = 24 * 60         # 24 hours straight
ALONE_HOUR = 60                    # one signal per hour alone in voice
NEW_YEAR_MINUTES = 5               # 00:00–00:04 on 1 January
MAX_GAP_MINUTES = 2                # tolerate one missed sampler tick
GAMES_FOR_COLLECTOR = 10


def local(moment) -> datetime:
    if isinstance(moment, (int, float)):
        moment = datetime.fromtimestamp(moment, timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(LOCAL_TZ)


def easter_sunday(year: int) -> date:
    """Gregorian Easter (anonymous algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def holiday(moment) -> str | None:
    """Holiday signal name for a local day; New Year is voice-only (see below)."""
    day = local(moment).date()
    if day.month == 12 and day.day in (24, 25, 26):
        return 'christmas'
    if day.month == 10 and day.day == 31:
        return 'halloween'
    sunday = easter_sunday(day.year)
    if day in (sunday, sunday + timedelta(days=1)):
        return 'easter'
    return None


def is_new_year_moment(moment) -> bool:
    now = local(moment)
    return now.month == 1 and now.day == 1 and now.hour == 0 and now.minute < NEW_YEAR_MINUTES


def _signal(member_id, signal, key, occurred_at, provider=PROVIDER):
    return {'memberId': int(member_id), 'provider': provider, 'signal': signal,
            'dedupeKey': key[:160], 'occurredAt': int(occurred_at)}


def message_signals(guild_id, member_id, created_at) -> tuple[dict, ...]:
    """13:37 (Leet Timing), 4:20 / 16:20 (Blaze It) and holiday presence; one per local day."""
    now = local(created_at)
    stamp = int(now.timestamp())
    today = now.date().isoformat()
    signals = []
    if (now.hour, now.minute) == (13, 37):
        signals.append(_signal(member_id, 'leet_timing', f'fun:leet:{guild_id}:{member_id}:{today}', stamp))
    if (now.hour, now.minute) in ((4, 20), (16, 20)):
        signals.append(_signal(member_id, 'blaze_it', f'fun:blaze:{guild_id}:{member_id}:{today}', stamp))
    name = holiday(now)
    if name:
        signals.append(_signal(member_id, name, f'fun:{name}:{guild_id}:{member_id}:{now.year}', stamp))
    return tuple(signals)


def early_bird_signal(guild_id, member_id, event_id, start_at) -> dict | None:
    start = local(start_at)
    if start.hour not in EARLY_HOURS:
        return None
    return _signal(member_id, 'early_bird', f'fun:early:{guild_id}:{event_id}:{start_at}:{member_id}', start_at)


def collector_signal(guild_id, member_id, before_games: int, after_games: int, occurred_at) -> dict | None:
    if before_games >= GAMES_FOR_COLLECTOR or after_games < GAMES_FOR_COLLECTOR:
        return None
    return _signal(member_id, 'games_collected_10', f'profile:games_collected_10:{guild_id}:{member_id}',
                   occurred_at, provider='profile')


class FunVoiceTracker:
    """Transient per-guild presence counters for voice fun achievements.

    ``present`` are humans in a non-AFK voice channel, ``alone`` the subset who
    are the only human there. A restart loses only unfinished streaks.
    """

    def __init__(self):
        self.streaks = {}   # (guild, member) -> (start_minute, last_minute)
        self.nights = {}    # (guild, member) -> (night_date, minutes, signalled)
        self.alone = {}     # (guild, member) -> alone minutes not yet signalled (cumulative)
        self.sent = set()   # dedupe keys already produced in this process

    def clear_guild(self, guild_id):
        for store in (self.streaks, self.nights, self.alone):
            for key in tuple(store):
                if key[0] == guild_id:
                    del store[key]

    def _emit(self, out, payload):
        if payload['dedupeKey'] in self.sent:
            return
        if len(self.sent) >= 50_000:
            self.sent.clear()
        self.sent.add(payload['dedupeKey'])
        out.append(payload)

    def sample(self, guild_id, present, alone, minute) -> tuple[dict, ...]:
        present, alone = set(present), set(alone) & set(present)
        stamp = minute * 60
        now = local(stamp)
        out = []
        for key in tuple(self.streaks):
            if key[0] == guild_id and key[1] not in present:
                del self.streaks[key]
        name = holiday(now)
        new_year = is_new_year_moment(now)
        for member_id in sorted(present):
            key = guild_id, member_id
            start, last = self.streaks.get(key, (minute, minute))
            if minute - last > MAX_GAP_MINUTES:
                start = minute
            self.streaks[key] = (start, minute)
            if minute - start >= MARATHON_MINUTES:
                self._emit(out, _signal(member_id, 'voice_marathon',
                                        f'fun:marathon:{guild_id}:{member_id}:{start}', stamp))
            if now.hour in NIGHT_HOURS:
                night = now.date().isoformat()
                day, minutes, signalled = self.nights.get(key, (night, 0, False))
                if day != night:
                    minutes, signalled = 0, False
                minutes += 1
                if minutes >= NIGHT_MINUTES and not signalled:
                    self._emit(out, _signal(member_id, 'night_owl', f'fun:owl:{guild_id}:{member_id}:{night}', stamp))
                    signalled = True
                self.nights[key] = (night, minutes, signalled)
            if member_id in alone:
                minutes = self.alone.get(key, 0) + 1
                if minutes >= ALONE_HOUR:
                    self._emit(out, _signal(member_id, 'alone_voice_hour',
                                            f'fun:alone:{guild_id}:{member_id}:{minute}', stamp))
                    minutes = 0
                self.alone[key] = minutes
            if name:
                self._emit(out, _signal(member_id, name, f'fun:{name}:{guild_id}:{member_id}:{now.year}', stamp))
            if new_year:
                self._emit(out, _signal(member_id, 'new_year', f'fun:new_year:{guild_id}:{member_id}:{now.year}',
                                        stamp))
        return tuple(out)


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
