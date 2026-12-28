"""Weekly team report (owner 2026-12-28): does the server grow, and do people stay?

Off until an administrator turns it on under ``/server manage`` → **Logs** → **Weekly Report**.
Counting starts at that moment. Only totals per calendar week (Berlin) are stored, never who
joined, talked or played; who is still here is read from Discord's own join dates. The report
goes to a private staff channel; a channel that normal members can see is refused.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import discord

from database import db
from services import streamer_invites
from services.server_service import ServerMessageError

BERLIN = ZoneInfo('Europe/Berlin')
HOUR = 10
KEEP_WEEKS = 60
WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')


def config_key(guild):
    return f'weekly_report:{guild.id}'


def stats_key(guild):
    return f'weekly_stats:{guild.id}'


def _read(key, default):
    raw = db.get_setting(key)
    return {**default, **(json.loads(raw) if raw else {})}


def config(guild):
    return _read(config_key(guild), {'enabled': False, 'channel': None, 'weekday': 0})


def stats(guild):
    return _read(stats_key(guild), {'since': 0, 'events_checked': 0, 'sent': '', 'weeks': {}})


def _save_stats(guild, data):
    for old in sorted(data['weeks'])[:-KEEP_WEEKS]:
        del data['weeks'][old]
    db.set_setting(stats_key(guild), json.dumps(data))


def monday(moment):
    """Start of the calendar week in Berlin; a date, so clock changes do not matter."""
    day = moment.astimezone(BERLIN).date() if isinstance(moment, datetime) else datetime.fromtimestamp(moment, BERLIN).date()
    return day - timedelta(days=day.weekday())


def add(guild, now, **amounts):
    if not config(guild)['enabled']:
        return
    data = stats(guild)
    row = data['weeks'].setdefault(monday(now).isoformat(), {})
    for name, amount in amounts.items():
        row[name] = row.get(name, 0) + amount
    _save_stats(guild, data)


# ---------------------------------------------------------------- settings

def channel(guild):
    """The chosen channel, or the private server log. None when it is gone."""
    from services import server_log_service
    chosen = config(guild)['channel']
    if chosen:
        found = guild.get_channel(chosen)
        return found if isinstance(found, discord.TextChannel) else None
    return server_log_service.channel(guild)


def problem(guild, target):
    from services.server_log_service import private_problem
    if target is None:
        return 'Choose a private staff channel first.'
    reason = private_problem(guild, target, '#' + target.name)
    return f'This channel does not work: {reason}.' if reason else None


def configure(guild, **changes):
    current = config(guild)
    if changes.get('channel'):
        if reason := problem(guild, guild.get_channel(changes['channel'])):
            raise ServerMessageError(reason)
    current.update(changes)
    db.set_setting(config_key(guild), json.dumps(current))


def set_enabled(guild, value, now):
    if value:
        if reason := problem(guild, channel(guild)):
            raise ServerMessageError(reason)
        if not config(guild)['enabled']:
            # A gap would look like a quiet week, so counting starts again.
            _save_stats(guild, {'since': int(now), 'events_checked': int(now), 'sent': '', 'weeks': {}})
    configure(guild, enabled=bool(value))


# ---------------------------------------------------------------- counting

def voice_minutes(guild):
    """People in voice together right now; alone, AFK and bots do not count."""
    from cogs.progression_activity import eligible_voice_members
    return sum(len(eligible_voice_members(guild, room)) for room in guild.voice_channels)


def count_events(guild, snapshot, now):
    """Sessions that started since the last check, with the players signed up at that moment."""
    if not config(guild)['enabled']:
        return
    data = stats(guild)
    for row in snapshot['occurrences']:
        if (row['status'] in ('scheduled', 'active', 'completed')
                and data['events_checked'] < row['startAt'] <= now):
            week = data['weeks'].setdefault(monday(row['startAt']).isoformat(), {})
            week['sessions'] = week.get('sessions', 0) + 1
            week['players'] = week.get('players', 0) + len(set(row['participants']))
    data['events_checked'] = int(now)
    _save_stats(guild, data)


def still_here(guild, start):
    """Members of today who joined for the first time in the week that begins on ``start``."""
    end = start + timedelta(days=7)
    return sum(1 for member in guild.members
               if not member.bot and member.joined_at and not member.flags.did_rejoin
               and start <= member.joined_at.astimezone(BERLIN).date() < end)


# ---------------------------------------------------------------- report

def _change(now, before):
    if before is None:
        return ''
    difference = now - before
    text = '±0' if not difference else f'{difference:+.1f}'.removesuffix('.0')
    return f' (week before: {before:g}, {text})'


def _range(start):
    end = start + timedelta(days=6)
    return f'{start.day} {start:%b} – {end.day} {end:%b}'


def build(guild, now, *, store=False):
    """The last full calendar week. ``store`` keeps the 7-day result for the next comparison."""
    data = stats(guild)
    week = monday(now) - timedelta(days=7)
    before, since = week - timedelta(days=7), datetime.fromtimestamp(data['since'], BERLIN)
    row = data['weeks'].get(week.isoformat(), {})
    # Only a week that was counted from its first day can be compared.
    complete = data['since'] and since.date() <= before
    old = data['weeks'].get(before.isoformat(), {}) if complete else None

    def line(label, name, *, scale=1):
        current = round(row.get(name, 0) / scale, 1)
        return f'- **{label}:** {current:g}' + _change(current, None if old is None else round(old.get(name, 0) / scale, 1))

    lines = [f'# 📊 Weekly report · {_range(week)}', line('New members', 'joined'), line('Members who left', 'left')]
    if old is not None:
        joined, kept = old.get('joined', 0), min(still_here(guild, before), old.get('joined', 0))
        text = f'- **Still here after a week:** {kept} of {joined} who joined {_range(before)}'
        earlier = data['weeks'].get((before - timedelta(days=7)).isoformat(), {})
        if 'kept' in earlier:
            text += f' (week before: {earlier["kept"]} of {earlier.get("joined", 0)})'
        lines.append(text)
        if store:
            data['weeks'].setdefault(before.isoformat(), {})['kept'] = kept
            _save_stats(guild, data)
    lines += [line('Hours together in voice', 'voice', scale=60), line('Event sessions', 'sessions'),
              line('Event sign-ups', 'players')]
    if streamer_invites.is_enabled(guild):
        year, number, _ = week.isocalendar()
        links = streamer_invites.totals(guild, f'{year}-W{number:02d}')
        lines.append(f"- **Joined through streamer links:** {sum(r['joined'] for r in links.values())}")
    if data['since'] and since.date() > week:
        lines.append(f'\n-# Counting started <t:{data["since"]}:f>, so this week is not complete.')
    elif old is None:
        lines.append('\n-# The comparison with the week before starts next week.')
    return '\n'.join(lines)


def due(guild, now):
    """The week to report on, once per week: on the chosen day from 10:00, later if the bot was offline."""
    current, data = config(guild), stats(guild)
    if not current['enabled']:
        return None
    local, week = datetime.fromtimestamp(now, BERLIN), monday(now) - timedelta(days=7)
    if (local.weekday(), local.hour) < (current['weekday'], HOUR) or data['sent'] == week.isoformat():
        return None
    # Nothing was counted in that week yet: wait for the first one with numbers.
    if datetime.fromtimestamp(data['since'], BERLIN).date() >= week + timedelta(days=7):
        return None
    return week


async def send_due(guild, now):
    week = due(guild, now)
    if week is None:
        return False
    target = channel(guild)
    if problem(guild, target):
        return False  # Never post numbers into a channel that became public; the settings show why.
    data = stats(guild)
    data['sent'] = week.isoformat()
    _save_stats(guild, data)  # Reserved first: an uncertain send is not repeated.
    await target.send(build(guild, now, store=True), allowed_mentions=discord.AllowedMentions.none())
    return True


def status_text(guild):
    current = config(guild)
    target = channel(guild)
    lines = ['# 📊 Weekly Report',
             'Once a week: new members, who stays, hours in voice and event sign-ups, compared with the week before. '
             'Totals only, no names, only for the team.', '',
             f"**Status:** {'✅ On' if current['enabled'] else 'Off'}",
             f'**Channel:** {target.mention if target else "none"}',
             f"**Day:** {WEEKDAYS[current['weekday']]} from {HOUR}:00 (Berlin), about the last full week"]
    if reason := problem(guild, target):
        lines.append(f'⚠️ {reason}')
    if not current['enabled']:
        lines.append('\nCounting starts when you turn it on.')
    return '\n'.join(lines)


def now():
    return time.time()
