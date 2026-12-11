"""Private progression navigation inside the existing /profile command."""
from __future__ import annotations

import discord

STATUS = "progression.member-status.v1"
LEADERBOARD = "progression.leaderboard.v1"
VISIBILITY = "progression.leaderboard-visibility.v1"
CONTRACTS = frozenset({STATUS, LEADERBOARD, VISIBILITY})


def supports_member_progression(bot):
    runtime = getattr(bot, "skill_runtime", None)
    registry = getattr(runtime, "registry", None)
    return bool(registry is not None and callable(getattr(registry, "contains", None))
        and callable(getattr(registry, "get", None)) and registry.contains("progression")
        and CONTRACTS <= {contract.id for contract in registry.get("progression").manifest.management_apis.exposes})


def safe(value, limit=100):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(str(value)))[:limit]


async def member_call(interaction, contract, payload=None):
    member = interaction.user
    guild = interaction.guild
    if (contract not in CONTRACTS or not guild or not isinstance(member, discord.Member)
            or member.bot or member.guild.id != guild.id):
        raise PermissionError("Open your own progression profile inside this server.")
    if not supports_member_progression(interaction.client):
        raise ValueError("Progression is unavailable.")
    runtime = interaction.client.skill_runtime
    status = await runtime.status(guild_id=guild.id, skill_id="progression")
    if not (status.installed and status.enabled and status.running):
        raise ValueError("Progression is not enabled for this server.")
    return await runtime.call_management(guild_id=guild.id, skill_id="progression", contract_id=contract,
        actor_id=member.id, payload=dict(payload or {}))


def progress_embed(status):
    level, xp = int(status["level"]), int(status["totalXp"])
    current, needed = int(status["currentLevelXp"]), int(status["xpToNextLevel"])
    progress = "Maximum level" if needed == 0 else f"{current:,} / {needed:,} XP"
    embed = discord.Embed(title="My Progression", description=f"**Level {level}** · {xp:,} total XP\n{progress}")
    details = status.get("achievementDetails", ())
    lines = [f"{safe(item.get('emoji', ''), 20)} {safe(item['name'])}"
             + (f" ×{int(item['occurrences'])}" if int(item["occurrences"]) > 1 else "") for item in details[:8]]
    retained = retained_achievement_count(status)
    empty_summary = "No achievement details available." if retained else "No achievements yet."
    embed.add_field(name="Achievements", value="\n".join(lines) or empty_summary, inline=False)
    if retained:
        embed.add_field(name="Retained achievement history",
            value=f"{retained:,} additional unlocks without available details.", inline=False)
    if len(details) > 8:
        embed.add_field(name="More", value=f"{len(details) - 8} more achievements unlocked.")
    for key, label in (("badges", "Badges"), ("titles", "Titles")):
        values = status.get(key, ())
        if values:
            embed.add_field(name=label, value=", ".join(safe(x, 80) for x in values[:5]), inline=False)
    if status.get("pendingRewardIds"):
        embed.add_field(name="Rewards", value="Some role rewards are pending synchronization.", inline=False)
    embed.set_footer(text="Your activity details are private. Leaderboard participation is optional.")
    return embed


ACHIEVEMENTS_PER_PAGE = 6


def retained_achievement_count(status):
    """Count owned historical unlocks without leaking IDs or guessing missing data."""
    owned = status.get("achievements")
    details = status.get("achievementDetails", ())
    if not isinstance(owned, (list, tuple)) or not isinstance(details, (list, tuple)):
        return None
    if any(not isinstance(ident, str) or not ident for ident in owned):
        return None
    if any(not isinstance(item, dict) or not isinstance(item.get("id"), str)
           or not item["id"] for item in details):
        return None
    owned_ids = set(owned)
    shown_ids = {item["id"] for item in details}
    if not shown_ids <= owned_ids or len(shown_ids) != len(details):
        return None
    return len(owned_ids - shown_ids)


def achievement_page(status, page=0):
    """Project only the unlocked details returned by the existing Skill API."""
    details = status.get("achievementDetails", ())
    pages = max(1, (len(details) + ACHIEVEMENTS_PER_PAGE - 1) // ACHIEVEMENTS_PER_PAGE)
    page = max(0, min(page, pages - 1))
    start = page * ACHIEVEMENTS_PER_PAGE
    return page, pages, len(details), details[start:start + ACHIEVEMENTS_PER_PAGE]


def achievement_collection_embed(status, page=0):
    page, pages, total, details = achievement_page(status, page)
    embed = discord.Embed(title="My Achievements",
        description=f"**{total:,} unlocked achievements** with available details."
        if total else "No unlocked achievements to display yet.")
    retained = retained_achievement_count(status)
    if retained:
        embed.description += f"\n{retained:,} additional unlocks are retained without available details."
    for item in details:
        name = f"{safe(item.get('emoji', ''), 20)} {safe(item['name'])}".strip()
        count = int(item["occurrences"])
        embed.add_field(name=name or "Achievement",
            value=f"Unlocked · {count:,} times" if count > 1 else "Unlocked", inline=False)
    embed.set_footer(text=f"Page {page + 1} of {pages} · Only your unlocked achievements")
    return embed


def leaderboard_embed(result):
    embed = discord.Embed(title="Community Leaderboard")
    if not result.get("enabled"):
        embed.description = "The leaderboard is disabled for this server."
    else:
        entries = result.get("entries", ())
        embed.description = "\n".join(f"**#{int(row['rank'])}** · {safe(row['displayName'])} — "
            f"Level {int(row['level'])} · {int(row['totalXp']):,} XP" for row in entries[:10]) or "No opted-in players yet."
    embed.set_footer(text="All-time XP · Current opted-in members only")
    return embed


class OwnedView(discord.ui.View):
    def __init__(self, interaction):
        super().__init__(timeout=600)
        self.actor_id, self.guild_id = interaction.user.id, interaction.guild.id

    async def interaction_check(self, interaction):
        if (self.is_finished() or not interaction.guild or interaction.guild.id != self.guild_id
                or interaction.user.id != self.actor_id):
            await interaction.response.send_message("Open your own /profile to use these controls.", ephemeral=True)
            return False
        return True

    async def on_error(self, interaction, error, item):
        response = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await response("Progression is unavailable or changed. Reopen /profile and try again.", ephemeral=True)


class ProgressionProfileEntry(OwnedView):
    @discord.ui.button(label="My Progression", style=discord.ButtonStyle.secondary)
    async def open(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        status = await member_call(interaction, STATUS)
        await interaction.followup.send(embed=progress_embed(status), view=ProgressionView(interaction, status),
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


class ProgressionView(OwnedView):
    def __init__(self, interaction, status):
        super().__init__(interaction)
        self.status = status
        visible = status.get("leaderboardVisible") is True
        enabled = status.get("leaderboardEnabled") is True
        self.leaderboard.disabled = not enabled
        self.visibility.disabled = not enabled and not visible
        self.visibility.label = "Leave Leaderboard" if visible else "Join Leaderboard"

    async def replace(self, interaction):
        status = await member_call(interaction, STATUS)
        await interaction.edit_original_response(embed=progress_embed(status), view=ProgressionView(interaction, status),
            allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label="Refresh", row=0)
    async def refresh(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            await self.replace(interaction)

    @discord.ui.button(label="My Achievements", row=0)
    async def achievements(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            status = await member_call(interaction, STATUS)
            await interaction.edit_original_response(embed=achievement_collection_embed(status),
                view=AchievementCollectionView(interaction, status), allowed_mentions=discord.AllowedMentions.none())
            self.stop()

    @discord.ui.button(label="Leaderboard", row=0)
    async def leaderboard(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            result = await member_call(interaction, LEADERBOARD, {"limit": 10})
            await interaction.edit_original_response(embed=leaderboard_embed(result), view=LeaderboardView(interaction),
                allowed_mentions=discord.AllowedMentions.none())
            self.stop()

    @discord.ui.button(label="Join Leaderboard", row=1)
    async def visibility(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer()
        status = await member_call(interaction, STATUS)
        desired = not status["leaderboardVisible"]
        if desired and not status["leaderboardEnabled"]:
            raise ValueError("The leaderboard is disabled.")
        message = ("Your display name, level and total XP will be visible to members on the leaderboard."
                   if desired else "Hide your entry from the leaderboard? Your XP is retained.")
        await interaction.edit_original_response(embed=discord.Embed(title="Leaderboard Visibility", description=message),
            view=VisibilityConfirm(interaction, desired), allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label="Close", row=1)
    async def close(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.edit_message(content="Progression closed.", embed=None, view=None)
            self.stop()


class AchievementCollectionView(OwnedView):
    def __init__(self, interaction, status, page=0):
        super().__init__(interaction)
        self.page, pages, _, _ = achievement_page(status, page)
        self.previous.disabled = self.page == 0
        self.next_page.disabled = self.page + 1 >= pages

    async def replace(self, interaction, page):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer()
        status = await member_call(interaction, STATUS)
        view = AchievementCollectionView(interaction, status, page)
        await interaction.edit_original_response(embed=achievement_collection_embed(status, view.page),
            view=view, allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label="Previous", row=0)
    async def previous(self, interaction, button):
        await self.replace(interaction, self.page - 1)

    @discord.ui.button(label="Next", row=0)
    async def next_page(self, interaction, button):
        await self.replace(interaction, self.page + 1)

    @discord.ui.button(label="Refresh", row=0)
    async def refresh(self, interaction, button):
        await self.replace(interaction, self.page)

    @discord.ui.button(label="Back to My Progression", row=1)
    async def back(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            status = await member_call(interaction, STATUS)
            await interaction.edit_original_response(embed=progress_embed(status), view=ProgressionView(interaction, status),
                allowed_mentions=discord.AllowedMentions.none())
            self.stop()


class LeaderboardView(OwnedView):
    @discord.ui.button(label="Refresh")
    async def refresh(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            result = await member_call(interaction, LEADERBOARD, {"limit": 10})
            await interaction.edit_original_response(embed=leaderboard_embed(result), view=self,
                allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="My Progression")
    async def back(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            status = await member_call(interaction, STATUS)
            await interaction.edit_original_response(embed=progress_embed(status), view=ProgressionView(interaction, status),
                allowed_mentions=discord.AllowedMentions.none())
            self.stop()


class VisibilityConfirm(OwnedView):
    def __init__(self, interaction, desired):
        super().__init__(interaction)
        self.desired = desired

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.success)
    async def confirm(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer()
        await member_call(interaction, VISIBILITY, {"visible": self.desired})
        status = await member_call(interaction, STATUS)
        await interaction.edit_original_response(embed=progress_embed(status), view=ProgressionView(interaction, status),
            allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label="Cancel")
    async def cancel(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            status = await member_call(interaction, STATUS)
            await interaction.edit_original_response(embed=progress_embed(status), view=ProgressionView(interaction, status),
                allowed_mentions=discord.AllowedMentions.none())
            self.stop()
