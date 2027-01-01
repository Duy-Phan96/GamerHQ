"""Rank Perks under #xp-progression: what each rank unlocks, plus the two perks with a form."""
import logging
import sqlite3

import discord

from database import db
from services import card_style, rank_perks
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
DESIGN_TITLE = 'Monster design: '
NONE = 'none'


def perks_text(member):
    own = rank_perks.rank_of(member)
    rows = ['# 🎁 Rank Perks', 'You keep every perk of the ranks below yours.', '']
    rows += [f'{"✅" if rank_perks.has(member, rank) else "🔒"} **{rank_perks.NAMES[rank]}**: {line}'
             for rank, line in rank_perks.LINES]
    rows += ['', f'Your rank: **{rank_perks.NAMES[own]}**' if own else 'Your rank shows up here with your first XP.']
    return '\n'.join(rows)


def open_design(guild_id, member_id):
    """One monster per member; a declined design may be replaced."""
    with db.connect() as conn:
        return conn.execute("SELECT 1 FROM suggestions WHERE guild_id=? AND author_discord_id=? AND status!='DECLINED' "
                            "AND substr(title, 1, ?)=? LIMIT 1",
                            (guild_id, member_id, len(DESIGN_TITLE), DESIGN_TITLE)).fetchone() is not None


class PerksView(discord.ui.View):
    """Only shows the buttons the member has unlocked."""

    def __init__(self, member):
        super().__init__(timeout=300)
        if not rank_perks.has(member, rank_perks.DIAMOND):
            self.remove_item(self.monster)
        if not rank_perks.has(member, rank_perks.MASTER):
            self.remove_item(self.style)

    @discord.ui.button(label='Design a Monster', emoji='🐲', style=discord.ButtonStyle.primary)
    async def monster(self, interaction, _button):
        if open_design(interaction.guild.id, interaction.user.id):
            return await interaction.response.send_message(
                '🐲 We already have your monster. Our team draws it and adds it to the hunt.', ephemeral=True)
        await interaction.response.send_modal(MonsterModal())

    @discord.ui.button(label='Card Style', emoji='🎨', style=discord.ButtonStyle.primary)
    async def style(self, interaction, _button):
        await interaction.response.send_message(style_text(interaction.user), view=StyleView(interaction.user),
                                                ephemeral=True)


class MonsterModal(discord.ui.Modal, title='Design a Monster'):
    name = discord.ui.TextInput(label='Name', placeholder='Lag Snail', max_length=30)
    look = discord.ui.TextInput(label='What does it look like?', style=discord.TextStyle.paragraph, max_length=500)
    line = discord.ui.TextInput(label='One funny line about it', placeholder='It moved. Three seconds ago.',
                                max_length=80)

    async def on_submit(self, interaction):
        from cogs.suggestions import deliver
        if not rank_perks.has(interaction.user, rank_perks.DIAMOND):
            return await interaction.response.send_message('Your own monster comes with the rank **Diamond**.',
                                                           ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        name, look, line = (str(field).strip() for field in (self.name, self.look, self.line))
        if not (name and look and line):
            return await interaction.followup.send('Please fill in all three fields.', ephemeral=True)
        if open_design(interaction.guild.id, interaction.user.id):
            return await interaction.followup.send('🐲 We already have your monster.', ephemeral=True)
        try:
            result = await deliver(interaction.guild, interaction.user.id, DESIGN_TITLE + name,
                                   f'{look}\n\n"{line}"', 'Diamond perk: own monster for the hunt.')
        except (ServerMessageError, discord.HTTPException, sqlite3.Error):
            log.exception('Monster design not delivered guild=%s', interaction.guild.id)
            return await interaction.followup.send('❌ That did not reach the team. Please open a ticket in need-support.',
                                                   ephemeral=True)
        await interaction.followup.send(
            'Please wait 30 seconds and send it again.' if result == 'wait' else
            '🐲 Thank you! Our team looks at your monster, draws it and adds it to the hunt. It appears without your name.',
            ephemeral=True)


def style_text(member):
    style = card_style.load(member.guild.id, member.id)
    return ('# 🎨 Card Style\nPick a title and a colour for your member card. It changes right away.\n\n'
            f'**Title:** {card_style.TITLES.get(style.get("title"), "none")}\n'
            f'**Colour:** {card_style.COLORS.get(style.get("color"), ("standard",))[0]}')


class StyleView(discord.ui.View):
    def __init__(self, member):
        super().__init__(timeout=300)
        style = card_style.load(member.guild.id, member.id)
        self.title.options = [discord.SelectOption(label='No title', value=NONE)] + [
            discord.SelectOption(label=label.split(' ', 1)[1], emoji=label.split(' ', 1)[0], value=key,
                                 default=key == style.get('title')) for key, label in card_style.TITLES.items()]
        self.color.options = [discord.SelectOption(label='Standard colour', value=NONE)] + [
            discord.SelectOption(label=label.split(' ', 1)[1], emoji=label.split(' ', 1)[0], value=key,
                                 default=key == style.get('color')) for key, (label, _) in card_style.COLORS.items()]

    async def save(self, interaction, name, value):
        from services.profile_directory_service import sync_card
        try:
            card_style.choose(interaction.user, **{name: None if value == NONE else value})
        except ValueError as error:
            return await interaction.response.send_message(str(error), ephemeral=True)
        await interaction.response.edit_message(content=style_text(interaction.user), view=StyleView(interaction.user))
        try:
            await sync_card(interaction.guild, interaction.user.id)
        except Exception as error:  # The saved choice shows with the next refresh of the card.
            log.warning('Card style refresh pending guild=%s (%s)', interaction.guild.id, type(error).__name__)

    @discord.ui.select(placeholder='Title', options=[discord.SelectOption(label=NONE)])
    async def title(self, interaction, select):
        await self.save(interaction, 'title', select.values[0])

    @discord.ui.select(placeholder='Colour', options=[discord.SelectOption(label=NONE)])
    async def color(self, interaction, select):
        await self.save(interaction, 'color', select.values[0])
