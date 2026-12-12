"""Member-facing read-only GamerHQ profile command."""
import discord
from discord import app_commands
from discord.ext import commands

from services.member_profile_service import profile_embed, profile_game_list_file, project_member_profile
from services.progression_member_ui import ProgressionProfileEntry, supports_member_progression


class Profile(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="profile", description="Show a GamerHQ member profile")
    @app_commands.describe(member="Optional member whose GamerHQ profile you want to view privately")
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
        await interaction.response.send_message(
            embed=profile_embed(target, profile),
            ephemeral=True,
            **kwargs,
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(Profile(bot))
