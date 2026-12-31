"""Setting up a Streamer Card step by step (owner 2026-12-29).

``#streamer-setup`` shows one button per step: links, games, live times, next lives,
language, bio and clips. Each opens a private page. Before the first **Publish Card**
everything is a private draft; afterwards every change is on the card at once.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

import discord
from discord import ui

from database import db
from services import streamer_area as area, streamer_profile as profile, website_consent
from services.event_languages import LANGUAGES, clean as clean_languages, label as language_label
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)

ERRORS = (ValueError, PermissionError, ServerMessageError, discord.HTTPException)
HEADER = '# 🎙️ Your Streamer Card'
NEED_ROLE = 'Streamer cards are for members with the Streamer role. Join as a Streamer first.'
# page: (title, what it is for, button)
STEPS = {
    'links': ('🔗 Links', 'Your channels: Twitch, YouTube, Kick, TikTok, Instagram, X, Discord and more.', 'Edit Links'),
    'games': ('🎮 Games', 'The games you want to show on your card.', 'Edit Games'),
    'times': ('🗓️ Live times', 'The weekdays and times you are usually live.', 'Edit Live Times'),
    'lives': ('⏰ Next planned lives', 'Your next streams as a calendar. Add single dates or cancel one.', 'Edit Next Lives'),
    'language': ('💬 Language', 'The language you stream in, and a second one if you like.', 'Edit Language'),
    'bio': ('📝 Bio', 'A few sentences about you and your stream.', 'Edit Bio'),
    'settings': ('⚙️ Settings', 'Your time zone, clips and other permissions.', 'Edit Settings'),
}


def entry_text():
    return (f'{HEADER}\nShow the community who you are and when you are live. Go through the steps in any order. '
            'Only you see what you enter until you press **Publish Card**. After that, changes show right away.')


def is_entry(message):
    first = next(iter(getattr(message, 'components', None) or ()), None)
    return str(getattr(first, 'content', None) or '').startswith(HEADER)


async def open_page(interaction, page='home'):
    """Open one step privately, from #streamer-setup or the streamer guide."""
    if not interaction.guild or not area.is_streamer(interaction.user):
        return await interaction.response.send_message(NEED_ROLE, ephemeral=True)
    if page == 'bio':
        data, _ = area.load_setup(interaction.guild.id, interaction.user.id)
        return await interaction.response.send_modal(BioModal(data, fresh=True))
    await interaction.response.send_message(view=Panel(interaction.guild, interaction.user, page), ephemeral=True,
                                            allowed_mentions=discord.AllowedMentions.none())


async def commit(interaction, change, page, *, fresh=False, saved='✅ Saved.', typed=None, state=None, problems=()):
    """Save one step and show the page again. ``fresh``: there is no private page yet, so open one.

    ``problems``: what ``change`` had to skip while it kept the rest."""
    if fresh:
        await interaction.response.defer(ephemeral=True, thinking=True)
    else:
        await interaction.response.defer()
    guild, member = interaction.guild, interaction.user
    try:
        published = await area.change_card(guild, member, change)
        note, typed = saved + (' Your card is updated.' if published else ''), None
        note += ''.join(f'\n⚠️ {text}' for text in problems)
    except discord.HTTPException as error:
        log.warning('Streamer card not updated guild=%s (%s)', guild.id, type(error).__name__)
        note = '⚠️ Discord did not accept the change. Please try again.'
    except (ValueError, PermissionError, ServerMessageError) as error:
        note = f'⚠️ {str(error)[:900]}'
    await interaction.edit_original_response(view=Panel(guild, member, page, note=note, typed=typed, **(state or {})),
                                             allowed_mentions=discord.AllowedMentions.none())


# ---------------------------------------------------------------- forms

def _field(text, *, value=None, placeholder=None, required=False, maximum=100, description=None,
           style=discord.TextStyle.short):
    return ui.Label(text=text, description=description, component=ui.TextInput(
        default=value or None, placeholder=placeholder, required=required, max_length=maximum, style=style))


class LinksModal(ui.Modal, title='Your Links'):
    def __init__(self, data, platforms):
        super().__init__(timeout=900)
        self.fields = {}
        for key in platforms:
            name, _, _, template = profile.PLATFORMS[key]
            self.fields[key] = _field(name, value=data['links'].get(key), maximum=profile.LINK_LIMIT,
                                      description='Empty the field to remove it.' if data['links'].get(key) else None,
                                      placeholder='Your name or the full link' if template else 'https://discord.gg/…')
            self.add_item(self.fields[key])

    async def on_submit(self, interaction):
        problems = []

        def change(data):
            # One wrong link must not throw away the others.
            problems.clear()
            before = dict(data['links'])
            for key, field in self.fields.items():
                value = (field.component.value or '').strip()
                try:
                    if value:
                        data['links'][key] = profile.parse_link(key, value)
                    else:
                        data['links'].pop(key, None)
                except ValueError as error:
                    problems.append(str(error)[:300])
            if problems and data['links'] == before:
                raise ValueError('\n⚠️ '.join(problems))
        await commit(interaction, change, 'links', problems=problems, state={'platforms': list(self.fields)})


class BioModal(ui.Modal, title='Your Bio'):
    def __init__(self, data, fresh=False):
        super().__init__(timeout=900)
        self.fresh = fresh
        self.bio = _field('About you and your stream', value=data['about'], required=True, maximum=profile.ABOUT_LIMIT,
                          style=discord.TextStyle.paragraph,
                          placeholder='What do you play, how is the mood, who should drop by?')
        self.add_item(self.bio)

    async def on_submit(self, interaction):
        def change(data):
            data['about'] = (self.bio.component.value or '').strip()
            if not data['about']:
                raise ValueError('Write at least a few words.')
        await commit(interaction, change, 'home', fresh=self.fresh)


class SearchModal(ui.Modal, title='Search Game'):
    def __init__(self, panel):
        super().__init__(timeout=300)
        self.panel = panel
        self.query = _field('Game', placeholder='Leave empty to see all games', maximum=60)
        self.add_item(self.query)

    async def on_submit(self, interaction):
        await self.panel.show(interaction, 'games', query=(self.query.component.value or '').strip())


class OtherGameModal(ui.Modal, title='Add Another Game'):
    def __init__(self, panel):
        super().__init__(timeout=300)
        self.panel = panel
        self.name = _field('Game or topic', placeholder='A game that is not in our list, or Just Chatting', required=True,
                           maximum=profile.GAME_LIMIT)
        self.add_item(self.name)

    async def on_submit(self, interaction):
        def change(data):
            _set_games(data, [*data['game_list'], *profile.split_games(self.name.component.value)])
        await commit(interaction, change, 'games', state=self.panel.games_state())


class TimeModal(ui.Modal, title='Add Live Time'):
    def __init__(self, data, typed=None):
        super().__init__(timeout=900)
        typed = typed or {}
        names = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
        self.days = ui.Label(text='Weekdays', component=ui.Select(
            placeholder='Choose one or more days', min_values=1, max_values=7,
            options=[discord.SelectOption(label=name, value=str(day), default=str(day) in typed.get('days', ()))
                     for day, name in enumerate(names)]))
        self.start = _field('From', value=typed.get('start'), placeholder='20:00', required=True, maximum=10,
                            description=f'Time zone: {profile.ZONES[data["zone"]]}')
        self.end = _field('Until (optional)', value=typed.get('end'), placeholder='23:00', maximum=10)
        for item in (self.days, self.start, self.end):
            self.add_item(item)

    async def on_submit(self, interaction):
        typed = {'days': list(self.days.component.values), 'start': self.start.component.value,
                 'end': self.end.component.value}

        def change(data):
            entry = profile.live_time(typed['days'], typed['start'], typed['end'])
            if entry not in data['times']:
                if len(data['times']) >= profile.MAX_TIMES:
                    raise ValueError(f'You can add up to {profile.MAX_TIMES} live times. Remove one first.')
                data['times'].append(entry)
                data['times'].sort(key=lambda item: (item['days'], item['start']))
        await commit(interaction, change, 'times', typed=typed)


class LiveModal(ui.Modal, title='Add a Stream'):
    def __init__(self, data, typed=None):
        super().__init__(timeout=900)
        typed = typed or {}
        today = datetime.now(profile.zone(data['zone'])).date()
        days = [today + timedelta(days=offset) for offset in range(25)]
        self.day = ui.Label(text='Day', component=ui.Select(placeholder='Choose a day', options=[
            discord.SelectOption(label=('Today, ' if day == today else '') + _date(day), value=day.isoformat(),
                                 default=day.isoformat() == typed.get('day')) for day in days]))
        self.start = _field('From', value=typed.get('start'), placeholder='20:00', required=True, maximum=10,
                            description=f'Time zone: {profile.ZONES[data["zone"]]}')
        self.end = _field('Until (optional)', value=typed.get('end'), placeholder='23:00', maximum=10)
        self.name = _field('What is planned? (optional)', value=typed.get('title'), maximum=profile.TITLE_LIMIT,
                           placeholder='Ranked with viewers')
        for item in (self.day, self.start, self.end, self.name):
            self.add_item(item)

    async def on_submit(self, interaction):
        typed = {'day': next(iter(self.day.component.values), ''), 'start': self.start.component.value,
                 'end': self.end.component.value, 'title': self.name.component.value}

        def change(data):
            live = profile.one_live(typed['day'], typed['start'], typed['end'], typed['title'], data['zone'])
            data['lives'] = [item for item in data['lives'] if item['at'] != live['at']]
            if len(data['lives']) >= profile.MAX_LIVES:
                raise ValueError(f'You can plan up to {profile.MAX_LIVES} single streams. Remove one first.')
            data['lives'].append(live)
        await commit(interaction, change, 'lives', typed=typed)


def _date(day: date):
    return f'{day:%a}, {day.day} {day:%b}'


def _set_games(data, names):
    names = list(dict.fromkeys(names))
    if len(names) > profile.MAX_GAMES:
        raise ValueError(f'A card shows up to {profile.MAX_GAMES} games. Remove one first.')
    data['game_list'] = names


# ---------------------------------------------------------------- private pages

class Panel(ui.LayoutView):
    PAGE_SIZE = 25

    def __init__(self, guild, member, page='home', *, note='', typed=None, query='', position=0, platforms=()):
        super().__init__(timeout=900)
        self.guild, self.member, self.page = guild, member, page
        self.typed, self.query, self.position = typed, query, position
        self.platforms = [key for key in platforms if key in profile.PLATFORMS]
        self.data, self.message_id = area.load_setup(guild.id, member.id)
        self.box = ui.Container(accent_colour=discord.Colour.purple())
        getattr(self, f'_{page}')()
        if page != 'home':
            self.box.add_item(ui.Separator())
            self.row(self.button('Back to My Card', self.go('home'), emoji='↩️'))
        if note:
            self.box.add_item(ui.TextDisplay(note))
        self.add_item(self.box)

    async def interaction_check(self, interaction):
        if interaction.user.id == self.member.id and area.is_streamer(interaction.user):
            return True
        await interaction.response.send_message(NEED_ROLE, ephemeral=True)
        return False

    async def show(self, interaction, page, **state):
        self.stop()
        await interaction.response.edit_message(view=Panel(interaction.guild, interaction.user, page, **state),
                                                allowed_mentions=discord.AllowedMentions.none())

    # small builders
    def text(self, value):
        self.box.add_item(ui.TextDisplay(value))

    def row(self, *items):
        self.box.add_item(ui.ActionRow(*items))

    def button(self, label, callback, *, style=discord.ButtonStyle.secondary, emoji=None, disabled=False):
        item = ui.Button(label=label, style=style, emoji=emoji, disabled=disabled)
        item.callback = callback
        return item

    def select(self, placeholder, options, callback, *, least=1, most=1):
        item = ui.Select(placeholder=placeholder, options=options, min_values=least, max_values=most)

        async def chosen(interaction):
            await callback(interaction, list(item.values))
        item.callback = chosen
        self.row(item)

    def go(self, page):
        async def callback(interaction):
            if page == 'bio':
                return await interaction.response.send_modal(BioModal(self.data))
            await self.show(interaction, page)
        return callback

    def head(self, page):
        title, about, _ = STEPS[page]
        self.text(f'## {title}\n{about}')

    # pages
    def summary(self, page):
        data = self.data
        if page == 'links':
            return ' · '.join(f'{emoji} {name}' for _, name, emoji, _ in profile.link_items(data))
        if page == 'games':
            return ' · '.join(map(profile.clean, data['game_list']))
        if page == 'times':
            return '\n'.join(profile.times_lines(data))
        if page == 'lives':
            return '\n'.join(map(profile.live_line, profile.upcoming(data, limit=profile.SHOWN_LIVES)))
        if page == 'language':
            return language_label(data['languages'])
        if page == 'bio':
            return profile.clean(data['about'])
        return f'{profile.ZONES[data["zone"]]}\nClips: {"✅ Allowed" if data["clips"] else "Off"}'

    def _home(self):
        left = profile.missing(self.data)
        if self.message_id:
            state = '🟢 Your card is live. Every change is on it at once.'
            if website_consent.offered(self.guild) and website_consent.given(website_consent.STREAMER, self.member):
                state += '\nIt is also on the GamerHQ website, with your links, times and next lives.'
        elif left:
            state = '🟡 Not published yet. Still needed: ' + ', '.join(left) + '.'
        else:
            state = '🟡 Ready. Look at the preview, then press **Publish Card**.'
        self.text(f'## 🎙️ Your Streamer Card\n{state}')
        self.box.add_item(ui.Separator())
        for page, (title, _, label) in STEPS.items():
            self.box.add_item(ui.Section(f'**{title}**\n{self.summary(page) or "-# Nothing yet"}',
                                         accessory=self.button(label, self.go(page))))
        self.box.add_item(ui.Separator())
        items = [self.button('Preview', self.preview, emoji='👀')]
        if not self.message_id:
            items.append(self.button('Publish Card', self.publish, style=discord.ButtonStyle.success,
                                     disabled=bool(left)))
        elif target := area.channel(self.guild, 'streamer-cards'):
            items.append(ui.Button(label='Open My Card', url=(
                f'https://discord.com/channels/{self.guild.id}/{target.id}/{self.message_id}')))
        self.row(*items)

    async def preview(self, interaction):
        await interaction.response.send_message(view=area.render_card(interaction.user, self.data), ephemeral=True,
                                                allowed_mentions=discord.AllowedMentions.none())

    async def publish(self, interaction):
        await interaction.response.defer()
        try:
            await area.publish_card(interaction.guild, interaction.user)
            note = '✅ Your card is live.'
        except ERRORS as error:
            note = f'⚠️ {str(error)[:900]}'
        await interaction.edit_original_response(view=Panel(interaction.guild, interaction.user, note=note),
                                                 allowed_mentions=discord.AllowedMentions.none())

    def _links(self):
        self.head('links')
        shown = profile.link_items(self.data)
        self.text('\n'.join(f'{emoji} **{name}** · {url}' for _, name, emoji, url in shown) or '-# Nothing yet')

        async def pick(interaction, values):
            await self.show(interaction, 'links', platforms=values)

        async def edit(interaction):
            await interaction.response.send_modal(LinksModal(self.data, self.platforms))
        self.select('Choose your platforms', [
            discord.SelectOption(label=name, value=key, emoji=emoji,
                                 description='Added' if key in self.data['links'] else None,
                                 default=key in self.platforms)
            for key, (name, emoji, _, _) in profile.PLATFORMS.items()], pick, most=5)
        self.row(self.button('Edit Links', edit, style=discord.ButtonStyle.primary, emoji='✏️',
                             disabled=not self.platforms))
        self.text('-# Choose up to 5 platforms, then press **Edit Links** to add, change or remove them. '
                  'At least one of Twitch, YouTube, Kick or TikTok is needed.')
        streams = [key for key in profile.STREAMS if key in self.data['links']]
        if len(streams) > 1:
            async def main(interaction, values):
                await commit(interaction, lambda data: data.update(main=values[0]), 'links')
            self.select('Main stream', [discord.SelectOption(
                label=f'Main stream: {profile.PLATFORMS[key][0]}', value=key, emoji=profile.PLATFORMS[key][1],
                default=key == self.data['main']) for key in streams], main)

    def games_state(self):
        return {'query': self.query, 'position': self.position}

    def _games(self):
        from services.event_game_link import search_games
        self.head('games')
        self.text(self.summary('games') or '-# Nothing yet')
        library = sorted((game for game in db.get_all_games(active_only=True) if 0 < len(game['name']) <= 60),
                         key=lambda game: game['name'].casefold())
        found = [game['name'] for game in (search_games(self.query, library) if self.query else library)]
        pages = max(1, -(-len(found) // self.PAGE_SIZE))
        self.position = min(max(self.position, 0), pages - 1)
        shown = found[self.position * self.PAGE_SIZE:(self.position + 1) * self.PAGE_SIZE]
        chosen = self.data['game_list']
        if shown:
            async def choose(interaction, values):
                picked = [shown[int(value)] for value in values]

                def change(data):
                    kept = [name for name in data['game_list'] if name not in shown or name in picked]
                    _set_games(data, [*kept, *picked])
                await commit(interaction, change, 'games', state=self.games_state())
            self.select(f'{shown[0][:40]} – {shown[-1][:40]} (page {self.position + 1} of {pages})', [
                discord.SelectOption(label=name, value=str(index), default=name in chosen)
                for index, name in enumerate(shown)], choose, least=0, most=min(profile.MAX_GAMES, len(shown)))
        else:
            self.text(f'No game found for **{profile.clean(self.query)}**. Use **Other Game** to type it.'
                      if self.query else 'Use **Other Game** to type your games.')

        def turn(step):
            async def callback(interaction):
                await self.show(interaction, 'games', query=self.query, position=self.position + step)
            return callback

        async def search(interaction):
            await interaction.response.send_modal(SearchModal(self))

        async def other(interaction):
            await interaction.response.send_modal(OtherGameModal(self))
        self.row(self.button('Previous Games', turn(-1), disabled=self.position == 0),
                 self.button('Next Games', turn(1), disabled=self.position >= pages - 1),
                 self.button('Search Game', search, emoji='🔎', style=discord.ButtonStyle.primary),
                 self.button('Other Game', other))
        if chosen:
            async def remove(interaction, values):
                names = {chosen[int(value)] for value in values}
                await commit(interaction, lambda data: data.update(
                    game_list=[name for name in data['game_list'] if name not in names]), 'games',
                    state=self.games_state())
            self.select('Remove games', [discord.SelectOption(label=name, value=str(index))
                                         for index, name in enumerate(chosen)], remove, most=len(chosen))
        self.text(f'-# Up to {profile.MAX_GAMES} games.')

    def _times(self):
        self.head('times')
        self.text('\n'.join(profile.times_lines(self.data)) or '-# Nothing yet')
        self.text('-# You change your time zone under **Settings**.')

        async def add(interaction):
            await interaction.response.send_modal(TimeModal(self.data, self.typed))
        self.row(self.button('Add Live Time', add, style=discord.ButtonStyle.primary, emoji='➕'))
        if times := self.data['times']:
            async def remove(interaction, values):
                gone = [times[int(value)] for value in values]
                await commit(interaction, lambda data: data.update(
                    times=[entry for entry in data['times'] if entry not in gone]), 'times')
            self.select('Remove live times', [discord.SelectOption(label=profile.time_text(entry), value=str(index))
                                              for index, entry in enumerate(times)], remove, most=len(times))

    def _lives(self):
        self.head('lives')
        lives = profile.upcoming(self.data, limit=25)
        self.text('\n'.join(map(profile.live_line, lives[:10])) or '-# Nothing yet')
        self.text(f'-# Your live times fill the next {profile.LOOKAHEAD_DAYS} days on their own. The card shows the next '
                  f'{profile.SHOWN_LIVES}, for everyone in their own time zone.')

        async def add(interaction):
            await interaction.response.send_modal(LiveModal(self.data, self.typed))
        self.row(self.button('Add a Stream', add, style=discord.ButtonStyle.primary, emoji='➕'))
        if lives:
            tz = profile.zone(self.data['zone'])

            def name(live):
                moment = datetime.fromtimestamp(live['at'], tz)
                return f'{_date(moment.date())} · {moment:%H:%M}' + (f' · {live["title"]}' if live['title'] else '')

            async def cancel(interaction, values):
                gone = {int(value) for value in values}

                def change(data):
                    data['lives'] = [live for live in data['lives'] if live['at'] not in gone]
                    data['cancelled'] = sorted({*data['cancelled'], *gone})
                await commit(interaction, change, 'lives', saved='✅ Cancelled.')
            self.select('Cancel streams', [discord.SelectOption(label=name(live)[:100], value=str(live['at']))
                                           for live in lives], cancel, most=len(lives))

    def _language(self):
        self.head('language')
        self.text(self.summary('language') or '-# Nothing yet')
        current = [*self.data['languages'], '', ''][:2]

        def options(empty, selected):
            return [discord.SelectOption(label=empty, value='none'), *(
                discord.SelectOption(label=f'{name} ({own})' if own != name else name, value=code, emoji=flag,
                                     default=code == selected) for code, (flag, name, own) in LANGUAGES.items())]

        def choose(position):
            async def callback(interaction, values):
                chosen = '' if values[0] == 'none' else values[0]

                def change(data):
                    pair = [*data['languages'], '', ''][:2]
                    if position and chosen and not pair[0]:
                        raise ValueError('Choose the main language first.')
                    # Without a main language there is no second one either.
                    pair = [chosen, pair[1] if chosen else ''] if position == 0 else [pair[0], chosen]
                    data['languages'] = list(clean_languages(pair))
                await commit(interaction, change, 'language')
            return callback
        self.select('Main language', options('No language', current[0]), choose(0))
        self.select('Second language (optional)', options('No second language', current[1]), choose(1))

    def _settings(self):
        clips, allowed = area.channel(self.guild, 'streamer-clips'), self.data['clips']
        self.text(f'## {STEPS["settings"][0]}\n### 🌍 Time zone\nYour live times and planned lives use it.')

        async def set_zone(interaction, values):
            await commit(interaction, lambda data: data.update(zone=values[0]), 'settings')
        self.select('Your time zone', [discord.SelectOption(label=cities, value=key, default=key == self.data['zone'])
                                       for key, cities in profile.ZONES.items()], set_zone)
        self.text('### 🎬 Clips\nMay GamerHQ share clips of you? We show them in '
                  f'{clips.mention if clips else "**#streamer-clips**"} and on our own channels like YouTube and '
                  'TikTok, as **Streamers on GamerHQ**.\n\n'
                  f'**Now:** {"✅ Allowed" if allowed else "Off"}\n\n'
                  'You do not like a clip? Tell the team and we take it down. You can turn this off at any time, then '
                  'we post no new ones. Only you and the team know this setting.')

        async def switch(interaction):
            await commit(interaction, lambda data: data.update(clips=not allowed), 'settings')
        self.row(self.button('Turn Off Clips' if allowed else 'Allow Clips', switch,
                             style=discord.ButtonStyle.secondary if allowed else discord.ButtonStyle.success))
        self._follow()

    def _follow(self):
        """The member's own Follow switch, the same one as behind Follow on the own card."""
        from services import contact_switch, member_follows
        guild_id, member_id = self.guild.id, self.member.id
        if not contact_switch.available(guild_id):
            return
        on, count = member_follows.allowed(guild_id, member_id), member_follows.count(guild_id, member_id)
        self.text('### ⭐ Followers\nMembers press **Follow** on your card and get a private message when you host or join '
                  'a public event. You see how many follow you, not who.\n\n'
                  + (f'**Now:** ✅ On · {count} follower{"" if count == 1 else "s"}. Turning it off removes them.'
                     if on else '**Now:** Off'))

        async def switch(interaction):
            member_follows.set_allowed(guild_id, member_id, not on)
            await self.show(interaction, 'settings', note='✅ Saved.')
            await area.refresh_cards(self.guild)
        self.row(self.button('Stop Letting Members Follow Me' if on else 'Let Members Follow Me', switch,
                             style=discord.ButtonStyle.secondary if on else discord.ButtonStyle.success))


# ---------------------------------------------------------------- the fixed post

class SetupEntry(ui.LayoutView):
    """The post in #streamer-setup. Stateless, so its buttons work after a restart."""

    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(ui.TextDisplay(entry_text()))
        body = []
        for page, (title, about, label) in STEPS.items():
            body.append(ui.Section(f'### {title}\n{about}', accessory=self._button(page, label)))
        self.add_item(ui.Container(*body, accent_colour=discord.Colour.purple()))
        self.add_item(ui.ActionRow(self._button('home', 'Preview & Publish', discord.ButtonStyle.success)))

    @staticmethod
    def _button(page, label, style=discord.ButtonStyle.primary):
        item = ui.Button(label=label, style=style, custom_id=f'gamerhq:streamer:setup:{page}')

        async def callback(interaction):
            await open_page(interaction, page)
        item.callback = callback
        return item
