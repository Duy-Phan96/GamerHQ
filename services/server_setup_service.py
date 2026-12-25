from __future__ import annotations

from dataclasses import dataclass
import asyncio
import re

import discord

_repair_locks = {}


@dataclass(frozen=True)
class ChannelSpec:
    name: str
    kind: str = "text"  # text | voice | forum
    optional: bool = False


@dataclass(frozen=True)
class CategorySpec:
    name: str
    channels: tuple[ChannelSpec, ...]
    private: bool = False


# Owner decision 2026-12-22: target layout, top to bottom. New servers are built in
# this order; services/channel_layout.py brings existing servers to it once.
# Renamed channels keep their logical keys (onboarding_service.RENAMED).
SERVER_BLUEPRINT: tuple[CategorySpec, ...] = (
    CategorySpec(
        "👋 START HERE",
        (
            ChannelSpec("👋・welcome"),
            ChannelSpec("📜・rules"),
            ChannelSpec("📢・announcements"),
            ChannelSpec("📘・guide"),
        ),
    ),
    CategorySpec(
        "⚙️ SET UP YOUR PROFILE",
        (
            ChannelSpec("🎮・choose-your-games"),
            ChannelSpec("👤・choose-your-roles"),
            ChannelSpec("🏆・xp-progression"),
        ),
    ),
    CategorySpec(
        "💬 COMMUNITY",
        (
            ChannelSpec("💬・general"),
            # Owner wish 2026-12-17: the shared gaming chat sits in COMMUNITY after #general.
            ChannelSpec("🎮・gaming-chat"),
            # #newbies was merged into #introductions (2026-12-22): never created
            # again, an existing one stays until the owner archives it.
            ChannelSpec("👋・introductions"),
            ChannelSpec("📇・membercards"),
            ChannelSpec("💭・discussions", "forum"),
            ChannelSpec("🌍・hobbies", "forum"),
            ChannelSpec("🤖・bot-commands"),
        ),
    ),
    CategorySpec("🏆 EVENTS", (ChannelSpec("🎉・events"), ChannelSpec("✨・suggest-event"), ChannelSpec("🏆・tournaments"), ChannelSpec("🎁・giveaways"))),
    # Owner wish 2026-12-24: small games. See services/counting.py, monster_hunt.py and coin_and_dice.py.
    CategorySpec("🎲 MINIGAMES", (ChannelSpec("🔢・counting"), ChannelSpec("🐲・monster-hunt"), ChannelSpec("🎲・coin-and-dice"))),
    CategorySpec(
        "🔊 VOICE CHANNELS",
        (
            ChannelSpec("⚙️・manage-voice"),
            ChannelSpec("🔊 Chill Lounge", "voice"),
            ChannelSpec("➕ Create Voice", "voice"),
            ChannelSpec("😴 AFK", "voice"),
        ),
    ),
    CategorySpec("🎮 GAMES", ()),
    CategorySpec("🛍️ DEALS & SHOPPING", (ChannelSpec("📰・gaming-news"), ChannelSpec("🔥・gaming-deals"), ChannelSpec("🎁・free-games"), ChannelSpec("🌸・anime-deals"), ChannelSpec("🎧・pc-gear-deals"), ChannelSpec("🖥️・tech-deals"), ChannelSpec("🪑・setup-deals"), ChannelSpec("🤖・ai-news"), ChannelSpec("🎟️・random-coupons"))),
    # Owner wish 2026-12-21: own support category (logical key support-area; the
    # retired #support-gamerhq board keeps its old settings). See services/support_area.py.
    CategorySpec("💜 SUPPORT GAMERHQ", (ChannelSpec("💎・server-boosters"), ChannelSpec("🗳️・vote-for-gamerhq"), ChannelSpec("💝・donations"))),
    CategorySpec(
        "🆘 HELP & FEEDBACK",
        (
            ChannelSpec("❓・faq"),
            ChannelSpec("🆘・need-support"),
            ChannelSpec("💡・suggestions"),
        ),
    ),
    CategorySpec("🔒 AFFILIATE STATS", (ChannelSpec("💸・purchases"), ChannelSpec("🏆・buyer-ranking")), private=True),
    CategorySpec("🎫 SUPPORT TICKETS", (), private=True),
    CategorySpec(
        "🔒 STAFF",
        (
            ChannelSpec("💬・staff-chat"),
            ChannelSpec("💡・staff-suggestions"),
            ChannelSpec("🎫・ticket-logs"),
            ChannelSpec("🚨・mod-log"),
            ChannelSpec("📜・server-log"),
            ChannelSpec("🎮・games-log"),
            ChannelSpec("🤖・bot-log"),
            ChannelSpec("🛠️・mod-commands"),
        ),
        private=True,
    ),
)


def normalize_name(name: str) -> str:
    from services.onboarding_service import canonical
    value = name.casefold().replace("・", "-")
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return canonical(name, value)


def _find_category(guild: discord.Guild, spec: CategorySpec) -> discord.CategoryChannel | None:
    wanted = normalize_name(spec.name)
    from database import db
    logical = {'marketplace': 'partners-benefits', 'support-gamerhq': 'support-area'}.get(wanted, wanted)
    raw = db.get_setting(f'managed_category:{guild.id}:{logical}')
    mapped = guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
    if isinstance(mapped, discord.CategoryChannel):
        return mapped
    if wanted == 'marketplace':
        from services.support_service import resource
        from services.server_service import ServerMessageError
        try:
            return resource(guild, 'partners-benefits', True)
        except ServerMessageError:
            return None
    for category in guild.categories:
        current = normalize_name(category.name)
        if current == wanted:
            return category
        if wanted == "games" and current == "gaming":
            return category
    return None


def _find_channel(category: discord.CategoryChannel, spec: ChannelSpec):
    wanted = normalize_name(spec.name)
    from database import db
    logical = {'purchases': 'ig-purchases', 'buyer-ranking': 'ig-buyer-ranking'}.get(wanted, wanted)
    raw = db.get_setting(f'managed_channel:{category.guild.id}:{logical}')
    mapped = category.guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
    expected = {"text": discord.TextChannel, "voice": discord.VoiceChannel, "forum": discord.ForumChannel}[spec.kind]
    if isinstance(mapped, expected):
        return mapped
    from services.channel_adoption_service import supported
    if wanted in supported():
        from services.support_service import resource
        from services.server_service import ServerMessageError
        try:
            return resource(category.guild, wanted)
        except ServerMessageError:
            return None
    wanted = {'purchases': 'ig-purchases', 'buyer-ranking': 'ig-buyer-ranking'}.get(wanted, wanted)
    if wanted in {'gaming-news', 'gaming-deals', 'ig-purchases', 'ig-buyer-ranking'}:
        from services.instant_gaming_service import resolve
        from services.server_service import ServerMessageError
        try:
            return resolve(category.guild, wanted)
        except ServerMessageError:
            return None
    candidates = (category.voice_channels if spec.kind == "voice" else
                  [c for c in getattr(category, "channels", ()) if isinstance(c, discord.ForumChannel)]
                  if spec.kind == "forum" else category.text_channels)
    for channel in candidates:
        if normalize_name(channel.name) == wanted:
            return channel
    return None


def analyze_server(guild: discord.Guild) -> dict:
    categories = []
    missing_categories = 0
    missing_channels = 0

    from services.channel_change_service import removed
    for spec in SERVER_BLUEPRINT:
        spec = CategorySpec(spec.name, tuple(c for c in spec.channels if not removed(guild, {'purchases':'ig-purchases', 'buyer-ranking':'ig-buyer-ranking'}.get(normalize_name(c.name), normalize_name(c.name)))), spec.private)
        category = _find_category(guild, spec)
        channel_rows = []
        if category is None:
            missing_categories += 1
            missing_channels += sum(not c.optional for c in spec.channels)
            for channel_spec in spec.channels:
                channel_rows.append({"spec": channel_spec, "channel": None})
        else:
            for channel_spec in spec.channels:
                channel = _find_channel(category, channel_spec)
                if channel is None and not channel_spec.optional:
                    missing_channels += 1
                channel_rows.append({"spec": channel_spec, "channel": channel})
        categories.append({"spec": spec, "category": category, "channels": channel_rows})

    # Reflect explicitly adopted public board labels/parents in the inventory.
    from services.channel_adoption_service import supported, desired, stored
    rows_by_category = {row['category'].id: row for row in categories if row['category']}
    for row in list(categories):
        for channel_row in list(row['channels']):
            name = normalize_name(channel_row['spec'].name)
            if name not in supported() or not stored(guild, name):
                continue
            target = desired(guild, name)
            channel_row['spec'] = ChannelSpec(target['name'])
            parent = rows_by_category.get(target['category'])
            if parent and parent is not row:
                row['channels'].remove(channel_row)
                parent['channels'].append(channel_row)

    # Optional modules are reported only; /server setup does not create or delete them.
    streamer_category = next((c for c in guild.categories if normalize_name(c.name) == "streamers"), None)
    game_categories = []
    try:
        from database import db
        for game in db.get_area_games():
            category_id = game.get("category_id")
            if category_id and guild.get_channel(int(category_id)):
                game_categories.append(game)
    except Exception:
        game_categories = []

    return {
        "categories": categories,
        "missing_categories": missing_categories,
        "missing_channels": missing_channels,
        "streamer_installed": streamer_category is not None,
        "managed_games": len(game_categories),
        "complete": missing_categories == 0 and missing_channels == 0,
    }


def render_summary(guild: discord.Guild, report: dict) -> str:
    lines = [
        "# ⚙️ GamerHQ Server Setup",
        "",
        "**Owner-only setup & repair. Nothing changes until you confirm.**",
        "",
    ]
    for row in report["categories"]:
        spec: CategorySpec = row["spec"]
        category = row["category"]
        missing = sum(1 for ch in row["channels"] if ch["channel"] is None and not ch["spec"].optional)
        if category is None:
            status = f"❌ Missing (+{missing} channels)"
        elif missing:
            status = f"⚠️ {missing} channel{'s' if missing != 1 else ''} missing"
        else:
            status = "✅ Complete"
        lines.append(f"**{spec.name}** — {status}")

    lines.extend([
        "",
        f"🎮 **GAME SYSTEM** — {report['managed_games']} managed game categories detected",
        f"🎥 **STREAMER SYSTEM** — {'✅ Installed' if report['streamer_installed'] else 'ℹ️ Not installed'}",
        "",
    ])
    if report["complete"]:
        lines.append("✅ **Core GamerHQ server structure is complete.**")
    else:
        lines.append(
            "🔧 The inventory shows missing resources. This update repairs onboarding, LFG/guide boards, EVENTS and private staff suggestions. Missing unrelated resources are reported."
        )
    lines.extend([
        "",
        "Setup organizes the core boards, shared GAMES and EVENTS, publishes the central guide, and configures private suggestions. It repairs Support and DEALS & SHOPPING, public gaming-news/gaming-deals/free-games and private AFFILIATE STATS purchases/buyer-ranking with managed pins, and ensures hoisted Music Bots/Gaming Bots groups below Staff. Instant Gaming uses INSTANT_GAMING_BOT_ID. Streamer repair hides managed legacy discovery channels; Twitch controls remain disabled unless STREAMER_HUB_ENABLED is explicitly enabled.",
    ])
    return "\n".join(lines)


def render_details(report: dict) -> str:
    lines = ["# 🔍 GamerHQ Setup Details", ""]
    for row in report["categories"]:
        spec: CategorySpec = row["spec"]
        category = row["category"]
        lines.append(f"## {spec.name}")
        lines.append("✅ Category found" if category else "⚠️ Category missing (inventory only)")
        for ch in row["channels"]:
            channel_spec: ChannelSpec = ch["spec"]
            if ch["channel"]:
                lines.append(f"✅ {channel_spec.name}")
            else:
                icon = "🔊" if channel_spec.kind == "voice" else "#️⃣"
                lines.append(f"⚠️ {icon} {channel_spec.name} — missing")
        lines.append("")
    lines.append("**Update preserves welcome/newbies history; moves the existing LFG board into START HERE and adds separate create-event and public-events boards in EVENTS, repairs read-only interactions; maintains guide, suggestions and bot-command pins; creates a private inbox in existing STAFF. Only recognized obsolete bot guides are removed. Repair also deletes recorded legacy finanzberatung only after full content, thread and dependency checks; uncertain cases receive an exact MANUAL_REVIEW reason.**")
    return "\n".join(lines)


async def repair_server(guild: discord.Guild, bot=None, *, owner_id=None) -> tuple[list[str], list[str]]:
    async with _repair_locks.setdefault(guild.id, asyncio.Lock()):
        if owner_id is not None and guild.owner_id != owner_id:
            raise ValueError('Server ownership changed while waiting. Reopen setup as the current owner.')
        return await _repair_server(guild, bot)


async def _repair_server(guild: discord.Guild, bot=None) -> tuple[list[str], list[str]]:
    """Focused onboarding update. Unrelated categories/resources remain untouched."""
    from database import db
    from services.server_service import ServerMessageError
    if not db.current_path().is_file():
        raise ServerMessageError('Runtime database is missing; restore/initialize it before Discord repair.')
    with db.connect() as conn:
        if conn.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ServerMessageError('Runtime database integrity failed; repair stopped before Discord changes.')
        for table in ('settings', 'managed_roles', 'managed_message_content', 'support_tickets', 'lfg_events'):
            conn.execute(f'SELECT 1 FROM {table} LIMIT 1')
    from services.bot_group_service import sync as sync_bot_groups
    from services.bot_group_service import hoist_team_roles
    group_notes = await sync_bot_groups(guild) + await hoist_team_roles(guild)
    from services.onboarding_service import migrate_onboarding
    changed, failed = await migrate_onboarding(guild, bot)
    changed[0:0] = ['[BOT ROLES] ' + note for note in group_notes]
    from services.progression_structure import sync as sync_progression
    await sync_progression(guild, bot, changed, failed)
    from services.community_forums import ensure_starters
    try:
        await ensure_starters(guild, changed, failed)
    except Exception:
        failed.append('[FORUM] Forum welcome posts could not be checked; run repair again.')
    from services.instant_gaming_service import sync
    from services.server_service import ServerMessageError
    try:
        await sync(guild)
        changed.append('Synchronized four Instant Gaming feeds and pins; /server instant-gaming shows per-channel results, /server health reports remaining issues.')
    except (discord.HTTPException, ServerMessageError) as exc:
        failed.append(str(exc))
    from services.role_panel_service import sync as sync_roles
    try:
        await sync_roles(guild, repair=True)
        changed.append('Updated optional profile/notification roles and separate managed settings panels.')
    except (discord.HTTPException, ServerMessageError, ValueError) as exc:
        failed.append(str(exc))
    from cogs.server import refresh_future_community_messages, refresh_lfg_guide_message
    try:
        await refresh_lfg_guide_message(guild)
    except (discord.HTTPException, ServerMessageError) as exc:
        failed.append(str(exc))
    try:
        await refresh_future_community_messages(guild)
    except (discord.HTTPException, ServerMessageError) as exc:
        failed.append(str(exc))
    from services.streamer_hub_service import sync as sync_streamer
    try:
        await sync_streamer(guild)
        changed.append('Applied hidden Streamer Hub beta policy; preserved legacy data.')
    except (discord.HTTPException, ServerMessageError) as exc:
        failed.append(str(exc))
    return changed, failed


async def migrate_v27_community_and_game_channels(guild: discord.Guild) -> tuple[list[str], list[str]]:
    """One-way V27 cleanup.

    - Rename the two legacy COMMUNITY channels in place (preserves manual position/history).
    - Remove only DB-linked game memes channels.
    - Never moves channels or touches unrelated/custom channels.
    """
    changed: list[str] = []
    failed: list[str] = []

    community = next((c for c in guild.categories if normalize_name(c.name) == "community"), None)
    if community:
        renames = {
            "memes": "🏆・tournaments",
            "clips-and-highlights": "🎁・giveaways",
        }
        for old_alias, new_name in renames.items():
            # If target already exists, leave legacy channel untouched rather than risk a duplicate merge.
            target_alias = normalize_name(new_name)
            if any(normalize_name(ch.name) == target_alias for ch in community.text_channels):
                continue
            old = next((ch for ch in community.text_channels if normalize_name(ch.name) == old_alias), None)
            if old:
                try:
                    await old.edit(name=new_name, reason="GamerHQ V27 community channel migration")
                    changed.append(f"Renamed {old_alias} → {new_name}")
                except (discord.Forbidden, discord.HTTPException) as exc:
                    failed.append(f"Rename {old_alias}: {exc}")

    try:
        from database import db
        for game in db.get_area_games():
            memes_id = game.get("memes_channel_id")
            if not memes_id:
                continue
            channel = guild.get_channel(int(memes_id))
            # Delete only the channel explicitly linked as this game's legacy memes channel.
            if channel and isinstance(channel, discord.TextChannel):
                try:
                    await channel.delete(reason=f"GamerHQ V27: remove legacy game memes channel ({game['name']})")
                    changed.append(f"Removed game memes: {game['name']}")
                except (discord.Forbidden, discord.HTTPException) as exc:
                    failed.append(f"Game memes {game['name']}: {exc}")
                    continue
            db.clear_game_memes_channel(game["id"])
    except Exception as exc:
        failed.append(f"Game memes migration: {exc}")

    return changed, failed
