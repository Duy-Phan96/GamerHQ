"""Private progression navigation inside the existing /profile command."""
from __future__ import annotations

import discord

from services import progression_legends, progression_ranks

STATUS = "progression.member-status.v1"
LEADERBOARD = "progression.leaderboard.v1"
VISIBILITY = "progression.leaderboard-visibility.v1"
HISTORY = "progression.xp-history.v1"
CONTRACTS = frozenset({STATUS, LEADERBOARD, VISIBILITY})
OPTIONAL_CONTRACTS = frozenset({HISTORY})


def supports_member_progression(bot):
    runtime = getattr(bot, "skill_runtime", None)
    registry = getattr(runtime, "registry", None)
    return bool(registry is not None and callable(getattr(registry, "contains", None))
        and callable(getattr(registry, "get", None)) and registry.contains("progression")
        and CONTRACTS <= {contract.id for contract in registry.get("progression").manifest.management_apis.exposes})


def supports_history(bot):
    """XP history needs Progression 0.5.0+; older packages keep the previous view."""
    try:
        exposes = {contract.id for contract in bot.skill_runtime.registry.get("progression").manifest.management_apis.exposes}
    except Exception:
        return False
    return supports_member_progression(bot) and HISTORY in exposes


def supports_full_history(bot):
    """Paged complete history ({"page": n}) needs Progression 0.7.0+."""
    if not supports_history(bot):
        return False
    try:
        version = str(bot.skill_runtime.registry.get("progression").manifest.version)
        major, minor = (int(part) for part in version.split(".")[:2])
    except Exception:
        return False
    return (major, minor) >= (0, 7)


async def history_page(interaction, page=0):
    """Complete history page with 0.7.0+, otherwise the latest ten."""
    if supports_full_history(interaction.client):
        return await member_call(interaction, HISTORY, {"page": int(page)})
    return await member_call(interaction, HISTORY)


def safe(value, limit=100):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(str(value)))[:limit]


async def member_call(interaction, contract, payload=None):
    member = interaction.user
    guild = interaction.guild
    if (contract not in CONTRACTS | OPTIONAL_CONTRACTS or not guild or not isinstance(member, discord.Member)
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


async def member_ladder(interaction):
    """Configured ranks for display only; empty when unavailable."""
    return await progression_ranks.load_ladder(getattr(interaction.client, "skill_runtime", None), interaction.guild.id)


def rank_lines(level, ladder):
    current, upcoming = progression_ranks.rank_for_level(ladder, level)
    headline = f"**Rank:** {safe(current.name, 80)}" if current else "**Rank:** none yet"
    if upcoming:
        headline += f" · next {safe(upcoming.name, 80)} at Level {upcoming.level}"
    here = progression_ranks.family(current.name) if current else None
    table = "\n".join(("▶ " if progression_ranks.family(name.split("–")[0]) == here else "• ")
                      + f"{safe(name, 80)} — {levels}" for name, levels in progression_ranks.ladder_rows(ladder)[:12])
    return headline, table


SOURCE_LABELS = {
    "voice": "🎙️ Voice", "lfgParticipation": "🎮 Events", "eventHost": "📣 Hosting events",
    "communityEvent": "🏆 Official events", "achievement": "🏅 Achievements", "reward": "🎁 Rewards",
    "chat": "💬 Chat", "tournamentParticipation": "⚔️ Tournaments", "tournamentWin": "🥇 Tournament wins",
    "sayThanks": "🙏 Say Thanks", "dailies": "📅 Dailies", "minigames": "🎲 Minigames",
    "other": "✨ Other",
}


def source_lines(status, limit=8):
    """Private XP breakdown by source, largest first; unknown keys get a neutral label."""
    values = []
    for key, value in dict(status.get("sourceXp") or {}).items():
        try:
            amount = int(value)
        except (TypeError, ValueError):
            continue
        if amount > 0:
            values.append((amount, SOURCE_LABELS.get(str(key), safe(key, 40))))
    values.sort(key=lambda item: (-item[0], item[1]))
    return [f"{label}: {amount:,} XP" for amount, label in values[:limit]]


async def progress_page(interaction, status):
    """My Progression; members of the top rank also see their Top 100 place."""
    ladder = await member_ladder(interaction)
    top = progression_legends.top_rank(ladder)
    place = None
    if (top is not None and int(status["level"]) >= top.level
            and progression_legends.is_open(interaction.guild.id)):
        legends = await progression_legends.standings(interaction.client.skill_runtime, interaction.guild, ladder)
        place = progression_legends.place_of(legends, interaction.user.id)
    return progress_embed(status, ladder, place)


def progress_embed(status, ladder=(), place=None):
    level, xp = int(status["level"]), int(status["totalXp"])
    current, needed = int(status["currentLevelXp"]), int(status["xpToNextLevel"])
    progress = "Maximum level" if needed == 0 else f"{current:,} / {needed:,} XP"
    description = f"**Level {level}** · {xp:,} total XP\n{progress}"
    table = ""
    if ladder:
        headline, table = rank_lines(level, ladder)
        description += "\n" + headline
    if place:
        description += f"\n**Top 100 Legends:** #{place}"
    embed = discord.Embed(title="My Progression", description=description)
    sources = source_lines(status)
    if sources:
        embed.add_field(name="Where your XP comes from", value="\n".join(sources), inline=False)
    if table:
        embed.add_field(name="All Ranks", value=table, inline=False)
    details = status.get("achievementDetails", ())
    lines = [f"{safe(item.get('emoji', ''), 20)} {safe(item['name'])}"
             + (f" ×{int(item['occurrences'])}" if int(item["occurrences"]) > 1 else "") for item in details[:8]]
    embed.add_field(name="Achievements", value="\n".join(lines) or "No achievements yet.", inline=False)
    if len(details) > 8:
        embed.add_field(name="More", value=f"{len(details) - 8} more achievements unlocked.")
    for key, label in (("badges", "Badges"), ("titles", "Titles")):
        values = status.get(key, ())
        if values:
            embed.add_field(name=label, value=", ".join(safe(x, 80) for x in values[:5]), inline=False)
    if status.get("pendingRewardIds"):
        embed.add_field(name="Rewards", value="Some role rewards are pending synchronization.", inline=False)
    embed.set_footer(text="Your activity details are private.")
    return embed


def history_embed(result):
    """Private list of the member's XP awards; only fields the Skill projects."""
    lines = []
    for row in (result or {}).get("entries") or ():
        try:
            xp, at = int(row["xp"]), int(row["awardedAt"])
        except (KeyError, TypeError, ValueError):
            continue
        if xp <= 0 or at <= 0:
            continue
        label = SOURCE_LABELS.get(str(row.get("source")), SOURCE_LABELS["other"])
        lines.append(f"<t:{at}:f> · {label} · **+{xp:,} XP**")
    paged = "page" in (result or {})
    page = int((result or {}).get("page") or 0)
    if lines:
        description = "\n".join(lines[:10])
    elif page:
        description = "No older XP entries."
    else:
        description = "No XP recorded yet. Awards appear here from now on; earlier XP stays in your total."
    embed = discord.Embed(title="XP History" if paged else "Recent XP", description=description)
    if paged:
        embed.set_footer(text=f"Page {page + 1} · every XP award, newest first. Only you can see this.")
    else:
        embed.set_footer(text="Your latest 10 XP awards. Only you can see this.")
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


def is_staff(member):
    """Server managers (Manage Server) see the extra progression controls."""
    permissions = getattr(member, "guild_permissions", None)
    return getattr(permissions, "manage_guild", False) is True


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
        await interaction.followup.send(embed=await progress_page(interaction, status), view=ProgressionView(interaction, status),
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


class ProgressionView(OwnedView):
    def __init__(self, interaction, status):
        super().__init__(interaction)
        self.status = status
        visible = status.get("leaderboardVisible") is True
        enabled = status.get("leaderboardEnabled") is True
        staff = is_staff(interaction.user)
        self.visibility.label = "Leave Leaderboard" if visible else "Join Leaderboard"
        # Owner fix 2026-12-17: members see only Refresh, My Achievements and
        # Close. No greyed-out buttons: leaderboard controls appear for staff
        # and only while the leaderboard is enabled.
        # Owner 2026-12-30: frozen leaderboards leave no button behind.
        leaderboards = progression_legends.is_open(interaction.guild.id)
        if not leaderboards:
            self.remove_item(self.legends)
        if not (staff and enabled and leaderboards):
            self.remove_item(self.leaderboard)
            self.remove_item(self.visibility)
        from services import website_consent
        shown = (website_consent.offered(interaction.guild)
                 and website_consent.given(website_consent.LEADERBOARD, interaction.user))
        # While frozen nobody new is asked, but whoever agreed can always withdraw.
        if shown or (leaderboards and website_consent.offered(interaction.guild)):
            self.website.label = "Hide Me from the Website" if shown else "Show Me on the Website"
        else:
            self.remove_item(self.website)
        from services.progression_achievements_ui import supports_collection
        if not supports_collection(interaction.client):
            self.remove_item(self.achievements)
        # Owner 2026-12-17 (later): Recent XP for everyone once it lists every
        # award (Progression 0.7.0+); before that only staff see it.
        if not (supports_full_history(interaction.client)
                or (staff and supports_history(interaction.client))):
            self.remove_item(self.history)

    async def replace(self, interaction):
        status = await member_call(interaction, STATUS)
        await interaction.edit_original_response(embed=await progress_page(interaction, status), view=ProgressionView(interaction, status),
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
            from services.progression_achievements_ui import show
            await show(interaction)
            self.stop()

    @discord.ui.button(label="Recent XP", row=1)
    async def history(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            result = await history_page(interaction)
            await interaction.edit_original_response(embed=history_embed(result), view=HistoryView(interaction, result),
                allowed_mentions=discord.AllowedMentions.none())
            self.stop()

    @discord.ui.button(label="Top 100 Legends", emoji="👑", row=1)
    async def legends(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            embed, view = await legends_page(interaction)
            await interaction.edit_original_response(embed=embed, view=view,
                allowed_mentions=discord.AllowedMentions.none())
            self.stop()

    @discord.ui.button(label="Leaderboard", row=1)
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

    @discord.ui.button(label="Show Me on the Website", row=2)
    async def website(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer()
        from services import website_consent
        desired = not website_consent.given(website_consent.LEADERBOARD, interaction.user)
        message = ("This is about your name on the public GamerHQ website. Its top 100 lists only members who agreed.\n\n"
                   "If you confirm, everyone on the internet can see your **server name**, rank, level and total XP "
                   "there. You can hide yourself again here at any time.\n\n"
                   "**Under 16?** A parent has to agree first."
                   if desired else "Remove yourself from the public website leaderboard? This can take a few minutes. "
                   "Your XP is retained.")
        await interaction.edit_original_response(embed=discord.Embed(title="Website Leaderboard", description=message),
            view=WebsiteConfirm(interaction, desired), allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label="Close", row=0)
    async def close(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.edit_message(content="Progression closed.", embed=None, view=None)
            self.stop()


class HistoryView(OwnedView):
    """Refresh, page through the history and go back; only usable buttons are shown."""

    def __init__(self, interaction, result=None):
        super().__init__(interaction)
        result = result or {}
        self.page = int(result.get("page") or 0)
        if not self.page:
            self.remove_item(self.newer)
        if not result.get("hasMore"):
            self.remove_item(self.older)

    async def show(self, interaction, page):
        result = await history_page(interaction, page)
        await interaction.edit_original_response(embed=history_embed(result), view=HistoryView(interaction, result),
            allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label="Newer", emoji="◀️")
    async def newer(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            await self.show(interaction, max(self.page - 1, 0))

    @discord.ui.button(label="Older", emoji="▶️")
    async def older(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            await self.show(interaction, self.page + 1)

    @discord.ui.button(label="Refresh")
    async def refresh(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            await self.show(interaction, self.page)

    @discord.ui.button(label="My Progression")
    async def back(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            status = await member_call(interaction, STATUS)
            await interaction.edit_original_response(embed=await progress_page(interaction, status),
                view=ProgressionView(interaction, status), allowed_mentions=discord.AllowedMentions.none())
            self.stop()


async def legends_page(interaction, page=0):
    """The private Top 100 Legends page and its buttons."""
    if not progression_legends.is_open(interaction.guild.id):
        raise ValueError(progression_legends.PAUSED)  # An older message still had the button.
    status = await member_call(interaction, STATUS)
    ladder = await member_ladder(interaction)
    legends = await progression_legends.standings(interaction.client.skill_runtime, interaction.guild, ladder)
    pages = progression_legends.page_count(legends)
    page = min(max(page, 0), pages - 1)
    embed = progression_legends.embed(legends, ladder, interaction.user.id, int(status["level"]), page)
    return embed, LegendsView(interaction, page, pages)


class LegendsView(OwnedView):
    def __init__(self, interaction, page, pages):
        super().__init__(interaction)
        self.page = page
        if page == 0:
            self.remove_item(self.previous)
        if page + 1 >= pages:
            self.remove_item(self.next)

    async def show(self, interaction, page):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer()
        embed, view = await legends_page(interaction, page)
        await interaction.edit_original_response(embed=embed, view=view,
            allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label="Previous", emoji="◀️")
    async def previous(self, interaction, button):
        await self.show(interaction, self.page - 1)

    @discord.ui.button(label="Next", emoji="▶️")
    async def next(self, interaction, button):
        await self.show(interaction, self.page + 1)

    @discord.ui.button(label="Refresh")
    async def refresh(self, interaction, button):
        await self.show(interaction, self.page)

    @discord.ui.button(label="My Progression")
    async def back(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            status = await member_call(interaction, STATUS)
            await interaction.edit_original_response(embed=await progress_page(interaction, status),
                view=ProgressionView(interaction, status), allowed_mentions=discord.AllowedMentions.none())
            self.stop()


async def dailies_embed(interaction):
    """The member's own Dailies for today; read-only, private."""
    from services import progression_dailies
    await member_call(interaction, STATUS)  # same membership/enabled checks as the rest
    runtime = interaction.client.skill_runtime
    config = await runtime.call_management(guild_id=interaction.guild.id, skill_id="progression",
        contract_id=progression_ranks.GET_CONFIG_API, payload={})
    embed = discord.Embed(title="📅 Dailies")
    if not progression_dailies.enabled_in(dict((config or {}).get("config") or {})):
        embed.description = "Dailies are not active on this server yet."
        return embed
    view = progression_dailies.member_view(interaction.guild.id, interaction.user.id)
    embed.description = "\n".join(view["lines"])
    embed.add_field(name="New tasks", value=f"<t:{view['resetAt']}:R> (midnight, Berlin time)", inline=False)
    embed.set_footer(text="Voice time counts when at least one other member is in the channel.")
    return embed


class DailiesView(OwnedView):
    @discord.ui.button(label="Refresh")
    async def refresh(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            await interaction.edit_original_response(embed=await dailies_embed(interaction), view=self,
                allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="My Progression")
    async def back(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            status = await member_call(interaction, STATUS)
            await interaction.edit_original_response(embed=await progress_page(interaction, status),
                view=ProgressionView(interaction, status), allowed_mentions=discord.AllowedMentions.none())
            self.stop()


GUIDE_PROGRESSION_ID = "gamerhq:xp-guide:progression"
GUIDE_DAILIES_ID = "gamerhq:xp-guide:dailies"
GUIDE_LEGENDS_ID = "gamerhq:xp-guide:legends"
GUIDE_PERKS_ID = "gamerhq:xp-guide:perks"


class XpGuideEntry(discord.ui.View):
    """Persistent buttons under the pinned #xp-progression guide; answers are private.

    The registered view keeps every button; a message sent while the leaderboards
    are frozen goes out without theirs.
    """

    def __init__(self, *, leaderboards=True):
        super().__init__(timeout=None)
        if not leaderboards:
            self.remove_item(self.legends)

    async def _start(self, interaction):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member) or interaction.user.bot:
            await interaction.response.send_message("Use this on the server.", ephemeral=True)
            return False
        await interaction.response.defer(ephemeral=True, thinking=True)
        return True

    async def on_error(self, interaction, error, item):
        message = str(error) if isinstance(error, (ValueError, PermissionError)) else "Progression is unavailable right now."
        response = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await response(message, ephemeral=True)

    @discord.ui.button(label="My Progression", emoji="📈", style=discord.ButtonStyle.primary,
                       custom_id=GUIDE_PROGRESSION_ID)
    async def progression(self, interaction, _button):
        if await self._start(interaction):
            status = await member_call(interaction, STATUS)
            await interaction.followup.send(embed=await progress_page(interaction, status),
                view=ProgressionView(interaction, status), ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="My Dailies", emoji="📅", style=discord.ButtonStyle.secondary,
                       custom_id=GUIDE_DAILIES_ID)
    async def dailies(self, interaction, _button):
        if await self._start(interaction):
            await interaction.followup.send(embed=await dailies_embed(interaction), view=DailiesView(interaction),
                ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="Top 100 Legends", emoji="👑", style=discord.ButtonStyle.secondary,
                       custom_id=GUIDE_LEGENDS_ID)
    async def legends(self, interaction, _button):
        if await self._start(interaction):
            embed, view = await legends_page(interaction)
            await interaction.followup.send(embed=embed, view=view, ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="Rank Perks", emoji="🎁", style=discord.ButtonStyle.secondary,
                       custom_id=GUIDE_PERKS_ID)
    async def perks(self, interaction, _button):
        if await self._start(interaction):
            from services.rank_perks_ui import PerksView, perks_text
            await interaction.followup.send(perks_text(interaction.user), view=PerksView(interaction.user), ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none())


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
            await interaction.edit_original_response(embed=await progress_page(interaction, status), view=ProgressionView(interaction, status),
                allowed_mentions=discord.AllowedMentions.none())
            self.stop()


class VisibilityConfirm(OwnedView):
    def __init__(self, interaction, desired):
        super().__init__(interaction)
        self.desired = desired

    async def apply(self, interaction):
        await member_call(interaction, VISIBILITY, {"visible": self.desired})

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.success)
    async def confirm(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer()
        await self.apply(interaction)
        status = await member_call(interaction, STATUS)
        await interaction.edit_original_response(embed=await progress_page(interaction, status), view=ProgressionView(interaction, status),
            allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label="Cancel")
    async def cancel(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            status = await member_call(interaction, STATUS)
            await interaction.edit_original_response(embed=await progress_page(interaction, status), view=ProgressionView(interaction, status),
                allowed_mentions=discord.AllowedMentions.none())
            self.stop()


class WebsiteConfirm(VisibilityConfirm):
    """Consent for the public website; independent of the leaderboard in Discord."""

    async def apply(self, interaction):
        from services import website_consent
        website_consent.set_consent(website_consent.LEADERBOARD, interaction.user, self.desired)
