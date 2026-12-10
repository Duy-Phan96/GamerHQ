from services.server_service import pin_managed_message, cleanup_pin_system_messages
import json
import re
from difflib import SequenceMatcher

import discord

import config
from config import CHOOSE_GAMES_CHANNEL_ID, DISPLAY_GROUP_ORDER
from database import db, tenants
from services.game_area_safety import coordinated_game_creation
from services.music_bot_service import with_music_access, resolve_music_role, apply_music_access


class GameStructureError(Exception):
    def __init__(self, stage: str, original: Exception):
        self.stage = stage
        self.original = original
        super().__init__(f"{stage}: {type(original).__name__}: {original}")


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def search_games(query: str, selectable_only=True, limit=25):
    games = db.get_selectable_games() if selectable_only else db.get_all_games(active_only=False)
    q = query.strip().lower()
    ranked = []

    for game in games:
        aliases = json.loads(game.get("aliases_json") or "[]")
        values = [game["name"], *aliases]
        best = 0.0

        for value in values:
            v = value.lower()
            if q == v:
                score = 1.0
            elif q in v:
                score = 0.9 + min(len(q) / max(len(v), 1), 0.09)
            else:
                score = SequenceMatcher(None, q, v).ratio()
            best = max(best, score)

        if not q or best >= 0.35:
            ranked.append((best, game))

    ranked.sort(key=lambda x: (-x[0], x[1]["name"].lower()))
    return [g for _, g in ranked[:limit]]


def _find_named(items, name):
    return [item for item in items if item.name == name]


def inspect_game_structure(guild: discord.Guild, game: dict) -> dict:
    """Read-only inspection. NEVER creates/changes anything."""
    role_name = f"{game['emoji']} {game['name']}"
    category_name = f"{game['emoji']} {game['name'].upper()}"

    roles = _find_named(guild.roles, role_name)
    categories = _find_named(guild.categories, category_name)

    plan = {
        "role_name": role_name,
        "category_name": category_name,
        "role": roles[0] if len(roles) == 1 else None,
        "category": categories[0] if len(categories) == 1 else None,
        "role_count": len(roles),
        "category_count": len(categories),
        "channels": {},
        "conflicts": [],
    }

    if len(roles) > 1:
        plan["conflicts"].append(f"Multiple roles named `{role_name}` exist.")
    if len(categories) > 1:
        plan["conflicts"].append(f"Multiple categories named `{category_name}` exist.")

    expected = [
        ("chat", "💬・chat", discord.TextChannel),
    ]
    if game.get("area_has_lfg", 1):
        expected.append(("lfg", "🎯・looking-for-group", discord.TextChannel))
    expected.append(("create_voice", "➕・create-voice", discord.VoiceChannel))

    category = plan["category"]
    for key, channel_name, expected_type in expected:
        matches = []
        if category:
            matches = [
                c for c in category.channels
                if c.name == channel_name and isinstance(c, expected_type)
            ]
        plan["channels"][key] = {
            "name": channel_name,
            "existing": matches[0] if len(matches) == 1 else None,
            "count": len(matches),
        }
        if len(matches) > 1:
            plan["conflicts"].append(
                f"Multiple `{channel_name}` channels exist in `{category_name}`."
            )

    return plan


def format_plan(plan: dict) -> str:
    def mark(existing, count=0):
        if count > 1:
            return "⚠️ CONFLICT"
        return "♻️ EXISTING" if existing else "➕ CREATE"

    lines = [
        f"**Role:** {mark(plan['role'], plan['role_count'])} `{plan['role_name']}`",
        f"**Category:** {mark(plan['category'], plan['category_count'])} `{plan['category_name']}`",
    ]

    for key in ("chat", "lfg", "create_voice"):
        if key not in plan["channels"]:
            continue
        item = plan["channels"][key]
        lines.append(
            f"**{item['name']}:** {mark(item['existing'], item['count'])}"
        )

    if plan["conflicts"]:
        lines.append("")
        lines.append("**Conflicts:**")
        lines.extend(f"• {c}" for c in plan["conflicts"])

    return "\n".join(lines)


@coordinated_game_creation
async def create_game_structure_confirmed(guild: discord.Guild, game: dict, plan: dict, *, fresh=False):
    """Deprecated entry point: old confirmations cannot create multi-channel areas."""
    raise GameStructureError('DEPRECATED', ValueError('Use Games in /server manage for one optional game channel.'))


async def remove_game_structure(guild: discord.Guild, game: dict):
    """Legacy entry point cannot bypass the reviewed removal workflow."""
    raise ValueError('Use /area manage with a safety preview and explicit confirmation.')


def build_choose_games_message(*, compact=False):
    if compact:
        return (
            "# 🎮 Choose Your Games\n\n"
            "Pick the games you play or are interested in. Your game roles are part of your "
            "GamerHQ profile and may also give you access to dedicated game channels.\n\n"
            "**Browse Games** — open your personal selector.\n"
            "**Quick Select** — jump directly to Popular or a letter range.\n"
            "**Suggest Game** — request a missing game.\n\n"
            "Changes are saved automatically. You can also use " 
            "\u0060/game select\u0060 or \u0060/game suggest\u0060 in chat."
        )
    return (
        "# 🎮 Choose Your Games\n\n"
        "Pick the games you play or are interested in. Your game roles are part of your "
        "GamerHQ profile and may also give you access to dedicated game channels.\n\n"
        "**Select Games**\n"
        "Want to manage several games at once? Use **Select Games** below. Browse Popular or A–Z "
        "and choose a game to add or remove it immediately. "
        "You can also use `/game select` in chat for a quick single-game change.\n\n"
        "**Suggest Game**\n"
        "Can't find the game you're looking for? Use **Suggest Game** below or `/game suggest` in chat.\n\n"
        "You can change your games anytime."
    )


def build_choose_games_sections():
    # Selection now lives in a personal panel. Existing section messages/IDs
    # remain available for explicit duplicate/legacy review, never auto-deleted.
    return []


def _choose_games_section_key(title: str) -> str:
    """Stable key for one category/page message, independent of message IDs."""
    cleaned = title.removeprefix("## ").strip()
    match = re.match(r"^(.*?)(?: · (\d+)/(\d+))?$", cleaned)
    if not match:
        return cleaned
    group = match.group(1).strip()
    page = match.group(2) or "1"
    return f"{group}::{page}"


def _looks_like_choose_games_message(content: str) -> bool:
    if content.startswith("# 🎮 Choose Your Games"):
        return True
    if not content.startswith("## "):
        return False
    return any(content.startswith(f"## {group}") for group in DISPLAY_GROUP_ORDER)


async def _pin_managed_message(message: discord.Message):
    await pin_managed_message(
        message,
        reason="GamerHQ managed Choose Your Games message",
    )


def _managed_message_matches(message, content, view):
    # Discord assigns numeric component IDs on send; those are not custom_ids.
    def without_ids(value):
        if isinstance(value, dict):
            return {k: without_ids(v) for k, v in value.items() if k != "id"}
        if isinstance(value, list):
            return [without_ids(v) for v in value]
        return value

    actual = [component.to_dict() for component in message.components]
    desired = view.to_components() if view is not None else []
    return (message.content == content and not message.embeds
            and without_ids(actual) == without_ids(desired))


def choose_games_channel_id(guild_id):
    """Retain an explicit legacy target; otherwise use this guild's managed link."""
    tenants.require_guild(guild_id)
    if CHOOSE_GAMES_CHANNEL_ID and (tenants.current() is None or guild_id == config.GUILD_ID):
        return CHOOSE_GAMES_CHANNEL_ID
    raw = db.get_setting(f'managed_channel:{guild_id}:choose-your-games')
    return int(raw) if raw and raw.isdecimal() else 0


async def refresh_choose_games_message(bot, view=None, intro_view=None):
    from services.managed_message_service import lock
    tenant = tenants.current()
    guild_id = tenant.guild_id if tenant else config.GUILD_ID
    channel_id = choose_games_channel_id(guild_id)
    async with lock(f'choose_games_refresh:{channel_id}'):
        return await _refresh_choose_games_message(bot, view, intro_view, channel_id=channel_id, guild_id=guild_id)


async def _refresh_choose_games_message(bot, view=None, intro_view=None, *, channel_id, guild_id):
    """
    Maintain pinned, bot-managed Choose Your Games messages.

    Existing GamerHQ Bot messages are rediscovered when stored IDs are missing,
    so refreshing the overview edits in place instead of reposting it. Duplicate
    bot-managed overview/category messages require manual review; refresh never
    deletes candidate duplicates or unknown content.
    """
    if channel_id == 0:
        return
    if view is None or intro_view is None:
        raise GameStructureError(
            "UPDATE CHOOSE-YOUR-GAMES",
            ValueError("Both category and intro views are required for a safe refresh."),
        )

    channel = bot.get_channel(channel_id)
    if (not isinstance(channel, discord.TextChannel)
            or (guild_id and channel.guild.id != guild_id)):
        raise GameStructureError(
            "UPDATE CHOOSE-YOUR-GAMES",
            RuntimeError("Configured choose-your-games channel was not found."),
        )

    try:
        from services.server_operations import private
        if (not CHOOSE_GAMES_CHANNEL_ID or guild_id != config.GUILD_ID) and private(channel):
            raise ValueError("The Choose Your Games destination is private; review its managed mapping.")
        bot_user = channel.guild.me
        bot_id = bot_user.id if bot_user else getattr(bot.user, "id", None)

        # Discover recent bot-owned managed messages. This repairs missing/stale DB
        # message IDs and prevents /game-admin overview from posting duplicates.
        discovered = []
        if bot_id is not None:
            count = 0
            async for candidate in channel.history(limit=1001, oldest_first=False):
                count += 1
                if candidate.author.id == bot_id and _looks_like_choose_games_message(candidate.content or ""):
                    discovered.append(candidate)
            if count > 1000:
                raise ValueError('MANUAL_REVIEW: selector history scan incomplete; import mappings before refresh.')
            grouped = {}
            for item in discovered:
                identity = 'intro' if item.content.startswith('# 🎮 Choose Your Games') else _choose_games_section_key(item.content)
                grouped.setdefault(identity, []).append(item)
            if any(len(items) > 1 for items in grouped.values()):
                raise ValueError('MANUAL_REVIEW: duplicate selector messages; no messages changed.')
        discovered_by_id = {message.id: message for message in discovered}

        intro_id = db.get_setting("choose_games_message_id")
        intro = None
        if intro_id:
            try:
                candidate = discovered_by_id.get(int(intro_id)) or await channel.fetch_message(int(intro_id))
                if bot_id is None or candidate.author.id == bot_id:
                    intro = candidate
            except discord.NotFound:
                pass

        discovered_intros = [m for m in discovered if (m.content or "").startswith("# 🎮 Choose Your Games")]
        if intro is None and discovered_intros:
            intro = discovered_intros[0]

        overview_view = intro_view() if callable(intro_view) else intro_view
        from services import managed_message_service as managed
        from services.server_service import upsert_fixed_message
        key = "choose_games_message_id"
        registered = managed.load(key)
        compact = managed.has_compact_selector_defaults(registered)
        if compact:
            overview_view = managed.render(registered['default_buttons'])
        if key in managed.specs(channel.guild):
            if registered:
                # The editor and owning renderer share the same saved content,
                # version and lock. Do not recover a different ID implicitly.
                if (intro is None or intro.id != registered["message_id"]
                        or not managed.mapped(channel.guild, registered)):
                    raise ValueError("MANUAL_REVIEW: registered selector identity changed.")
            elif intro is not None:
                # Legacy public controls may differ from current callbacks.
                # Preserve them until an owner reviews that exact board.
                if (not intro_id or str(intro.id) != str(intro_id)
                        or not intro.pinned or intro.attachments
                        or not _managed_message_matches(intro, build_choose_games_message(), overview_view)):
                    raise ValueError("MANUAL_REVIEW: existing selector text or controls differ; preserve the pin.")
            elif intro_id:
                raise ValueError("MANUAL_REVIEW: mapped selector pin is missing.")
            intro = await upsert_fixed_message(channel, setting_key=key,
                content=build_choose_games_message(compact=compact), pin=True, view=overview_view)
            if intro is None:
                raise ValueError("MANUAL_REVIEW: selector board is retired.")
        else:
            if registered:
                raise ValueError("MANUAL_REVIEW: registered selector destination is no longer verified.")
            if intro is None:
                intro = await channel.send(build_choose_games_message(), view=overview_view)
            elif not _managed_message_matches(intro, build_choose_games_message(), overview_view):
                await intro.edit(content=build_choose_games_message(), embed=None, view=overview_view)
            await _pin_managed_message(intro)
            db.set_setting(key, str(intro.id))


        try:
            stored_raw = json.loads(db.get_setting("choose_games_section_message_ids") or "{}")
        except (TypeError, json.JSONDecodeError):
            stored_raw = {}

        # v2 stored a positional list. Keep it only as a fallback while moving to
        # stable section keys in v3.
        legacy_ids = stored_raw if isinstance(stored_raw, list) else []
        stored_ids = stored_raw if isinstance(stored_raw, dict) else {}

        discovered_sections = {}
        for message in discovered:
            content = message.content or ""
            if not content.startswith("## "):
                continue
            key = _choose_games_section_key(content)
            if key not in discovered_sections:
                discovered_sections[key] = message

        sections = build_choose_games_sections()
        new_ids = {}
        used_ids = {intro.id}

        for idx, (title, games) in enumerate(sections):
            key = _choose_games_section_key(title)
            section_view = view(games) if callable(view) else view
            message = None

            stored_id = stored_ids.get(key)
            if stored_id:
                try:
                    candidate = discovered_by_id.get(int(stored_id)) or await channel.fetch_message(int(stored_id))
                    if bot_id is None or candidate.author.id == bot_id:
                        message = candidate
                except discord.NotFound:
                    pass

            if message is None:
                message = discovered_sections.get(key)

            if message is None and idx < len(legacy_ids):
                try:
                    candidate = await channel.fetch_message(int(legacy_ids[idx]))
                    if (bot_id is None or candidate.author.id == bot_id) and candidate.id not in used_ids:
                        message = candidate
                except discord.NotFound:
                    pass

            if message is None:
                message = await channel.send(title, view=section_view)
            elif not _managed_message_matches(message, title, section_view):
                await message.edit(content=title, embed=None, view=section_view)

            await _pin_managed_message(message)
            used_ids.add(message.id)
            new_ids[key] = message.id

        # Stale sections remain for explicit review; refresh never deletes them.
        db.set_setting("choose_games_section_message_ids", json.dumps(dict(stored_ids, **new_ids) if sections else stored_raw))
        # Remove old pin notices created by previous managed-message versions.
        await cleanup_pin_system_messages(channel, bot_user_id=bot_id, limit=100)

    except Exception as exc:
        if isinstance(exc, GameStructureError):
            raise
        raise GameStructureError("UPDATE CHOOSE-YOUR-GAMES", exc) from exc



async def rebuild_choose_games_message(bot, view=None, intro_view=None):
    """Keep the legacy destructive recovery separate from registered boards."""
    from services import managed_message_service as managed
    tenant = tenants.current()
    guild_id = tenant.guild_id if tenant else config.GUILD_ID
    channel_id = choose_games_channel_id(guild_id) if tenant else CHOOSE_GAMES_CHANNEL_ID
    async with managed.lock(f'choose_games_refresh:{channel_id}'):
        async with managed.lock('choose_games_message_id'):
            if managed.load('choose_games_message_id'):
                raise GameStructureError("REBUILD CHOOSE-YOUR-GAMES",
                    ValueError("Registered selector: use the managed message editor or reviewed reconciliation. No pins deleted."))
            return await _rebuild_choose_games_message(bot, view, intro_view)


async def _rebuild_choose_games_message(bot, view=None, intro_view=None):
    """
    Rebuild the complete bot-managed Choose Your Games UI from the current DB.

    This is intentionally a manual/admin recovery operation:
    - delete only GamerHQ Bot messages that clearly belong to Choose Your Games;
    - clear the stored managed message IDs;
    - create one fresh intro message and fresh category/page messages;
    - pin the fresh messages and persist their new IDs.

    User messages and messages from other bots are never deleted.
    """
    tenant = tenants.current()
    guild_id = tenant.guild_id if tenant else config.GUILD_ID
    channel_id = choose_games_channel_id(guild_id) if tenant else CHOOSE_GAMES_CHANNEL_ID
    if channel_id == 0:
        return {"deleted": 0, "created": 0}

    channel = bot.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel) or (tenant and channel.guild.id != guild_id):
        raise GameStructureError(
            "REBUILD CHOOSE-YOUR-GAMES",
            RuntimeError("Configured choose-your-games channel was not found."),
        )

    try:
        if tenant:
            from services.server_operations import private
            if private(channel):
                raise ValueError("The Choose Your Games destination is private; review its managed mapping.")
        bot_user = channel.guild.me
        bot_id = bot_user.id if bot_user else getattr(bot.user, "id", None)
        if bot_id is None:
            raise RuntimeError("Could not resolve the GamerHQ Bot user.")

        # Gather known managed IDs first, so stale messages can be removed even
        # when their content was edited by an older bot version.
        known_ids = set()

        intro_id = db.get_setting("choose_games_message_id")
        if intro_id:
            try:
                known_ids.add(int(intro_id))
            except (TypeError, ValueError):
                pass

        try:
            stored_raw = json.loads(db.get_setting("choose_games_section_message_ids") or "{}")
        except (TypeError, json.JSONDecodeError):
            stored_raw = {}

        if isinstance(stored_raw, dict):
            for value in stored_raw.values():
                try:
                    known_ids.add(int(value))
                except (TypeError, ValueError):
                    pass
        elif isinstance(stored_raw, list):
            for value in stored_raw:
                try:
                    known_ids.add(int(value))
                except (TypeError, ValueError):
                    pass

        # Manual overview rebuild is allowed to do a wider history scan than
        # normal user/admin actions. It is the single maintenance path that
        # deliberately repairs duplicate/stale managed messages.
        candidates = {}
        async for message in channel.history(limit=500, oldest_first=False):
            if message.author.id != bot_id:
                continue
            if message.id in known_ids or _looks_like_choose_games_message(message.content or ""):
                candidates[message.id] = message

        deleted = 0
        for message in candidates.values():
            try:
                await message.delete()
                deleted += 1
            except discord.NotFound:
                pass

        db.set_setting("choose_games_message_id", "")
        db.set_setting("choose_games_section_message_ids", "{}")

        overview_view = intro_view() if callable(intro_view) else intro_view
        intro = await channel.send(build_choose_games_message(), view=overview_view)
        await _pin_managed_message(intro)
        db.set_setting("choose_games_message_id", str(intro.id))

        new_ids = {}
        created = 1

        for title, games in build_choose_games_sections():
            section_view = view(games) if callable(view) else view
            message = await channel.send(title, view=section_view)
            await _pin_managed_message(message)
            new_ids[_choose_games_section_key(title)] = message.id
            created += 1

        db.set_setting("choose_games_section_message_ids", json.dumps(new_ids))
        await cleanup_pin_system_messages(channel, bot_user_id=bot_id, limit=100)

        return {"deleted": deleted, "created": created}

    except Exception as exc:
        if isinstance(exc, GameStructureError):
            raise
        raise GameStructureError("REBUILD CHOOSE-YOUR-GAMES", exc) from exc
