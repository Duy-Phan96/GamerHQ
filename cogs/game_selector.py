"""Actor-bound, ephemeral game selection. Public boards never carry member state."""
import logging
import discord
from services.response_service import SafeView
from services.game_catalog_service import member_counts, sections
from services.role_service import set_game_selection

log = logging.getLogger(__name__)
PAGE_SIZE = 20  # Popular uses four rows of games and one navigation row.
RANGE_PAGE_SIZE = 15  # Letter ranges reserve a second navigation row.
POPULAR = '🔥 Popular'
LETTER_RANGES = ('A–E', 'F–J', 'K–O', 'P–T', 'U–Z')


class GameSelectionSession(SafeView):
    def __init__(self, member, games, *, initial_group=None):
        super().__init__(timeout=300)
        self.member_id, self.guild_id = member.id, member.guild.id
        self.guild, self.games = member.guild, games
        self.role_ids = {g['id']: g['role_id'] for g in games}
        held = {r.id for r in member.roles}
        self.selected = {g['id'] for g in games if g['role_id'] in held}
        ranked = sections(games, member_counts(member.guild, games))
        self.games_by_group = {POPULAR: ranked[POPULAR]} if POPULAR in ranked else {}
        for label in (*LETTER_RANGES, '#'):
            entries = [g for letter, rows in ranked.items() if letter != POPULAR
                       and (letter == '#' if label == '#' else label[0] <= letter <= label[-1])
                       for g in rows]
            if entries:
                self.games_by_group[label] = sorted(entries, key=lambda g: (g['name'].casefold(), g['id']))
        # Direct entry points share this same private, actor-bound selector.
        # Never silently open a different group when a requested range is empty.
        if initial_group is not None and initial_group not in self.games_by_group:
            raise ValueError('No games are currently available in this group.')
        self.current_group = initial_group if initial_group is not None else next(iter(self.games_by_group), None)
        self.page = 0
        self.browsing = False
        self.busy = False
        self.finished = False
        self.rebuild()

    async def interaction_check(self, interaction):
        if interaction.guild and interaction.guild.id == self.guild_id and interaction.user.id == self.member_id:
            if self.finished:
                await interaction.response.send_message('This selector is closed. Open it again to change your games.', ephemeral=True)
                return False
            return True
        await interaction.response.send_message('This selector belongs to another member.', ephemeral=True)
        return False

    def status_text(self):
        group_label = '0–9 / Other' if self.current_group == '#' else self.current_group
        heading = 'Browse A–Z' if self.browsing else (
            f"{group_label if self.current_group == POPULAR else '🎮 Games ' + (group_label or '')}"
            f" · {self.page + 1}/{self.page_count()}")
        return ('# 🎮 Your Games\n\nChoose a game to add or remove it immediately. Changes are saved automatically.\n'
                '✅ Selected · ➕ Add\n\n## ' + heading)

    def page_size(self):
        return PAGE_SIZE if self.current_group == POPULAR else RANGE_PAGE_SIZE

    def page_count(self):
        size = self.page_size()
        return max(1, (len(self.games_by_group.get(self.current_group, [])) + size - 1) // size)

    def range_neighbor(self, delta):
        groups = [group for group in self.games_by_group if group != POPULAR]
        if self.browsing or self.current_group not in groups or delta not in (-1, 1):
            return None
        index = groups.index(self.current_group) + delta
        return groups[index] if 0 <= index < len(groups) else None

    @staticmethod
    def range_label(group):
        return '0–9 / Other' if group == '#' else group

    def navigation(self, label, callback, *, row, disabled=False):
        button = discord.ui.Button(label=label, row=row, disabled=disabled)
        button.callback = callback
        self.add_item(button)

    async def navigate(self, interaction, *, group=None, delta=0, browse=False,
                       range_delta=0, expected_group=None):
        if not await self.interaction_check(interaction): return
        if self.busy:
            return await interaction.response.send_message('Please wait a moment, then try again.', ephemeral=True)
        if range_delta:
            neighbor = self.range_neighbor(range_delta)
            if expected_group != self.current_group or neighbor is None:
                return await interaction.response.send_message('This range navigation is no longer available.', ephemeral=True)
            group = neighbor
        self.browsing = browse
        if group is not None:
            self.current_group, self.page = group, 0
        self.page = max(0, min(self.page_count() - 1, self.page + delta))
        self.rebuild()
        await interaction.response.edit_message(content=self.status_text(), view=self)

    async def done(self, interaction):
        if not await self.interaction_check(interaction):
            return
        if self.busy:
            return await interaction.response.send_message('Please wait a moment, then try again.', ephemeral=True)
        self.finished = True
        try:
            await interaction.response.edit_message(content='✅ Your game selection is saved.', view=None)
        except Exception:
            self.finished = False
            raise
        self.stop()

    def rebuild(self):
        self.clear_items()
        if not self.games_by_group:
            return
        async def popular(interaction): await self.navigate(interaction, group=POPULAR)
        async def browse(interaction): await self.navigate(interaction, browse=True)
        if self.browsing:
            for index, group in enumerate(g for g in self.games_by_group if g != POPULAR):
                async def choose(interaction, group=group): await self.navigate(interaction, group=group)
                self.navigation('0–9 / Other' if group == '#' else group, choose, row=index // 5)
            self.navigation('Back to Popular', popular, row=2)
            self.navigation('Done', self.done, row=2)
            return
        games = self.games_by_group[self.current_group]
        size = self.page_size()
        for index, game in enumerate(games[self.page * size:(self.page + 1) * size]):
            selected = game['id'] in self.selected
            # Discord buttons permit 80 characters; bound UTF-16 too for emoji names.
            label = (('✅ ' if selected else '➕ ') + game['name']).encode('utf-16-le')[:160].decode('utf-16-le', errors='ignore')
            button = discord.ui.Button(label=label, row=index // 5,
                style=discord.ButtonStyle.success if selected else discord.ButtonStyle.secondary,
                custom_id=f'gamerhq:personal_game:{game["id"]}')
            async def toggle(interaction, game_id=game['id']): await self.toggle(interaction, game_id)
            button.callback = toggle
            self.add_item(button)
        async def previous(interaction): await self.navigate(interaction, delta=-1)
        async def next_page(interaction): await self.navigate(interaction, delta=1)
        self.navigation('◀ Previous', previous, row=4, disabled=self.page == 0)
        self.navigation('Next ▶', next_page, row=4, disabled=self.page + 1 >= self.page_count())
        self.navigation('Browse A–Z', browse, row=4)
        if self.current_group != POPULAR:
            source = self.current_group
            before, after = self.range_neighbor(-1), self.range_neighbor(1)

            async def previous_range(interaction, expected=source):
                await self.navigate(interaction, range_delta=-1, expected_group=expected)

            async def next_range(interaction, expected=source):
                await self.navigate(interaction, range_delta=1, expected_group=expected)

            self.navigation(
                '◀ Previous Range' + (f' ({self.range_label(before)})' if before else ''),
                previous_range, row=3, disabled=before is None)
            self.navigation(
                'Next Range' + (f' ({self.range_label(after)})' if after else '') + ' ▶',
                next_range, row=3, disabled=after is None)
            self.navigation('Back to Popular', popular, row=4)
        self.navigation('Done', self.done, row=4)

    async def toggle(self, interaction, game_id):
        if not await self.interaction_check(interaction): return
        if self.busy or game_id not in self.role_ids:
            return await interaction.response.send_message('Please wait, then choose a game again.', ephemeral=True)
        self.busy = True
        try:
            await interaction.response.defer()
            try:
                # Explicit desired state makes stale double delivery idempotent. The shared
                # role service refreshes this member and checks ownership and hierarchy.
                enabled = game_id not in self.selected
                await set_game_selection(interaction.user, [(game_id, self.role_ids[game_id], enabled, False)])
            except (ValueError, discord.HTTPException) as exc:
                log.warning('Personal game unavailable: guild=%s game=%s reviewed_role=%s error=%s',
                            self.guild_id, game_id, self.role_ids[game_id], type(exc).__name__)
                return await interaction.followup.send('This game is temporarily unavailable.', ephemeral=True)
            (self.selected.add if enabled else self.selected.discard)(game_id)
            self.rebuild()
            await interaction.edit_original_response(content=self.status_text(), view=self)
        finally:
            self.busy = False
