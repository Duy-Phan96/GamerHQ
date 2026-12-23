"""Pick Main Game: the private picker and the upkeep of the member-list groups."""
import logging
import sqlite3

import discord
from discord.ext import commands, tasks

from cogs.game_selector import POPULAR, GameSelectionSession
from database import db
from services import main_game
from services.tenant_routing import tenant_cycle

log = logging.getLogger(__name__)
ERRORS = (ValueError, discord.HTTPException, sqlite3.Error)


class MainGameSession(GameSelectionSession):
    """The game selector with one choice; the member's own games come first."""

    def __init__(self, member, games):
        super().__init__(member, games)
        self.role_ids = {g['id']: g['role_id'] for g in games}
        own = sorted((g for g in games if g['id'] in self.selected), key=lambda g: g['name'].casefold())
        current = main_game.main_game(member)
        self.selected = {current['id']} if current else set()
        popular = [g for g in self.games_by_group.get(POPULAR, ()) if g not in own]
        if own or popular:
            self.games_by_group = {POPULAR: own + popular,
                                   **{k: v for k, v in self.games_by_group.items() if k != POPULAR}}
            self.current_group = POPULAR
        self.names = {g['id']: g['name'] for g in games}
        self.note = ''
        self.rebuild()

    def status_text(self):
        current = next(iter(self.selected), None)
        chosen = f'**{discord.utils.escape_markdown(self.names[current])}**' if current else 'none yet'
        page = 'Browse A–Z' if self.browsing else (
            ('Your games and popular games' if self.current_group == POPULAR else self.range_label(self.current_group))
            + f' · {self.page + 1}/{self.page_count()}')
        return ('# 🕹️ Your Main Game\n\nThe member list shows you under this game, so others see what you play. '
                'Everyone can see it. Press your main game again to remove it.\n\n'
                f'Main game: {chosen}{self.note}\n\n## {page}')

    async def done(self, interaction):
        if not await self.interaction_check(interaction):
            return
        if self.busy:
            return await interaction.response.send_message('Please wait a moment, then try again.', ephemeral=True)
        self.finished = True
        await interaction.response.edit_message(content='✅ Your main game is saved.', view=None)
        self.stop()

    async def toggle(self, interaction, game_id):
        if not await self.interaction_check(interaction):
            return
        if self.busy or game_id not in self.role_ids:
            return await interaction.response.send_message('Please wait, then choose a game again.', ephemeral=True)
        self.busy = True
        try:
            await interaction.response.defer()
            wanted = None if game_id in self.selected else game_id
            try:
                shown = await main_game.choose(interaction.user, wanted)
            except ERRORS as exc:
                log.warning('Main game not saved guild=%s game=%s (%s: %s)',
                            self.guild_id, game_id, type(exc).__name__, exc)
                return await interaction.followup.send(
                    'Your main game could not be saved. Please try again later.', ephemeral=True)
            self.selected = {wanted} if wanted is not None else set()
            self.note = ('' if wanted is None or shown else
                         '\nSaved. The member list shows the most picked games; '
                         'your group appears once enough members play it.')
            self.rebuild()
            await interaction.edit_original_response(content=self.status_text(), view=self)
        finally:
            self.busy = False


async def open_main_game(interaction):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message('Use this inside GamerHQ.', ephemeral=True)
    games = db.get_selector_games()
    if not games:
        return await interaction.response.send_message(
            'Game selection is temporarily unavailable. Please try again later.', ephemeral=True)
    session = MainGameSession(interaction.user, games)
    await interaction.response.send_message(session.status_text(), view=session, ephemeral=True)


class MainGame(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.keep_groups.start()

    def cog_unload(self):
        self.keep_groups.cancel()

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if after.bot or before.roles == after.roles:
            return
        try:
            await main_game.game_roles_changed(before, after)
        except ERRORS as exc:
            log.warning('Main game not cleared guild=%s member=%s (%s)', after.guild.id, after.id, type(exc).__name__)

    @commands.Cog.listener()
    async def on_raw_member_remove(self, payload):
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return
        try:
            await main_game.departed(guild, payload.user.id)
        except ERRORS as exc:
            log.warning('Main game of a departed member not cleared guild=%s (%s)', guild.id, type(exc).__name__)

    @tasks.loop(minutes=30)
    @tenant_cycle
    async def keep_groups(self):
        # Removes empty groups, fills free places and repairs missed updates.
        # No Discord write while everything already matches.
        from database import tenants
        tenant = tenants.current()
        for guild in self.bot.guilds:
            if tenant is not None and tenant.guild_id != guild.id:
                continue
            failed = []
            try:
                await main_game.sync(guild, failed=failed)
            except ERRORS as exc:
                failed.append(f'{type(exc).__name__}: {exc}')
            for note in failed:
                log.warning('Main game groups guild=%s: %s', guild.id, note)

    @keep_groups.before_loop
    async def before_keep_groups(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(MainGame(bot))
