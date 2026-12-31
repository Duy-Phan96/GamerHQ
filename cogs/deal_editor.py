"""Ephemeral curated-deal draft, preview and explicit publish confirmation."""
from uuid import uuid4
import discord
from services import curated_deal_service as deals
from services.server_service import ServerMessageError


async def check_actor(interaction, guild_id, actor_id):
    try:
        if not interaction.guild or interaction.guild.id != guild_id or interaction.user.id != actor_id:
            raise ServerMessageError('This deal draft belongs to another session.')
        deals.authorize(interaction.guild, interaction.user)
        return True
    except ServerMessageError as exc:
        await interaction.response.send_message(str(exc), ephemeral=True)
        return False


class DealModal(discord.ui.Modal, title='Create a Gaming Deal'):
    product = discord.ui.TextInput(label='Title / Product', max_length=200)
    current = discord.ui.TextInput(label='Current price (EUR, e.g. 99.99)', max_length=12)
    regular = discord.ui.TextInput(label='Regular price (EUR, optional)', max_length=12, required=False)
    url = discord.ui.TextInput(label='Verified affiliate / product HTTPS URL', max_length=512)
    note = discord.ui.TextInput(label='Short note (optional)', style=discord.TextStyle.paragraph, max_length=500, required=False)

    def __init__(self, guild_id, actor_id, partner, image_url='', *, deal=None, draft_id=None, promotion_type="DEAL",
                 category=deals.DEFAULT_CATEGORY, ends_on='', adults_only=False):
        super().__init__(timeout=300)
        self.guild_id, self.actor_id, self.partner = guild_id, actor_id, partner
        self.image_url, self.draft_id = image_url, draft_id or uuid4().hex
        self.promotion_type = deal.promotion_type if deal else promotion_type
        self.category = deal.category if deal else category
        self.ends_on = deal.ends_on if deal else ends_on
        self.adults_only = deal.adults_only if deal else adults_only
        if self.promotion_type == 'GIVEAWAY':
            self.title = 'Create a Partner Giveaway'
            self.current.label, self.regular.label = 'Prize (optional)', 'End date (optional; include timezone)'
            self.current.required = False
            self.current.max_length = self.regular.max_length = 200
        if deal:
            for field, value in ((self.product, deal.title), (self.current, deal.prize if self.promotion_type == 'GIVEAWAY' else deal.current_price),
                                 (self.regular, deal.end_date if self.promotion_type == 'GIVEAWAY' else deal.regular_price), (self.url, deal.url), (self.note, deal.note)):
                field.default = value

    async def on_submit(self, interaction):
        if not await check_actor(interaction, self.guild_id, self.actor_id):
            return
        try:
            deal = deals.validate(deals.Deal(self.partner, str(self.product), str(self.current),
                str(self.regular), str(self.url), str(self.note), self.image_url, self.promotion_type,
                str(self.current) if self.promotion_type == 'GIVEAWAY' else '',
                str(self.regular) if self.promotion_type == 'GIVEAWAY' else '', self.category, self.ends_on, self.adults_only))
            channel = deals.target(interaction.guild, interaction.user, self.promotion_type, self.category)
            payload = deals.render(deal)
        except (ServerMessageError, ValueError):
            return await interaction.response.send_message(
                'Invalid promotion. Check the title, partner URL and optional fields; deals need valid EUR prices. Run /deals create again to correct it.', ephemeral=True)
        label = payload.pop('content')
        note = deals.app_note(deal.adults_only) + '\n' if deal.promotion_type == 'DEAL' else ''
        payload['view'] = DealPreview(self.guild_id, self.actor_id, channel.id, self.draft_id, deal)
        await interaction.response.send_message(
            content=f'**Preview — not posted** · Target: {channel.mention}\nVerify the title, supplied details and partner link before posting.\n{note}\n{label}',
            **payload, ephemeral=True)


class DealPreview(discord.ui.View):
    def __init__(self, guild_id, actor_id, channel_id, draft_id, deal):
        super().__init__(timeout=300)
        self.guild_id, self.actor_id, self.channel_id = guild_id, actor_id, channel_id
        self.draft_id, self.deal, self.used = draft_id, deal, False
        _, emoji, label = deals.PARTNERS[deal.partner]
        if deal.promotion_type == 'GIVEAWAY':
            emoji, label = '🎁', 'Enter Giveaway'
            self.post.label = 'Post Giveaway'
        self.add_item(discord.ui.Button(label=label, emoji=emoji, url=deal.url))

    async def interaction_check(self, interaction):
        return await check_actor(interaction, self.guild_id, self.actor_id)

    async def take(self, interaction):
        if not await self.interaction_check(interaction):
            return False
        if self.used:
            await interaction.response.send_message('This draft step has already been used.', ephemeral=True)
            return False
        self.used = True
        self.stop()
        return True

    @discord.ui.button(label='Post Deal', style=discord.ButtonStyle.success)
    async def post(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self.take(interaction):
            return
        await interaction.response.defer()
        try:
            result = await deals.publish(interaction.guild, interaction.user, self.draft_id, self.channel_id, self.deal)
            text = {'posted': f'Promotion posted in <#{self.channel_id}>.', 'retained': 'This draft already has a delivery record; no duplicate sent.',
                    'uncertain': 'Delivery uncertain. Check the target channel before creating another draft; this draft will not be retried.'}[result]
        except (ServerMessageError, ValueError) as exc:
            text = str(exc)
        await interaction.edit_original_response(content=text, embed=None, view=None)

    @discord.ui.button(label='Edit', style=discord.ButtonStyle.secondary)
    async def edit(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self.take(interaction):
            return
        await interaction.response.send_modal(DealModal(self.guild_id, self.actor_id, self.deal.partner,
            self.deal.image_url, deal=self.deal, draft_id=self.draft_id))

    @discord.ui.button(label='Cancel', style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if await self.take(interaction):
            await interaction.response.edit_message(content='Deal cancelled. Nothing posted.', embed=None, view=None)
