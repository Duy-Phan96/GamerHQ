"""Private My Achievements collection and Say Thanks stats (#511 R2/R4).

Opened from the existing My Progression view. Read-only, actor-bound, never
shows locked hidden achievements and never posts publicly.
"""
from __future__ import annotations

from collections.abc import Mapping

import discord

from services import progression_member_ui as member_ui, website_consent

COLLECTION = "progression.achievement-collection.v1"
PER_PAGE = 6
FILTERS = {"all": "All achievements", "unlocked": "Unlocked", "locked": "Locked",
           "standard": "Standard", "hidden": "Discovered hidden", "special": "Special"}
CATEGORIES = {"all": "All categories", "general": "General", "voice": "Voice",
              "events": "Events", "community": "Community", "appreciation": "Appreciation"}
STAT_LABELS = {"given": "Thanks given", "received": "Thanks received",
               "distinctRecipients": "Members you thanked", "distinctGivers": "Members who thanked you"}


def supports_collection(bot):
    if not member_ui.supports_member_progression(bot):
        return False
    manifest = bot.skill_runtime.registry.get("progression").manifest
    return COLLECTION in {contract.id for contract in manifest.management_apis.exposes}


async def collection_call(interaction, payload):
    member, guild = interaction.user, interaction.guild
    if not guild or not isinstance(member, discord.Member) or member.bot or member.guild.id != guild.id:
        raise PermissionError("Open your own achievements inside this server.")
    if not supports_collection(interaction.client):
        raise ValueError("The achievement collection is unavailable.")
    runtime = interaction.client.skill_runtime
    status = await runtime.status(guild_id=guild.id, skill_id="progression")
    if not (status.installed and status.enabled and status.running):
        raise ValueError("Progression is unavailable.")
    return await runtime.call_management(guild_id=guild.id, skill_id="progression", contract_id=COLLECTION,
                                         actor_id=member.id, payload=dict(payload))


def valid_stats(result):
    return (isinstance(result, Mapping) and set(result) == set(STAT_LABELS)
            and all(type(v) is int and 0 <= v < 2**63 for v in result.values())
            and result["distinctRecipients"] <= result["given"]
            and result["distinctGivers"] <= result["received"])


def catalog_embed(result, stats=None):
    safe = member_ui.safe
    total, earned = int(result["catalogCount"]), int(result["earnedCount"])
    embed = discord.Embed(title="My Achievements",
                          description=f"**{earned:,} earned** · {total:,} in this server's collection")
    hidden = int(result.get("hiddenLockedCount", 0))
    if hidden:
        embed.description += f"\n{hidden:,} hidden achievements are still undiscovered."
    unavailable = int(result.get("unavailableCount", 0))
    if unavailable:
        embed.description += f"\n{unavailable:,} older unlocks have no details any more."
    selected = FILTERS.get(result.get("filter"), FILTERS["all"])
    category = CATEGORIES.get(result.get("category"), CATEGORIES["all"])
    embed.description += f"\n{selected} · {category} · {int(result.get('matchingCount', 0)):,} matching"
    if not result["entries"]:
        embed.description += "\nNo achievements match these filters."
    if valid_stats(stats):
        embed.add_field(name="🙏 Say Thanks", inline=False, value=" · ".join(
            f"{label}: {stats[key]:,}" for key, label in STAT_LABELS.items()))
    for item in result["entries"][:PER_PAGE]:
        kind, unlocked = item.get("kind"), item.get("unlocked") is True
        if kind not in ("standard", "hidden", "special") or (kind == "hidden" and not unlocked):
            continue
        name = f"{safe(item.get('emoji', ''), 20)} {safe(item['name'])}".strip()
        head = ("✅ Unlocked" if unlocked else "🔒 Locked")
        label = CATEGORIES.get(item.get("category"))
        if label:
            head += f" · {label}"
        count = int(item.get("occurrences", 0))
        if unlocked and count > 1:
            head += f" · {count:,} times"
        lines = [head]
        description = safe(item.get("description", ""), 300)
        if description:
            lines.append(description)
        progress = item.get("progress")
        if isinstance(progress, dict):
            lines.append(f"Progress: {int(progress['current']):,} / {int(progress['target']):,}")
        date = item.get("firstUnlockedAt")
        if unlocked and type(date) is int and 0 < date <= 4_102_444_800:
            lines.append(f"Unlocked <t:{date}:D>")
        embed.add_field(name=name or "Achievement", value="\n".join(lines)[:1024], inline=False)
    embed.set_footer(text=f"Page {int(result['page']) + 1} of {int(result['pageCount'])} · Only you can see this")
    return embed


async def own_stats(interaction):
    from services import progression_appreciation as bridge
    return await bridge.member_stats(interaction.client, interaction.guild.id, interaction.user.id)


async def show(interaction, page=0, *, selected_filter="all", category="all"):
    """Caller has deferred the interaction."""
    result = await collection_call(interaction, {"page": max(0, page), "pageSize": PER_PAGE,
                                                 "filter": selected_filter, "category": category})
    stats = await own_stats(interaction)
    await interaction.edit_original_response(embed=catalog_embed(result, stats),
                                             view=CollectionView(interaction, result),
                                             allowed_mentions=discord.AllowedMentions.none())


class CollectionView(member_ui.OwnedView):
    def __init__(self, interaction, result):
        super().__init__(interaction)
        self.page = int(result["page"])
        self.selected_filter = result.get("filter", "all")
        self.category = result.get("category", "all")
        self.previous.disabled = self.page == 0
        self.next_page.disabled = self.page + 1 >= int(result["pageCount"])
        if website_consent.offered(interaction.guild):
            self.name.label = ("Hide My Name on the Website"
                               if website_consent.given(website_consent.ACHIEVEMENTS, interaction.user)
                               else "Show My Name on the Website")
        else:
            self.remove_item(self.name)
        self._select("Filter achievements", FILTERS, self.selected_filter, row=2, is_category=False)
        self._select("Filter categories", CATEGORIES, self.category, row=3, is_category=True)

    def _select(self, placeholder, options, selected, *, row, is_category):
        select = discord.ui.Select(placeholder=placeholder, row=row, min_values=1, max_values=1,
                                   options=[discord.SelectOption(label=label, value=key, default=key == selected)
                                            for key, label in options.items()])

        async def change(interaction):
            value = select.values[0] if len(select.values) == 1 and select.values[0] in options else "all"
            await self.replace(interaction, 0,
                               selected_filter=self.selected_filter if is_category else value,
                               category=value if is_category else self.category)

        select.callback = change
        self.add_item(select)

    async def replace(self, interaction, page, *, selected_filter=None, category=None):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            await show(interaction, page,
                       selected_filter=self.selected_filter if selected_filter is None else selected_filter,
                       category=self.category if category is None else category)
            self.stop()

    @discord.ui.button(label="Previous", row=0)
    async def previous(self, interaction, button):
        await self.replace(interaction, self.page - 1)

    @discord.ui.button(label="Next", row=0)
    async def next_page(self, interaction, button):
        await self.replace(interaction, self.page + 1)

    @discord.ui.button(label="Back to My Progression", row=1)
    async def back(self, interaction, button):
        if await self.interaction_check(interaction):
            await interaction.response.defer()
            status = await member_ui.member_call(interaction, member_ui.STATUS)
            embed = await member_ui.progress_page(interaction, status)
            await interaction.edit_original_response(embed=embed, view=member_ui.ProgressionView(interaction, status),
                                                     allowed_mentions=discord.AllowedMentions.none())
            self.stop()

    @discord.ui.button(label="Show My Name on the Website", row=1)
    async def name(self, interaction, button):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer()
        desired = not website_consent.given(website_consent.ACHIEVEMENTS, interaction.user)
        message = ("The GamerHQ website lists which hidden achievements were found and when. Everyone on the internet "
                   "will see your server name next to the ones you found. You can hide it here at any time."
                   if desired else "Show \"Anonymous\" instead of your name next to the hidden achievements you found? "
                   "This can take a few minutes. Your achievements stay.")
        await interaction.edit_original_response(
            embed=discord.Embed(title="Your Name on the Website", description=message),
            view=NameConfirm(interaction, desired), allowed_mentions=discord.AllowedMentions.none())
        self.stop()


class NameConfirm(member_ui.VisibilityConfirm):
    """Consent for the name next to discovered hidden achievements on the public website."""

    async def apply(self, interaction):
        website_consent.set_consent(website_consent.ACHIEVEMENTS, interaction.user, self.desired)

    async def leave(self, interaction):
        await show(interaction)
        self.stop()
