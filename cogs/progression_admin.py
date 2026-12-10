"""Extend the existing owner/admin Progression menu; never write outside its confirm path."""
from copy import deepcopy
import json
import re
import uuid

import discord

from database import db
from services.response_service import check_admin
from services.role_service import assignable
from cogs.server_management import (Menu, ProgressionView, ProgressionConfigConfirmView,
    _progression_call, _progression_overview)

VALIDATE = "progression.validate-config.v1"
METRICS = {"voiceMinutes", "lfgParticipations", "eventsHosted"}


def supports_review(bot):
    runtime = getattr(bot, "skill_runtime", None)
    registry = getattr(runtime, "registry", None)
    return bool(registry is not None and registry.contains("progression")
        and VALIDATE in {item.id for item in registry.get("progression").manifest.management_apis.exposes})


def achievement_condition(kind, first, second, repeat):
    first, second, repeat = first.strip(), second.strip(), repeat.strip().lower()
    if kind == "metric_at_least":
        if first not in METRICS:
            raise ValueError("Choose voiceMinutes, lfgParticipations or eventsHosted.")
        try:
            threshold, interval = int(second), int(repeat) if repeat else None
        except ValueError:
            raise ValueError("Enter positive whole-number requirements.") from None
        if threshold <= 0 or (interval is not None and interval <= 0):
            raise ValueError("Enter positive whole-number requirements.")
        result = {"type": kind, "metric": first, "threshold": threshold}
        if interval is not None:
            result["repeatEvery"] = interval
        return result, interval is not None
    if kind == "external_signal":
        if not all(re.fullmatch(r"[a-z0-9._-]{1,80}", value) for value in (first, second)):
            raise ValueError("Use lowercase provider and signal identifiers.")
        if repeat not in {"", "yes", "no"}:
            raise ValueError("Use yes or no for repeatable signals.")
        return {"type": kind, "provider": first, "signal": second}, repeat == "yes"
    raise ValueError("Unsupported achievement condition.")


def require_cosmetic_role(guild, role_id):
    role = guild.get_role(int(role_id))
    if not assignable(role, guild):
        raise ValueError("Choose a permissionless, manageable, non-Staff role.")
    if any(int(row["role_id"]) == role.id for row in db.get_managed_roles() if row.get("role_id")):
        raise ValueError("Managed profile and notification roles cannot be level rewards.")
    if any(str(row.get("role_id")) == str(role.id) for row in db.get_all_games(active_only=False)):
        raise ValueError("Game roles cannot be level rewards.")
    if any(channel.overwrites_for(role).pair()[0].value for channel in guild.channels):
        raise ValueError("Roles with explicit channel permissions are not cosmetic level roles.")
    return role


def validate_changed_reward_roles(guild, before, after):
    previous = {item["id"]: item for item in before.get("rewards", ())}
    for item in after.get("rewards", ()):
        old = previous.get(item["id"])
        if item == old or (old and not item.get("enabled") and
                          item.get("trigger") == old.get("trigger") and item.get("grants") == old.get("grants")):
            continue
        if item.get("trigger", {}).get("type") == "level":
            for grant in item.get("grants", ()):
                if grant.get("type") == "role":
                    require_cosmetic_role(guild, grant["roleId"])


def safe(value):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(str(value)))


def formatted(value):
    return safe(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def review_text(before, after, title):
    lines = [f"# Review {safe(title)}", f"Revision: {int(before.get('revision',1))}"]
    for key in sorted(set(before) | set(after)):
        if key == "revision" or before.get(key) == after.get(key):
            continue
        if key in {"achievements", "rewards"}:
            old = {item["id"]: item for item in before.get(key, ())}
            new = {item["id"]: item for item in after.get(key, ())}
            for ident in sorted(set(old) | set(new)):
                if old.get(ident) != new.get(ident):
                    lines.extend([f"**{key} · {safe(ident)}**", f"Before: {formatted(old.get(ident))}",
                                  f"After: {formatted(new.get(ident))}"])
        elif isinstance(before.get(key), dict) and isinstance(after.get(key), dict):
            for field in sorted(set(before[key]) | set(after[key])):
                if before[key].get(field) != after[key].get(field):
                    lines.append(f"**{safe(key)}.{safe(field)}**: {formatted(before[key].get(field))} → {formatted(after[key].get(field))}")
        else:
            lines.append(f"**{safe(key)}**: {formatted(before.get(key))} → {formatted(after.get(key))}")
    if len(lines) == 2:
        lines.append("No configuration values changed.")
    lines.append("Existing XP and award history remain. No roles are granted at save. Nothing changes until confirmed.")
    text = "\n".join(lines)
    if len(text) > 1950:
        raise ValueError("The complete change is too large to review. Edit one smaller change.")
    return text


async def review(interaction, guild, actor_id, before, draft, title):
    if interaction.user.id != actor_id or not await check_admin(interaction, guild):
        return
    try:
        validate_changed_reward_roles(guild, before, draft)
        if supports_review(interaction.client):
            response = await _progression_call(interaction, guild, VALIDATE,
                {"config": draft, "expectedRevision": int(before["revision"])})
            draft = response["config"]
        content = review_text(before, draft, title)
    except Exception:
        return await interaction.response.send_message(
            "Configuration could not be reviewed. Check values/role permissions, or reopen the panel.", ephemeral=True)
    await interaction.response.edit_message(content=content,
        view=ProgressionConfigConfirmView(guild, actor_id, before, draft),
        allowed_mentions=discord.AllowedMentions.none())


async def open_rules(interaction, guild, actor_id, config, kind, page=0):
    view = RulesView(guild, actor_id, config, kind, page)
    await interaction.response.edit_message(content=view.text(), view=view,
        allowed_mentions=discord.AllowedMentions.none())


class RuleSelect(discord.ui.Select):
    def __init__(self, items, page):
        self.items = items
        options = [discord.SelectOption(label=str(item.get("name") or item["id"])[:100],
            value=str(index), description="Enabled" if item.get("enabled") else "Disabled")
            for index, item in enumerate(items[page*20:(page+1)*20], start=page*20)]
        super().__init__(placeholder="Choose an existing rule", options=options)

    async def callback(self, interaction):
        source = self.view
        item = self.items[int(self.values[0])]
        view = RuleDetail(source.guild, source.admin_id, source.config, source.kind, item["id"])
        await interaction.response.edit_message(content=view.text(), view=view,
            allowed_mentions=discord.AllowedMentions.none())


class RulesView(Menu):
    def __init__(self, guild, actor_id, config, kind, page=0):
        super().__init__(guild, actor_id)
        self.config, self.kind, self.page = deepcopy(config), kind, page
        items = self.config.get(kind, [])
        if items:
            self.add_item(RuleSelect(items, page))
        if page:
            self.action("Previous", self.previous, row=1)
        if (page+1)*20 < len(items):
            self.action("Next", self.next, row=1)
        if kind == "achievements":
            self.action("New Metric Achievement", self.new_metric, row=2)
            self.action("New Signal Achievement", self.new_signal, row=2)
        else:
            self.action("New Level Role", self.new_role, row=2)
        self.action("Back", self.back, row=3)

    def text(self):
        items = self.config.get(self.kind, [])
        return (f"# {self.kind.title()}\n{len(items)} configured · page {self.page+1}/{max(1,(len(items)+19)//20)}\n"
            "Select a rule to review it. Disable rules without deleting earned history. New rules start disabled.")

    async def previous(self, interaction):
        await open_rules(interaction, self.guild, self.admin_id, self.config, self.kind, self.page-1)

    async def next(self, interaction):
        await open_rules(interaction, self.guild, self.admin_id, self.config, self.kind, self.page+1)

    async def new_metric(self, interaction):
        await interaction.response.send_modal(AchievementModal(self, "metric_at_least"))

    async def new_signal(self, interaction):
        await interaction.response.send_modal(AchievementModal(self, "external_signal"))

    async def new_role(self, interaction):
        await interaction.response.edit_message(content="# Choose an existing cosmetic role\nNo Staff, game, profile or access roles.",
            view=LevelRoleView(self.guild, self.admin_id, self.config))

    async def back(self, interaction):
        await interaction.response.edit_message(content=_progression_overview(self.config),
            view=ProgressionView(self.guild, self.admin_id, self.config))


class RuleDetail(Menu):
    def __init__(self, guild, actor_id, config, kind, ident):
        super().__init__(guild, actor_id)
        self.config, self.kind, self.ident = deepcopy(config), kind, ident
        self.item = next(item for item in self.config[kind] if item["id"] == ident)
        self.action("Disable" if self.item.get("enabled") else "Enable", self.toggle)
        self.action("Edit Name / XP" if kind == "achievements" else "Rename", self.edit)
        if kind == "achievements" and self.item.get("condition") and ident not in {"first-game", "server-booster"}:
            self.action("Edit Requirement", self.requirement)
        self.action("Back", self.back)

    def text(self):
        content = f"# {self.kind.title()} rule\n" + formatted(self.item)
        return content if len(content) <= 1950 else "# Rule details exceed the display limit. Disable or review via the existing admin API."

    async def toggle(self, interaction):
        draft = deepcopy(self.config)
        item = next(i for i in draft[self.kind] if i["id"] == self.ident)
        item["enabled"] = not item.get("enabled", False)
        await review(interaction, self.guild, self.admin_id, self.config, draft, "Rule status")

    async def edit(self, interaction):
        await interaction.response.send_modal(DisplayModal(self))

    async def requirement(self, interaction):
        await interaction.response.send_modal(AchievementModal(self, self.item["condition"]["type"], existing=self.item))

    async def back(self, interaction):
        await open_rules(interaction, self.guild, self.admin_id, self.config, self.kind)


class DisplayModal(discord.ui.Modal):
    def __init__(self, source):
        super().__init__(title="Edit rule")
        self.source = source
        item = source.item
        self.name = discord.ui.TextInput(label="Name", default=item["name"], max_length=80)
        self.add_item(self.name)
        if source.kind == "achievements":
            self.xp = discord.ui.TextInput(label="XP", default=str(item["xp"]), max_length=7)
            self.emoji = discord.ui.TextInput(label="Emoji", default=item.get("emoji",""), required=False, max_length=16)
            self.description = discord.ui.TextInput(label="Description", default=item.get("description",""),
                required=False, max_length=300, style=discord.TextStyle.paragraph)
            for field in (self.xp,self.emoji,self.description):
                self.add_item(field)

    async def on_submit(self, interaction):
        source = self.source
        if interaction.user.id != source.admin_id or not await check_admin(interaction, source.guild):
            return
        draft = deepcopy(source.config)
        item = next(i for i in draft[source.kind] if i["id"] == source.ident)
        item["name"] = str(self.name).strip()
        if source.kind == "achievements":
            try:
                item["xp"] = int(str(self.xp))
            except ValueError:
                return await interaction.response.send_message("Enter positive whole XP.", ephemeral=True)
            item.update(emoji=str(self.emoji), description=str(self.description))
        await review(interaction, source.guild, source.admin_id, source.config, draft, "Rule display")


class AchievementModal(discord.ui.Modal):
    def __init__(self, source, kind, existing=None):
        super().__init__(title="Achievement requirement" if existing else "New achievement")
        self.source, self.kind, self.existing = source, kind, deepcopy(existing)
        metric = kind == "metric_at_least"
        condition = (existing or {}).get("condition") or {}
        if existing is None:
            self.name = discord.ui.TextInput(label="Name", max_length=80)
            self.xp = discord.ui.TextInput(label="XP award", max_length=7, default="25")
            self.add_item(self.name); self.add_item(self.xp)
        self.first = discord.ui.TextInput(label="Metric" if metric else "Signal provider", max_length=80,
            default=str(condition.get("metric" if metric else "provider", "voiceMinutes" if metric else "community")))
        self.second = discord.ui.TextInput(label="Threshold" if metric else "Signal name", max_length=80,
            default=str(condition.get("threshold" if metric else "signal", "300" if metric else "")))
        self.repeat = discord.ui.TextInput(label="Repeat every (blank = once)" if metric else "Repeat on signal (yes/no)",
            required=False, max_length=8, default=str(condition.get("repeatEvery","")) if metric else
            ("yes" if (existing or {}).get("repeatable") else "no"))
        for field in (self.first,self.second,self.repeat):
            self.add_item(field)

    async def on_submit(self, interaction):
        source = self.source
        if interaction.user.id != source.admin_id or not await check_admin(interaction, source.guild):
            return
        try:
            condition, repeatable = achievement_condition(self.kind, str(self.first), str(self.second), str(self.repeat))
            draft = deepcopy(source.config)
            if self.existing:
                if self.existing["id"] in {"first-game","server-booster"}:
                    raise ValueError("Built-in once-only identity is fixed.")
                item = next(i for i in draft["achievements"] if i["id"] == self.existing["id"])
                item.update(condition=condition, repeatable=repeatable)
            else:
                draft.setdefault("achievements", []).append({"id":"achievement-"+uuid.uuid4().hex,
                    "name":str(self.name), "xp":int(str(self.xp)), "emoji":"", "description":"",
                    "condition":condition, "repeatable":repeatable, "enabled":False})
        except ValueError as error:
            return await interaction.response.send_message(str(error) or "Enter valid values.", ephemeral=True)
        await review(interaction, source.guild, source.admin_id, source.config, draft,
            "Achievement requirement (history retained)" if self.existing else "New achievement (disabled)")


class LevelRoleSelect(discord.ui.RoleSelect):
    def __init__(self):
        super().__init__(placeholder="Choose cosmetic role", min_values=1, max_values=1)

    async def callback(self, interaction):
        try:
            role = require_cosmetic_role(self.view.guild, self.values[0].id)
        except ValueError as error:
            return await interaction.response.send_message(str(error), ephemeral=True)
        await interaction.response.send_modal(LevelRoleModal(self.view, role))


class LevelRoleView(Menu):
    def __init__(self, guild, actor_id, config):
        super().__init__(guild, actor_id)
        self.config = deepcopy(config)
        self.add_item(LevelRoleSelect())
        self.action("Back", self.back, row=1)

    async def back(self, interaction):
        await open_rules(interaction, self.guild, self.admin_id, self.config, "rewards")


class LevelRoleModal(discord.ui.Modal):
    def __init__(self, source, role):
        super().__init__(title="New level role")
        self.source, self.role_id = source, role.id
        self.name = discord.ui.TextInput(label="Reward name", default=str(role.name)[:80], max_length=80)
        self.level = discord.ui.TextInput(label="Required level", default="5", max_length=4)
        self.add_item(self.name); self.add_item(self.level)

    async def on_submit(self, interaction):
        source = self.source
        if interaction.user.id != source.admin_id or not await check_admin(interaction, source.guild):
            return
        try:
            require_cosmetic_role(source.guild, self.role_id)
            draft = deepcopy(source.config)
            draft.setdefault("rewards", []).append({"id":"level-role-"+uuid.uuid4().hex, "name":str(self.name),
                "enabled":False, "trigger":{"type":"level","level":int(str(self.level))},
                "grants":[{"type":"role","roleId":self.role_id}]})
        except ValueError as error:
            return await interaction.response.send_message(str(error) or "Enter a valid level.", ephemeral=True)
        await review(interaction, source.guild, source.admin_id, source.config, draft, "New level role (disabled)")
