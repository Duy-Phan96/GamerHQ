"""What a Streamer Card holds: links, games, live times, next lives, language, bio and clips (owner 2026-12-29).

Pure data and rendering; the setup pages are in ``services/streamer_setup.py`` and
posting is in ``services/streamer_area.py``. A stored card always keeps the plain fields
``link``, ``games``, ``when`` and ``about``: the website, collab search cards and
Get Featured read those. They are derived from the structured fields here.
"""
from __future__ import annotations

import re
import time
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord

from services.server_service import ServerMessageError

# key: (label, emoji, allowed hosts, address for a typed name or None)
PLATFORMS = {
    'twitch': ('Twitch', '🟣', ('twitch.tv',), 'https://www.twitch.tv/{}'),
    'youtube': ('YouTube', '🔴', ('youtube.com', 'youtu.be'), 'https://www.youtube.com/@{}'),
    'kick': ('Kick', '🟢', ('kick.com',), 'https://kick.com/{}'),
    'tiktok': ('TikTok', '🎵', ('tiktok.com',), 'https://www.tiktok.com/@{}'),
    'instagram': ('Instagram', '📸', ('instagram.com',), 'https://www.instagram.com/{}'),
    'x': ('X', '🐦', ('x.com', 'twitter.com'), 'https://x.com/{}'),
    'facebook': ('Facebook', '📘', ('facebook.com', 'fb.gg'), 'https://www.facebook.com/{}'),
    'threads': ('Threads', '🧵', ('threads.net', 'threads.com'), 'https://www.threads.net/@{}'),
    'bluesky': ('Bluesky', '🦋', ('bsky.app',), 'https://bsky.app/profile/{}'),
    'snapchat': ('Snapchat', '👻', ('snapchat.com',), 'https://www.snapchat.com/add/{}'),
    'reddit': ('Reddit', '👽', ('reddit.com',), 'https://www.reddit.com/user/{}'),
    'discord': ('Discord', '💬', ('discord.gg', 'discord.com'), None),
}
STREAMS = ('twitch', 'youtube', 'kick', 'tiktok')  # The first one set is the main link.
LINK_LIMIT, MAX_GAMES, GAME_LIMIT, TEXT_LIMIT, ABOUT_LIMIT = 200, 6, 60, 100, 300
MAX_TIMES, MAX_LIVES, TITLE_LIMIT, LOOKAHEAD_DAYS = 7, 10, 60, 14
SHOWN_LIVES, WEBSITE_LIVES = 2, 5  # More than two made the card too full (owner 2026-12-29).
NO_TIMES = 'No fixed times yet'
WEEKDAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')
DEFAULT_ZONE = 'Europe/Berlin'
# At most 25: they fit in one Discord select.
ZONES = {
    'Europe/Berlin': 'Berlin, Vienna, Paris, Madrid', 'Europe/London': 'London, Dublin, Lisbon',
    'Europe/Athens': 'Athens, Helsinki, Bucharest', 'Europe/Kyiv': 'Kyiv', 'Europe/Istanbul': 'Istanbul',
    'Europe/Moscow': 'Moscow', 'Africa/Casablanca': 'Casablanca', 'Africa/Lagos': 'Lagos',
    'Africa/Johannesburg': 'Johannesburg', 'Asia/Dubai': 'Dubai', 'Asia/Karachi': 'Karachi',
    'Asia/Kolkata': 'Mumbai, New Delhi', 'Asia/Ho_Chi_Minh': 'Ho Chi Minh City, Bangkok',
    'Asia/Singapore': 'Singapore, Manila', 'Asia/Tokyo': 'Tokyo, Seoul', 'Australia/Sydney': 'Sydney, Melbourne',
    'Pacific/Auckland': 'Auckland', 'UTC': 'UTC', 'America/Sao_Paulo': 'São Paulo',
    'America/Argentina/Buenos_Aires': 'Buenos Aires', 'America/New_York': 'New York, Toronto',
    'America/Chicago': 'Chicago', 'America/Mexico_City': 'Mexico City', 'America/Denver': 'Denver',
    'America/Los_Angeles': 'Los Angeles, Vancouver',
}


# ---------------------------------------------------------------- links

def platform_of(url):
    host = (urlsplit(url).hostname or '').lower()
    return next((key for key, (_, _, hosts, _) in PLATFORMS.items()
                 if any(host == known or host.endswith('.' + known) for known in hosts)), None)


def parse_link(platform, value):
    """A link or just the name on that platform. Only the platform's own address is accepted."""
    from services.url_service import validate_url
    label, _, hosts, template = PLATFORMS[platform]
    value = str(value or '').strip()
    problem = ValueError(f'That is not a {label} link. ' + (
        f'Use your {label} name or the full link, for example {template.format("yourname")}.' if template
        else 'Use an invite link, for example https://discord.gg/yourserver.'))
    typed = value.lower().removeprefix('https://').removeprefix('http://').removeprefix('www.')
    if '/' not in value and typed not in hosts:
        if template is None or not re.fullmatch(r'@?[\w.\-]{2,60}', value):
            raise problem
        value = template.format(value.lstrip('@'))
    value = re.sub(r'^http://', 'https://', value, flags=re.IGNORECASE)
    if '://' not in value:
        value = f'https://{value}'
    try:
        validate_url(value)
    except ServerMessageError:
        raise problem from None
    path = urlsplit(value).path.strip('/')
    if len(value) > LINK_LIMIT or platform_of(value) != platform or not path:
        raise problem
    if platform == 'discord' and (urlsplit(value).hostname or '').lower().endswith('discord.com') \
            and not path.startswith('invite/'):
        raise problem
    return value


# ---------------------------------------------------------------- times

def zone(name):
    try:
        return ZoneInfo(name if name in ZONES else DEFAULT_ZONE)
    except ZoneInfoNotFoundError:
        return ZoneInfo('UTC')


def zone_name(data):
    return data.get('zone') if data.get('zone') in ZONES else DEFAULT_ZONE


def parse_time(value):
    """``20:00``, ``20``, ``8 PM`` or ``8:30pm`` as ``HH:MM``."""
    match = re.fullmatch(r'(\d{1,2})(?:[:.](\d{2}))?\s*(?:h|uhr)?\s*(am|pm)?', str(value or '').strip().lower())
    hour, minute = (int(match[1]), int(match[2] or 0)) if match else (99, 0)
    if match and match[3]:
        hour = hour % 12 + (12 if match[3] == 'pm' else 0) if 1 <= hour <= 12 else 99
    if hour == 24 and minute == 0:
        hour = 0
    if hour > 23 or minute > 59:
        raise ValueError(f'“{str(value)[:20]}” is not a time. Write it like 20:00 or 8 PM.')
    return f'{hour:02d}:{minute:02d}'


def _moments(day, start, end, tz):
    def at(moment, clock):
        hour, minute = map(int, clock.split(':'))
        return int(datetime(moment.year, moment.month, moment.day, hour, minute, tzinfo=tz).timestamp())
    begin = at(day, start)
    if not end:
        return begin, None
    finish = at(day, end)
    return begin, finish if finish > begin else at(day + timedelta(days=1), end)


def live_time(days, start, end=''):
    chosen = sorted({int(day) for day in days if str(day).isdecimal() and int(day) < 7})
    if not chosen:
        raise ValueError('Choose at least one weekday.')
    entry = {'days': chosen, 'start': parse_time(start), 'end': parse_time(end) if str(end or '').strip() else None}
    if entry['end'] == entry['start']:
        raise ValueError('Start and end are the same time.')
    return entry


def one_live(day, start, end, title, zone_id, now=None):
    begin, finish = _moments(date.fromisoformat(day), parse_time(start),
                             parse_time(end) if str(end or '').strip() else None, zone(zone_id))
    if begin <= (time.time() if now is None else now):
        raise ValueError('That time is already over.')
    return {'at': begin, 'end': finish, 'title': str(title or '').strip()[:TITLE_LIMIT]}


def _days_text(days):
    if len(days) == 7:
        return 'Every day'
    if len(days) > 2 and days == list(range(days[0], days[-1] + 1)):
        return f'{WEEKDAYS[days[0]]}–{WEEKDAYS[days[-1]]}'
    return ', '.join(WEEKDAYS[day] for day in days)


def time_text(entry):
    return f'{_days_text(entry["days"])} · {entry["start"]}' + (f'–{entry["end"]}' if entry.get('end') else '')


def _over(live, now):
    return (live.get('end') or live['at'] + 3600) <= now


def upcoming(data, now=None, limit=WEBSITE_LIVES):
    """Next lives: single dates plus the weekly times, without the cancelled ones."""
    now = time.time() if now is None else now
    found = {live['at']: live for live in data.get('lives') or () if not _over(live, now)}
    tz, cancelled = zone(zone_name(data)), set(data.get('cancelled') or ())
    today = datetime.fromtimestamp(now, tz).date()
    for offset in range(-1, LOOKAHEAD_DAYS):  # Yesterday's stream may still run after midnight.
        day = today + timedelta(days=offset)
        for entry in data.get('times') or ():
            if day.weekday() in entry['days']:
                begin, finish = _moments(day, entry['start'], entry.get('end'), tz)
                live = {'at': begin, 'end': finish, 'title': '', 'weekly': True}
                if begin not in cancelled and not _over(live, now):
                    found.setdefault(begin, live)
    return [found[key] for key in sorted(found)][:limit]


# ---------------------------------------------------------------- the stored card

def upgrade(data):
    """A card saved before 2026-12-29 or on the website gets the structured fields. Returns a copy."""
    data = dict(data or {})
    if not isinstance(data.get('links'), dict):
        platform = platform_of(data.get('link') or '')
        data['links'] = {platform: data['link']} if platform else {}
    if not isinstance(data.get('game_list'), list):
        data['game_list'] = split_games(data.get('games'))
    if not isinstance(data.get('times'), list):
        data['times'] = []
        note = data.get('when') or ''
        data['when_note'] = '' if note == NO_TIMES else note
    data.setdefault('when_note', '')
    for key in ('lives', 'cancelled', 'languages'):
        if not isinstance(data.get(key), list):
            data[key] = []
    data['zone'], data['clips'] = zone_name(data), data.get('clips') is True
    data.setdefault('about', '')
    return data


def split_games(text):
    parts = (part.strip()[:GAME_LIMIT] for part in re.split(r'[,;\n]', text or ''))
    return list(dict.fromkeys(filter(None, parts)))[:MAX_GAMES]


def _fit(parts, separator):
    """As many whole parts as fit the plain field, so the website can save it back."""
    shown = []
    for index, part in enumerate(parts):
        rest = len(parts) - index - 1
        tail = f' +{rest}' if rest else ''
        if len(separator.join([*shown, part]) + tail) > TEXT_LIMIT:
            return separator.join(shown) + f' +{rest + 1}' if shown else part[:TEXT_LIMIT]
        shown.append(part)
    return separator.join(shown)


def finish(data, now=None):
    """Drop what is over and renew the plain fields."""
    now = time.time() if now is None else now
    data = upgrade(data)
    order = list(dict.fromkeys([data.get('main'), *STREAMS]))
    main = next((key for key in order if key in STREAMS and data['links'].get(key)), None)
    data['main'], data['link'] = main, data['links'].get(main, '')
    data['games'] = _fit(data['game_list'], ', ')
    if data['times']:
        data['when_note'] = ''
        city = ZONES[data['zone']].split(',')[0]
        data['when'] = _fit([time_text(entry).replace(' · ', ' ') for entry in data['times']], '; ')
        if len(f'{data["when"]} ({city} time)') <= TEXT_LIMIT:
            data['when'] += ' (UTC)' if city == 'UTC' else f' ({city} time)'
    else:
        data['when'] = data['when_note'] or NO_TIMES
    data['lives'] = sorted((live for live in data['lives'] if not _over(live, now)), key=lambda live: live['at'])
    data['cancelled'] = sorted(at for at in data['cancelled'] if at > now - 86400)
    return data


def from_website(previous, values):
    """The website edits only the plain fields; what it left unchanged keeps its structure."""
    if not previous:
        return finish(values)
    data = finish(previous)
    if values['link'] != data['link']:
        platform = platform_of(values['link'])
        data['links'] = {key: url for key, url in data['links'].items() if key != data['main']}
        data['links'][platform], data['main'] = values['link'], platform
    if values['games'] != data['games']:
        data['game_list'] = split_games(values['games'])
    if values['when'] != data['when']:
        data['times'], data['when_note'] = [], values['when']
    data['about'], data['languages'] = values['about'], values['languages']
    return finish(data)


def missing(data):
    data = finish(data)
    return [text for text, done in (('a stream link', data['link']), ('at least one game', data['game_list']),
                                    ('your bio', data['about'])) if not done]


# ---------------------------------------------------------------- texts

def clean(value):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(value))


def link_items(data):
    return [(key, *PLATFORMS[key][:2], data['links'][key]) for key in PLATFORMS if data['links'].get(key)]


def times_lines(data):
    if data['times']:
        return [f'**{_days_text(entry["days"])}** · {entry["start"]}' + (f'–{entry["end"]}' if entry.get('end') else '')
                for entry in data['times']] + [f'-# Time zone: {ZONES[data["zone"]]}']
    return [clean(data['when_note'])] if data['when_note'] else []


def live_line(live):
    """Title first, date and time next to it (owner 2026-12-29)."""
    title = clean(live['title']) if live.get('title') else 'Live stream'
    return f'**{title}** · <t:{live["at"]}:f>' + (f' – <t:{live["end"]}:t>' if live.get('end') else '')


def render(member, data, now=None, event=None, follow=None):
    """The public card as a layout message with one button per link.

    ``event``: the streamer's next public GamerHQ event as ``{'title', 'at', 'url'}``.
    ``follow``: the button to follow the streamer on this server, only while they allow it."""
    from services.event_languages import label
    data = finish(data, now)
    ui = discord.ui
    head = f'## 🎥 {clean(member.display_name)[:80]}'
    if label(data['languages']):
        head += f'\n{label(data["languages"])}'
    head += f'\n{clean(data["about"])}'
    avatar = getattr(getattr(member, 'display_avatar', None), 'url', None)
    body = [ui.Section(head, accessory=ui.Thumbnail(avatar)) if isinstance(avatar, str) else ui.TextDisplay(head),
            ui.Separator(), ui.TextDisplay('### 🎮 Games\n' + ' · '.join(clean(game) for game in data['game_list']))]
    if lines := times_lines(data):
        body.append(ui.TextDisplay('### 🗓️ Usually live\n' + '\n'.join(lines)))
    if lives := upcoming(data, now, SHOWN_LIVES):
        body.append(ui.TextDisplay('### ⏰ Next planned lives\n' + '\n'.join(map(live_line, lives))
                                   + '\n-# Shown in your own time zone.'))
    if event and not _over(event, time.time() if now is None else now):
        body.append(ui.Section('### 📅 Next GamerHQ event\n' + live_line(event),
                               accessory=ui.Button(label='Open Event', url=event['url'])))
    links = link_items(data)
    links.sort(key=lambda item: item[0] != data['main'])
    # Discord links open the profile there; no platform lets a bot follow for a member (owner 2026-12-29).
    buttons = [ui.Button(label=f'Watch on {name}' if key == data['main'] else 'Join Discord' if key == 'discord'
                         else f'Follow on {name}', emoji=emoji, url=url)
               for key, name, emoji, url in links]
    body += [ui.ActionRow(*buttons[start:start + 5]) for start in range(0, len(buttons), 5)]
    if follow is not None:
        body.append(ui.ActionRow(follow))
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(*body, accent_colour=discord.Colour.purple()))
    return view


def website_fields(data, now=None):
    """The structured part for the website, next to the plain fields."""
    data = finish(data, now)

    def iso(moment):
        return datetime.fromtimestamp(moment, ZoneInfo('UTC')).strftime('%Y-%m-%dT%H:%M:%SZ') if moment else None
    return {'links': [{'platform': key, 'name': name, 'url': url} for key, name, _, url in link_items(data)],
            'gameList': data['game_list'],
            'liveTimes': [{'days': entry['days'], 'start': entry['start'], 'end': entry.get('end')}
                          for entry in data['times']],
            'timeZone': data['zone'] if data['times'] else None,
            'nextStreams': [{'startsAt': iso(live['at']), 'endsAt': iso(live.get('end')), 'title': live['title'] or None}
                            for live in upcoming(data, now)]}
