"""``/server manage`` → **Members** → **Delete Member Data** (owner only)."""
import discord

from cogs.server_management import Menu
from services import member_erasure as erasure

NONE = discord.AllowedMentions.none()


async def open_erasure(interaction, guild, actor_id):
    if interaction.user.id != guild.owner_id:
        return await interaction.response.send_message('Only the server owner can delete member data.', ephemeral=True)
    await interaction.response.send_modal(ErasureModal(guild, actor_id))


def _lines(count):
    return '\n'.join(f'• {area}: **{number}**' for area, number in sorted(count.items())) or '• Nothing is stored.'


def preview_text(user, count, reasons):
    name = discord.utils.escape_markdown(user.name)
    text = f'# 🗑️ Delete Member Data\n**{name}** (<@{user.id}>, `{user.id}`)\n\n**Stored records**\n{_lines(count)}\n\n'
    if reasons:
        return text + '**Do this first**\n' + '\n'.join(f'• {reason}' for reason in reasons) + '\n\nNothing was changed.'
    return (text + 'This deletes these records, the member card, the streamer card and closed ticket chats. '
            'XP starts at zero. **It cannot be undone.**\n'
            '-# Messages in channels and Discord roles stay. Backups with the old data end after 14 days.')


class ErasureModal(discord.ui.Modal, title='Delete Member Data'):
    member = discord.ui.TextInput(label='Discord user ID', placeholder='For example 282135683383033866',
                                  min_length=15, max_length=21)

    def __init__(self, guild, actor_id):
        super().__init__()
        self.guild, self.actor_id = guild, actor_id

    async def on_submit(self, interaction):
        guild = self.guild
        if interaction.user.id != self.actor_id or interaction.user.id != guild.owner_id:
            return await interaction.response.send_message('Only the server owner can delete member data.', ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        value = self.member.value.strip()
        try:
            if not (value.isascii() and value.isdecimal()):
                raise erasure.ErasureError('Please enter the numeric Discord user ID.')
            user = await erasure.find_user(interaction.client, guild, int(value))
            count, reasons = erasure.preview(guild.id, user.id)
        except erasure.ErasureError as error:
            return await interaction.followup.send(f'❌ {error}', ephemeral=True)
        view = ErasureView(guild, self.actor_id, user.id) if not reasons else discord.utils.MISSING
        await interaction.followup.send(preview_text(user, count, reasons)[:2000], view=view, ephemeral=True,
                                        allowed_mentions=NONE)


class ErasureView(Menu):
    def __init__(self, guild, actor_id, member_id):
        super().__init__(guild, actor_id)
        self.member_id = member_id
        self.action('Delete Permanently', self.confirm, style=discord.ButtonStyle.danger)
        self.action('Cancel', self.cancel)

    async def interaction_check(self, interaction):
        return await super().interaction_check(interaction) and interaction.user.id == self.guild.owner_id

    async def confirm(self, interaction):
        await interaction.response.edit_message(content='Deleting …', view=None)
        try:
            count, notes = await erasure.erase(interaction.client, self.guild, self.member_id)
        except erasure.ErasureError as error:
            return await interaction.edit_original_response(content=f'❌ {error}')
        await interaction.edit_original_response(content='\n'.join(
            ['# ✅ Member data deleted', _lines(count), *(f'⚠️ {note}' for note in notes)])[:2000])

    async def cancel(self, interaction):
        await interaction.response.edit_message(content='Nothing was deleted.', view=None)
