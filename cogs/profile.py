"""Member-facing read-only GamerHQ profile command."""
import logging

import discord
from discord import app_commands
from discord.ext import commands, tasks

from database import member_profiles as profile_store
from services import profile_directory_service as directory, friend_invites, member_card_buttons, member_follows, say_hi
from services.tenant_routing import tenant_cycle
from services.member_profile_service import profile_embed, profile_game_list_file, project_member_profile
from services.progression_member_ui import OwnedView, ProgressionProfileEntry, supports_member_progression


class Profile(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._profile_cursor = {}
        self._card_cursor = {}

    async def cog_load(self):
        self.reconcile_departures.start()
        self.sync_member_cards.start()

    def cog_unload(self):
        self.reconcile_departures.cancel()
        self.sync_member_cards.cancel()

    async def _sync_card(self, guild, member_id):
        try:
            return await directory.sync_card(guild, member_id)
        except directory.DirectoryError as exc:
            logging.getLogger(__name__).debug("Member card skipped: %s", exc)
        except Exception as exc:
            logging.getLogger(__name__).warning("Member card sync needs review (%s: %s)", type(exc).__name__, exc)
        return None

    @commands.Cog.listener()
    async def on_member_join(self, member):
        # Owner decision 2026-12-16: every non-bot member gets a member card.
        if not member.bot:
            await self._sync_card(member.guild, member.id)

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if after.bot:
            return
        if (before.roles != after.roles or before.display_name != after.display_name
                or before.display_avatar != after.display_avatar):
            await self._sync_card(after.guild, after.id)

    @tasks.loop(minutes=10)
    @tenant_cycle
    async def sync_member_cards(self):
        # Bounded backfill/refresh: at most 25 members per guild per pass.
        # Unchanged cards cost no Discord write.
        from database import tenants
        tenant = tenants.current()
        for guild in self.bot.guilds:
            if tenant is not None and tenant.guild_id != guild.id:
                continue
            members = sorted((m for m in guild.members if not m.bot), key=lambda m: m.id)
            cursor = self._card_cursor.get(guild.id, 0)
            batch = [m for m in members if m.id > cursor][:25]
            self._card_cursor[guild.id] = batch[-1].id if len(batch) == 25 else 0
            for member in batch:
                await self._sync_card(guild, member.id)

    @sync_member_cards.before_loop
    async def before_sync_member_cards(self):
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_raw_member_remove(self, payload):
        # The raw event also covers uncached Members. The Bot binds its guild
        # through GuildRoutes (or the configured legacy guild) before dispatch.
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None or payload.user.bot:
            return
        try:
            # When a cached Member is provided, don't scrub a later membership
            # because an older event was queued behind it.
            if isinstance(payload.user, discord.Member) and payload.user.joined_at:
                epoch = directory.membership_epoch(payload.user)
            else:
                record = profile_store.get(guild.id, payload.user.id)
                if record is None or record["membership_epoch"] is None:
                    return
                epoch = record["membership_epoch"]
                # A raw-only event may have been queued across a rapid rejoin.
                # Never erase a new membership's draft based on an old event.
                try:
                    current = await directory.fresh_member(guild, payload.user.id)
                except discord.NotFound as exc:
                    if exc.code != 10007:
                        raise
                else:
                    if directory.membership_epoch(current) == epoch:
                        return
            await directory.departure(guild, payload.user.id, expected_epoch=epoch)
        except Exception as exc:
            logging.getLogger(__name__).warning("Profile departure requires review (%s)", type(exc).__name__)

    @tasks.loop(minutes=5)
    @tenant_cycle
    async def reconcile_departures(self):
        # Bounded exact-member reads cover departures missed while offline.
        # Never scan Discord history/members or publish/refresh any card.
        for guild in self.bot.guilds:
            cursor = self._profile_cursor.get(guild.id, 0)
            rows = profile_store.active_members(guild.id, cursor)
            self._profile_cursor[guild.id] = rows[-1]["member_id"] if len(rows) == 20 else 0
            for row in rows:
                try:
                    member = await directory.fresh_member(guild, row["member_id"])
                    departed = directory.membership_epoch(member) != row["membership_epoch"]
                except discord.NotFound as exc:
                    departed = exc.code == 10007  # exact Unknown Member
                except (ValueError, discord.HTTPException):
                    continue
                if departed:
                    try:
                        await directory.departure(guild, row["member_id"],
                                                  expected_epoch=row["membership_epoch"])
                    except Exception as exc:
                        logging.getLogger(__name__).warning("Profile reconciliation needs review (%s)",
                                                           type(exc).__name__)

    @reconcile_departures.before_loop
    async def before_reconcile_departures(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="profile", description="Show a GamerHQ member profile")
    @app_commands.describe(member="Pick a member to see their member card (only you see the answer)")
    async def profile(self, interaction: discord.Interaction, member: discord.Member | None = None):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return await interaction.response.send_message(
                "Use this command inside GamerHQ.",
                ephemeral=True,
            )

        target = member or interaction.user
        if target.guild.id != interaction.guild.id:
            return await interaction.response.send_message(
                "That member is not part of this server.",
                ephemeral=True,
            )

        profile = project_member_profile(target)
        kwargs = {}
        if target.id != interaction.user.id:
            # Owner wish 2026-12-17: /profile member:<name> shows that
            # member's card from #membercards (privately, nothing new is shared).
            if not target.bot:
                kwargs["view"] = member_card_buttons.view(target.guild.id, target.id)
            card = directory.published_card(target)
            if card is not None:
                embed, link = card
                return await interaction.response.send_message(
                    content=f"**Member card** · [open in #membercards]({link})",
                    embed=embed,
                    ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none(),
                    **kwargs,
                )
        game_list = profile_game_list_file(profile)
        if game_list is not None:
            if (interaction.app_permissions.attach_files
                    and game_list.fp.getbuffer().nbytes <= interaction.filesize_limit):
                kwargs["file"] = game_list
            else:
                game_list.close()
                game_list.fp.close()
                kwargs["content"] = "The complete game list cannot be attached here. Your profile preview is shown below."
        if target.id == interaction.user.id and supports_member_progression(self.bot):
            kwargs["view"] = ProgressionProfileEntry(interaction)
        if target.id == interaction.user.id and friend_invites.is_enabled(interaction.guild.id):
            kwargs.setdefault("view", OwnedView(interaction)).add_item(friend_invites.InviteButton())
        await interaction.response.send_message(
            embed=profile_embed(target, profile),
            ephemeral=True,
            **kwargs,
        )


async def setup(bot: commands.Bot):
    bot.add_dynamic_items(say_hi.SayHiButton, member_follows.FollowButton)
    await bot.add_cog(Profile(bot))
