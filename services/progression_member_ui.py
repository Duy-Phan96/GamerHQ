"""Private progression navigation inside the existing /profile command."""
from __future__ import annotations

from collections.abc import Mapping

import discord
from skill_runtime.runtime.management_router import SkillManagementError, SkillManagementConflictError

STATUS = "progression.member-status.v1"
COLLECTION = "progression.achievement-collection.v1"
LEADERBOARD = "progression.leaderboard.v1"
VISIBILITY = "progression.leaderboard-visibility.v1"
CONTRACTS = frozenset({STATUS, LEADERBOARD, VISIBILITY})


def supports_member_progression(bot):
    runtime = getattr(bot, "skill_runtime", None)
    registry = getattr(runtime, "registry", None)
    return bool(registry is not None and callable(getattr(registry, "contains", None))
        and callable(getattr(registry, "get", None)) and registry.contains("progression")
        and CONTRACTS <= {contract.id for contract in registry.get("progression").manifest.management_apis.exposes})


def supports_achievement_collection(bot):
    if not supports_member_progression(bot):
        return False
    manifest = bot.skill_runtime.registry.get("progression").manifest
    return COLLECTION in {contract.id for contract in manifest.management_apis.exposes}


def safe(value, limit=100):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(str(value)))[:limit]


async def member_call(interaction, contract, payload=None):
    member = interaction.user
    guild = interaction.guild
    if (contract not in CONTRACTS | {COLLECTION} or not guild or not isinstance(member, discord.Member)
            or member.bot or member.guild.id != guild.id):
        raise PermissionError("Open your own progression profile inside this server.")
    if not supports_member_progression(interaction.client):
        raise ValueError("Progression is unavailable.")
    if contract == COLLECTION and not supports_achievement_collection(interaction.client):
        raise ValueError("The achievement catalog is unavailable.")
    runtime = interaction.client.skill_runtime
    status = await runtime.status(guild_id=guild.id, skill_id="progression")
    if not (status.installed and status.enabled and status.running):
        raise ValueError("Progression is not enabled for this server.")
    return await runtime.call_management(guild_id=guild.id, skill_id="progression", contract_id=contract,
        actor_id=member.id, payload=dict(payload or {}))


def achievement_summary_lines(details):
    """Keep the existing summary within Discord's per-field character limit."""
    lines = []
    used = 0
    for item in details[:8]:
        line = f"{safe(item.get('emoji', ''), 20)} {safe(item['name'])}"
        count = int(item["occurrences"])
        if count > 1:
            line += f" ×{count}"
        size = len(line) + bool(lines)
        if used + size > 1024:
            break
        lines.append(line)
        used += size
    return lines


def progress_embed(status):
    level, xp = int(status["level"]), int(status["totalXp"])
    current, needed = int(status["currentLevelXp"]), int(status["xpToNextLevel"])
    progress = "Maximum level" if needed == 0 else f"{current:,} / {needed:,} XP"
    embed = discord.Embed(title="My Progression", description=f"**Level {level}** · {xp:,} total XP\n{progress}")
    details = status.get("achievementDetails", ())
    lines = achievement_summary_lines(details)
    retained = retained_achievement_count(status)
    empty_summary = "No achievement details available." if retained else "No achievements yet."
    embed.add_field(name="Achievements", value="\n".join(lines) or empty_summary, inline=False)
    if retained:
        embed.add_field(name="Retained achievement history",
            value=f"{retained:,} additional unlocks without available details.", inline=False)
    if len(details) > len(lines):
        embed.add_field(name="More", value=f"{len(details) - len(lines)} more achievements unlocked. Open My Achievements to see all.")
    for key, label in (("badges", "Badges"), ("titles", "Titles")):
        values = status.get(key, ())
        if values:
            embed.add_field(name=label, value=", ".join(safe(x, 80) for x in values[:5]), inline=False)
    if status.get("pendingRewardIds"):
        embed.add_field(name="Rewards", value="Some role rewards are pending synchronization.", inline=False)
    embed.set_footer(text="Your activity details are private. Leaderboard participation is optional.")
    return embed


ACHIEVEMENTS_PER_PAGE = 6
CATALOG_FILTERS = {"all": "All achievements", "unlocked": "Unlocked", "locked": "Locked",
                   "standard": "Standard", "hidden": "Discovered hidden", "special": "Special"}
CATALOG_CATEGORIES = {"all": "All categories", "general": "General", "voice": "Voice",
                      "events": "Events", "community": "Community", "appreciation": "Appreciation"}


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


def catalog_embed(result):
    """Render a bounded private catalog; never render a locked hidden identity."""
    total, earned = int(result["catalogCount"]), int(result["earnedCount"])
    unavailable = int(result["unavailableCount"])
    hidden = int(result["hiddenLockedCount"])
    embed = discord.Embed(title="My Achievements",
        description=f"**{earned:,} earned** · {total:,} in the current collection")
    if hidden:
        embed.description += f"\n{hidden:,} hidden achievements remain undiscovered."
    if unavailable:
        embed.description += f"\n{unavailable:,} historical unlocks have no available details."
    if result.get("filtersSupported") is True:
        selected = CATALOG_FILTERS.get(result.get("filter"), CATALOG_FILTERS["all"])
        category = CATALOG_CATEGORIES.get(result.get("category"), CATALOG_CATEGORIES["all"])
        embed.description += f"\n{selected} · {category} · {int(result['matchingCount']):,} matching"
        if not result["entries"]:
            embed.description += "\nNo visible achievements match these filters."
    for item in result["entries"][:ACHIEVEMENTS_PER_PAGE]:
        kind = item.get("kind")
        unlocked = item.get("unlocked") is True
        if kind not in ("standard", "hidden", "special") or (kind == "hidden" and not unlocked):
            continue
        name = f"{safe(item.get('emoji', ''), 20)} {safe(item['name'])}".strip()
        count = int(item.get("occurrences", 0))
        lines = [kind.title() + (" · Unlocked" if unlocked else " · Locked")]
        category_label = CATALOG_CATEGORIES.get(item.get("category"))
        if category_label and item.get("category") != "all":
            lines[0] += f" · {category_label}"
        if unlocked and count > 1:
            lines[0] += f" · {count:,} times"
        description = safe(item.get("description", ""), 300)
        if description:
            lines.append(description)
        progress = item.get("progress")
        if isinstance(progress, dict):
            lines.append(f"Progress: {int(progress['current']):,} / {int(progress['target']):,}")
        if unlocked:
            date = item.get("firstUnlockedAt")
            lines.append(f"First unlocked: <t:{date}:D>" if type(date) is int and 0 < date <= 4_102_444_800
                         else "First unlock date unavailable.")
        embed.add_field(name=name or "Achievement", value="\n".join(lines)[:1024], inline=False)
    embed.set_footer(text=f"Page {int(result['page']) + 1} of {int(result['pageCount'])} · Private collection")
    return embed


async def show_achievement_collection(interaction, page=0, *, selected_filter="all", category="all",
                                      filters_supported=False):
    if supports_achievement_collection(interaction.client):
        payload = {"page": page, "pageSize": ACHIEVEMENTS_PER_PAGE}
        # Probe using the original payload first. A newly downgraded Skill can
        # reject filter fields: retry only an unfiltered read, never a mutation.
        if filters_supported:
            payload.update(filter=selected_filter, category=category)
        try:
            result = await member_call(interaction, COLLECTION, payload)
        except SkillManagementError as exc:
            if not filters_supported or isinstance(exc, SkillManagementConflictError):
                raise
            result = await member_call(interaction, COLLECTION, {"page": 0, "pageSize": ACHIEVEMENTS_PER_PAGE})
        await interaction.edit_original_response(embed=catalog_embed(result),
            view=CatalogCollectionView(interaction, result), allowed_mentions=discord.AllowedMentions.none())
    else:
        status = await member_call(interaction, STATUS)
        view = AchievementCollectionView(interaction, status, page)
        await interaction.edit_original_response(embed=achievement_collection_embed(status, view.page),
            view=view, allowed_mentions=discord.AllowedMentions.none())


def appreciation_stats_embed(result):
    """Render a verified own-member projection only; not wired to a route."""
    labels = {"given": "Thanks Given", "received": "Thanks Received",
              "distinctRecipients": "Unique Recipients", "distinctGivers": "Unique Supporters"}
    if (not isinstance(result, Mapping) or set(result) != set(labels)
            or any(type(value) is not int or not 0 <= value < 2**63 for value in result.values())
            or result["distinctRecipients"] > result["given"]
            or result["distinctGivers"] > result["received"]):
        raise ValueError("Your appreciation statistics are unavailable.")
    embed = discord.Embed(title="My Appreciation",
        description="A private overview of the thanks you have given and received.")
    for key, label in labels.items():
        embed.add_field(name=label, value=f"{result[key]:,}", inline=True)
    embed.set_footer(text="Your statistics are private. No popularity leaderboard.")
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
            await show_achievement_collection(interaction)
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


class CatalogCollectionView(OwnedView):
    def __init__(self, interaction, result):
        super().__init__(interaction)
        self.page = int(result["page"])
        self.filters_supported = result.get("filtersSupported") is True
        self.selected_filter = result.get("filter", "all")
        self.category = result.get("category", "all")
        self.previous.disabled = self.page == 0
        self.next_page.disabled = self.page + 1 >= int(result["pageCount"])
        if self.filters_supported:
            self.add_filter("Filter achievements", CATALOG_FILTERS, self.selected_filter, row=2, is_category=False)
            self.add_filter("Filter categories", CATALOG_CATEGORIES, self.category, row=3, is_category=True)

    def add_filter(self, placeholder, options, selected, *, row, is_category):
        select = discord.ui.Select(placeholder=placeholder, row=row, min_values=1, max_values=1,
            options=[discord.SelectOption(label=label, value=key, default=key == selected)
                     for key, label in options.items()])

        async def change(interaction):
            if len(select.values) != 1 or select.values[0] not in options:
                raise ValueError("Invalid collection filter.")
            await self.replace(interaction, 0,
                selected_filter=self.selected_filter if is_category else select.values[0],
                category=select.values[0] if is_category else self.category)

        select.callback = change
        self.add_item(select)

    async def replace(self, interaction, page, *, selected_filter=None, category=None):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            await show_achievement_collection(interaction, max(0, page),
                selected_filter=self.selected_filter if selected_filter is None else selected_filter,
                category=self.category if category is None else category,
                filters_supported=self.filters_supported)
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
