"""Resolve portable reference-community copy against verified existing guild boards.

No discovery by display label, no adoption, no resource creation. A pack preview
is read-only and its ready rows use the ordinary managed content save path.
"""
import json
import re

import discord

from database import db
from services import managed_message_service as managed
from services.channel_change_service import removed
from services.onboarding_service import alias
from services.server_operations import public_message_issue
from services.shared_event_category import blocked_destination, owned_ids, shared_id
from services.server_configuration_preview import skill_configuration
from services.server_service import ServerMessageError

SCOPE = "GamerHQ reference community"
TOKEN = re.compile(r"\{([a-z0-9-]+)\}")
CHANNELS = frozenset({
    "welcome", "guide", "choose-your-games", "choose-your-roles", "suggestions",
    "need-support", "community-events", "looking-for-group", "create-event", "applications",
    "public-events", "bot-commands", "announcements", "general", "support-gamerhq",
    "gaming-news", "gaming-deals", "free-games", "amazon", "ai-tools", "electricity",
    "anime-deals", "tech-deals", "setup-deals", "controller-deals", "monitor-deals",
})
FIXED = {
    "rules": "rules_board", "guide": "central_guide", "suggestions-entry": "suggestions_entry",
    "need-support": "ticket_entry", "community-events": "community_events", "applications": "applications_board",
    "public-events": "public_events_intro", "temporary-voice": "temporary_voice_intro",
}
ROLES = {
    "role-profile": "intro", "role-gaming": "gaming_content",
    "role-notifications": "language", "role-suggest": "platform",
}
PARTNERS = {
    "support-gamerhq": "intro", "free-games": "free_games", "amazon": "amazon",
    "electricity": "household", "gaming-deals": "instant_gaming", "ai-tools": "pixverse",
    "anime-deals": "anime_deals", "tech-deals": "tech_deals", "setup-deals": "setup_deals",
    "controller-deals": "controller_deals", "monitor-deals": "monitor_deals",
}
CHANNEL_BOARDS = {"welcome", "looking-for-group", "create-event", "announcements", "general"}


def unique_json(raw):
    from services.managed_content_batch import MAX_BYTES
    if len(raw) > MAX_BYTES:
        raise ServerMessageError("Content update file is too large.")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ServerMessageError("Invalid content JSON.") from None


def parse(data):
    from services.managed_content_batch import MAX_ROWS
    try:
        if (type(data) is not dict or not {"schema", "scope", "boards"} <= data.keys()
                or not data.keys() <= {"schema", "scope", "status", "notes", "boards"}
                or type(data["schema"]) is not int or data["schema"] != 1
                or data["scope"] != SCOPE or type(data["boards"]) is not list
                or not 1 <= len(data["boards"]) <= MAX_ROWS):
            raise ValueError
        seen = set()
        for row in data["boards"]:
            if (type(row) is not dict or not {"board", "title", "content"} <= row.keys()
                    or not row.keys() <= {"board", "title", "content", "review"}
                    or not isinstance(row["board"], str) or not re.fullmatch(r"[a-z0-9-]{1,80}", row["board"])
                    or row["board"] in seen or not isinstance(row["title"], str)
                    or not 1 <= len(row["title"]) <= 100
                    or not isinstance(row["content"], str) or not row["content"].strip()
                    or len(row["content"].encode("utf-16-le")) // 2 > 2000
                    or ("review" in row and (not isinstance(row["review"], str) or not row["review"].strip()))):
                raise ValueError
            seen.add(row["board"])
        return data["boards"]
    except (ValueError, TypeError, UnicodeError):
        raise ServerMessageError("Invalid portable content pack.") from None


def verify_host_destination(guild, target):
    owned = owned_ids(guild)
    protected_ids, _ = skill_configuration(guild)
    if blocked_destination(guild, target, protected_ids, shared=shared_id(guild, owned=owned), owned=owned):
        raise ServerMessageError("Channel is Skill-owned or its parent is protected.")


async def channel(guild, name):
    """Use only the owning persisted mapping; reject mismatches and private destinations."""
    if name not in CHANNELS or removed(guild, name):
        raise ServerMessageError(f"Missing or unsupported channel mapping: {name}.")
    from services.command_guide_service import COMMUNITY_GUIDE_CHANNEL_KEY
    key = (f"onboarding:{guild.id}:welcome" if name == "welcome" else
           COMMUNITY_GUIDE_CHANNEL_KEY if name == "bot-commands" else
           f"managed_channel:{guild.id}:{name}")
    raw = db.get_setting(key)
    target = guild.get_channel(int(raw)) if isinstance(raw, str) and raw.isascii() and raw.isdigit() else None
    names = {name, "community-commands"} if name == "bot-commands" else {name}
    if (target not in guild.text_channels or target.guild.id != guild.id
            or alias(target.name) not in names or await public_message_issue(guild, target)):
        raise ServerMessageError(f"Missing or unverified public channel mapping: {name}.")
    verify_host_destination(guild, target)
    return target


async def board_key(guild, board):
    from services.command_guide_service import COMMUNITY_GUIDE_MESSAGE_KEYS
    from services.role_panel_service import message_keys
    from services.support_service import message_key
    from cogs.server import setting_key_for
    if board in FIXED:
        return f"{FIXED[board]}:{guild.id}"
    if board in ROLES:
        return message_keys(guild, await channel(guild, "choose-your-roles"))[ROLES[board]]
    if board in PARTNERS:
        return message_key(guild, PARTNERS[board])
    if board in CHANNEL_BOARDS:
        return setting_key_for(await channel(guild, board))
    if board == "gaming-news":
        return f"instant_gaming_message:{guild.id}:gaming-news"
    if board == "choose-your-games":
        return "choose_games_message_id"
    if board == "bot-commands":
        return COMMUNITY_GUIDE_MESSAGE_KEYS[0]
    raise ServerMessageError("No explicitly supported managed board mapping.")


async def render(guild, template):
    # Portable packs must not carry foreign Discord IDs or unresolved tokens.
    if "<#" in template or "<@" in template or "discord.com/channels/" in template.lower():
        raise ServerMessageError("Use logical channel references instead of Discord IDs or member mentions.")
    references = {}
    for name in dict.fromkeys(TOKEN.findall(template)):
        references[name] = (await channel(guild, name)).mention
    rendered = TOKEN.sub(lambda match: references[match.group(1)], template)
    if "{" in rendered or "}" in rendered:
        raise ServerMessageError("Unresolved channel reference.")
    return rendered


async def inspect_board(guild, state):
    if state.get("guild_id") != guild.id:
        raise ServerMessageError("Board belongs to another server.")
    target = guild.get_channel(state["channel_id"])
    if await public_message_issue(guild, target):
        raise ServerMessageError("Board destination is not verified public.")
    verify_host_destination(guild, target)
    await managed.inspect(guild, state)


def protected(guild, state):
    if state.get("customized", True) or state["content"] != state["default_content"]:
        return True
    # Information-board enrollment deliberately records the live text as the
    # reset default. A noncanonical legacy body is still a moderator choice;
    # never silently overwrite it just because the registration is new.
    info = managed.information_boards(guild).get(state["key"])
    return bool(info and state["content"] != info[3])


async def preview(guild, actor, data):
    managed.require_admin(guild, actor)
    rows = parse(data)
    states = {state["key"]: state for state in managed.records(guild)}
    drafts, reports = [], []
    for row in rows:
        board = row["board"]
        report = {"board": board, "label": row["title"], "status": "REVIEW_REQUIRED"}
        try:
            if row.get("review"):
                raise ServerMessageError("Pack row requires individual review: " + row["review"])
            key = await board_key(guild, board)
            report["key"] = key
            state = states.get(key)
            if not state:
                raise ServerMessageError("Managed board is not registered; no adoption attempted.")
            await inspect_board(guild, state)
            content = await render(guild, row["content"])
            managed.validate(guild, key, content, state["buttons"])
            report.update(before=state["content"], after=content, message_id=str(state["message_id"]))
            if content == state["content"]:
                report["status"] = "UNCHANGED"
            elif protected(guild, state):
                report.update(status="CONFLICT", reason="Existing customized content is protected.")
            else:
                report["status"] = "READY"
                drafts.append({"key": key, "version": state["version"], "snapshot": managed.digest(state),
                               "content": content, "pack_board": board, "pack_template": row["content"]})
        except ServerMessageError as exc:
            report["reason"] = str(exc)
        except (discord.HTTPException, KeyError, TypeError, ValueError, TimeoutError):
            report["reason"] = "Board or channel verification failed."
        reports.append(report)
    # A future alias must never make two logical rows update the same pin.
    counts = {}
    for report in reports:
        if report.get("key"):
            counts[report["key"]] = counts.get(report["key"], 0) + 1
    duplicates = {key for key, count in counts.items() if count > 1}
    for report in reports:
        if report.get("key") in duplicates:
            report.update(status="REVIEW_REQUIRED", reason="Multiple pack rows target this board.")
    managed.require_admin(guild, actor)
    return [draft for draft in drafts if draft["key"] not in duplicates], reports


async def revalidate(guild, draft):
    """Fail closed if a portable reference or the target changed after preview."""
    key = await board_key(guild, draft["pack_board"])
    state = managed.load(key)
    if key != draft["key"] or not state or protected(guild, state):
        raise ServerMessageError("Portable content target changed or is customized.")
    await inspect_board(guild, state)
    if await render(guild, draft["pack_template"]) != draft["content"]:
        raise ServerMessageError("Channel references changed. Preview the content pack again.")
