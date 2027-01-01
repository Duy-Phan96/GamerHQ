"""GamerHQ host adapter for portable Progression activity awards."""
from __future__ import annotations

import logging
import time

import discord
from discord.ext import commands, tasks

from database import db
from services.tenant_routing import tenant_cycle
from services.progression_voice import VoiceWindowTracker
from services import (
    contact_settings, game_vote, looking_alerts, looking_now, member_messages, private_achievements, progression_dailies,
    progression_fun, progression_games, progression_ranks, website_consent,
)

log = logging.getLogger(__name__)

GET_CONFIG_API = "progression.get-config.v1"
RECORD_ACTIVITY_API = "progression.record-activity.v1"
RECORD_SIGNAL_API = "progression.record-signal.v1"


def eligible_voice_members(guild: discord.Guild, channel: discord.VoiceChannel, *,
                           exclude_deafened=False) -> tuple[discord.Member, ...]:
    """Return humans eligible for one active voice minute.

    Voice XP requires at least two non-bot members and excludes the guild AFK
    channel. Muted members remain eligible; deafened members can be excluded
    by the reviewed policy. No speech or audio recording is performed.
    """
    afk = getattr(guild, "afk_channel", None)
    if afk is channel or (afk is not None and getattr(afk, "id", None) == getattr(channel, "id", None)
                          and getattr(channel, "id", None) is not None):
        return ()
    humans = tuple(member for member in channel.members if not member.bot and (
        not exclude_deafened or not (getattr(getattr(member, "voice", None), "self_deaf", False)
                                    or getattr(getattr(member, "voice", None), "deaf", False))))
    return humans if len(humans) >= 2 else ()


def interrupted_voice_members(guild, member, before, after, *, exclude_deafened):
    """Use gateway transitions to notice gaps between minute samples."""
    previous, current = getattr(before, "channel", None), getattr(after, "channel", None)
    moved = getattr(previous, "id", None) != getattr(current, "id", None)
    deaf_before = bool(getattr(before, "self_deaf", False) or getattr(before, "deaf", False))
    deaf_after = bool(getattr(after, "self_deaf", False) or getattr(after, "deaf", False))
    if getattr(member, "bot", False) or not (moved or (exclude_deafened and deaf_before != deaf_after)):
        return set()
    affected = {member.id}
    for channel in (previous, current):
        if channel is not None and not eligible_voice_members(guild, channel, exclude_deafened=exclude_deafened):
            affected.update(item.id for item in channel.members if not item.bot)
    return affected


def _member_role_ids(member) -> set[int]:
    return {
        int(role.id)
        for role in getattr(member, "roles", ())
        if getattr(role, "id", None) is not None
    }


def _selectable_game_role_ids() -> set[int]:
    role_ids: set[int] = set()
    for game in db.get_selectable_games():
        try:
            role_id = int(game.get("role_id"))
        except (TypeError, ValueError):
            continue
        if role_id > 0:
            role_ids.add(role_id)
    return role_ids


CHAT_TYPES = (discord.MessageType.default, discord.MessageType.reply)
BOOST_TYPES = tuple(getattr(discord.MessageType, name) for name in (
    "premium_guild_subscription", "premium_guild_tier_1", "premium_guild_tier_2", "premium_guild_tier_3")
    if hasattr(discord.MessageType, name))


def boost_messages_enabled(guild) -> bool:
    """Discord posts one system message per boost when the system channel allows it."""
    flags = getattr(guild, "system_channel_flags", None)
    return getattr(guild, "system_channel", None) is not None and bool(getattr(flags, "premium_subscriptions", False))


def boost_message_signal(message) -> dict | None:
    """Every boost (also repeated ones) produces its own Discord system message."""
    guild, author = getattr(message, "guild", None), getattr(message, "author", None)
    if guild is None or author is None or getattr(author, "bot", False) or message.type not in BOOST_TYPES:
        return None
    occurred_at = int(message.created_at.timestamp()) if getattr(message, "created_at", None) else int(time.time())
    return {"memberId": int(author.id), "provider": "discord", "signal": "server_boosted",
            "dedupeKey": f"discord:server_boosted:{guild.id}:message:{message.id}", "occurredAt": occurred_at}


def chat_payload(message, cooldown_minutes: int, last_award: dict) -> dict | None:
    """One small chat award per member and cooldown window; the Skill enforces it again."""
    guild, author = getattr(message, "guild", None), getattr(message, "author", None)
    if (guild is None or author is None or getattr(author, "bot", False) or getattr(message, "webhook_id", None)
            or message.type not in CHAT_TYPES):
        return None
    occurred_at = int(message.created_at.timestamp()) if getattr(message, "created_at", None) else int(time.time())
    key = (guild.id, author.id)
    if occurred_at < last_award.get(key, 0) + max(1, int(cooldown_minutes)) * 60:
        return None
    if len(last_award) >= 10_000:
        last_award.clear()
    last_award[key] = occurred_at
    return {"memberId": int(author.id), "source": "chat", "units": 1, "occurredAt": occurred_at,
            "dedupeKey": f"chat:{guild.id}:{message.id}"}


def progression_member_signals(before, after, *, now: int | None = None) -> tuple[dict, ...]:
    """Translate trusted Discord/member transitions into public Progression signals."""
    if getattr(before, "guild", None) is None or getattr(after, "guild", None) is None:
        return ()
    if before.guild.id != after.guild.id or before.id != after.id or getattr(after, "bot", False):
        return ()

    guild = after.guild
    before_roles = _member_role_ids(before)
    after_roles = _member_role_ids(after)
    signals: list[dict] = []

    booster_role = getattr(guild, "premium_subscriber_role", None)
    booster_role_id = getattr(booster_role, "id", None)
    # With boost system messages on, on_message counts every boost instead.
    if (
        not boost_messages_enabled(guild)
        and booster_role_id is not None
        and int(booster_role_id) not in before_roles
        and int(booster_role_id) in after_roles
    ):
        premium_since = getattr(after, "premium_since", None)
        if premium_since is not None and hasattr(premium_since, "timestamp"):
            occurred_at = int(premium_since.timestamp())
            signals.append({
                "memberId": int(after.id),
                "provider": "discord",
                "signal": "server_boosted",
                "dedupeKey": (
                    f"discord:server_boosted:{guild.id}:{after.id}:{occurred_at}"
                ),
                "occurredAt": occurred_at,
            })

    game_role_ids = _selectable_game_role_ids()
    if game_role_ids:
        before_games = before_roles & game_role_ids
        after_games = after_roles & game_role_ids
        collector = progression_fun.collector_signal(
            guild.id, after.id, len(before_games), len(after_games), int(now if now is not None else time.time()))
        if collector is not None:
            signals.append(collector)
        if not before_games and after_games:
            occurred_at = int(now if now is not None else time.time())
            signals.append({
                "memberId": int(after.id),
                "provider": "profile",
                "signal": "first_game_added",
                "dedupeKey": f"profile:first_game_added:{guild.id}:{after.id}",
                "occurredAt": occurred_at,
            })

    return tuple(signals)


async def celebrate_unlocks(guild, payload: dict, response: dict) -> int:
    """Celebrate the special GamerHQ Legend unlock in #xp-progression.

    Hidden unlocks are not posted (owner 2026-12-24): the member gets a direct
    message (``notify_hidden_finds``) and sees them in My Achievements.

    The Skill reports each unlock exactly once (replays return no unlocks), so
    this needs no own receipt. Best effort: a missing channel skips quietly.
    """
    achievements = [item for item in tuple(response.get("unlockedAchievements") or ())
                    if item.get("kind") == "special"]
    if not achievements or guild is None:
        return 0
    from services import progression_structure
    try:
        channel = progression_structure.find_channel(guild)
    except ValueError:
        channel = None
    if channel is None:
        return 0
    member_id = int(payload.get("memberId") or response.get("memberId") or 0)
    member = guild.get_member(member_id) if member_id else None
    sent = 0
    for achievement in achievements[:3]:
        text = progression_fun.celebration_text(member, achievement)
        if text:
            await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
            sent += 1
    return sent


async def notify_hidden_finds(guild, payload: dict, response: dict) -> bool:
    """Tell a member privately about a newly discovered hidden achievement (owner 2026-12-25).

    Only the first unlock counts as a discovery, not one that can be reached again later.
    """
    found = [item for item in tuple(response.get("unlockedAchievements") or ())
             if item.get("kind") == "hidden" and int(item.get("totalOccurrences") or 1) == 1]
    member_id = int(payload.get("memberId") or response.get("memberId") or 0)
    member = guild.get_member(member_id) if guild is not None and member_id and found else None
    if member is None or member.bot:
        return False
    try:
        await member.send(progression_fun.discovery_text(guild, found), allowed_mentions=discord.AllowedMentions.none())
    except (discord.HTTPException, PermissionError) as exc:  # Closed DMs, or DMs refused in two-server mode.
        log.info("Hidden achievement DM skipped guild=%s error=%s", guild.id, type(exc).__name__)
        return False
    return True


async def emit_progression_award_notice(guild, payload: dict, response: dict) -> bool:
    """Post human-readable achievement/reward evidence to the private Server Log."""
    try:
        await celebrate_unlocks(guild, payload, response)
    except Exception:
        log.warning("Progression celebration unavailable guild=%s", getattr(guild, "id", None))
    try:
        await notify_hidden_finds(guild, payload, response)
    except Exception as exc:
        log.warning("Hidden achievement notice unavailable guild=%s error=%s",
                    getattr(guild, "id", None), type(exc).__name__)
    achievements = tuple(response.get("unlockedAchievements") or ())
    rewards = tuple(response.get("rewardEvents") or ())
    if not achievements and not rewards:
        return False

    member_id = int(payload.get("memberId") or response.get("memberId") or 0)
    member = guild.get_member(member_id) if guild is not None and member_id else None
    member_label = (
        f"{member.display_name} ({member_id})"
        if member is not None
        else str(member_id or "unknown")
    )

    lines = [f"**Member:** {member_label}"]
    if achievements:
        lines.append("")
        lines.append("**Achievements**")
        for achievement in achievements[:10]:
            name = str(achievement.get("name") or achievement.get("id") or "Achievement")[:100]
            xp = int(achievement.get("xp") or 0)
            occurrences = int(achievement.get("occurrences") or 1)
            suffix = f" · +{xp} XP" if xp else ""
            if occurrences > 1:
                suffix += f" · {occurrences} occurrences"
            lines.append(f"• {name}{suffix}")

    if rewards:
        lines.append("")
        lines.append("**Rewards**")
        for reward in rewards[:10]:
            lines.append(f"• {str(reward.get('name') or reward.get('id') or 'Reward')[:100]}")

    if response.get("level") is not None or response.get("totalXp") is not None:
        lines.append("")
        summary = []
        if response.get("level") is not None:
            summary.append(f"Level {int(response['level'])}")
        if response.get("totalXp") is not None:
            summary.append(f"{int(response['totalXp'])} total XP")
        lines.append("**Progress:** " + " · ".join(summary))

    provider = str(payload.get("provider") or "").strip()
    signal = str(payload.get("signal") or payload.get("source") or "").strip()
    if provider or signal:
        lines.append(f"**Source:** {provider + '/' if provider else ''}{signal or 'activity'}")

    dedupe = str(payload.get("dedupeKey") or "").strip()
    event = (
        "progression-award:" + dedupe
        if dedupe
        else "progression-award:"
        + str(guild.id)
        + ":"
        + str(member_id)
        + ":"
        + str(payload.get("occurredAt") or int(time.time()))
        + ":"
        + ",".join(str(item.get("id") or "") for item in achievements + rewards)
    )

    from services.server_log_service import emit

    return await emit(
        guild,
        event,
        "🏆 Progression Award",
        "\n".join(lines),
        management=True,
    )


async def emit_progression_signal(bot, guild_id: int, payload: dict, *, attempts: int = 2) -> bool:
    """Best-effort public Runtime call; core member flows never depend on Progression."""
    runtime = getattr(bot, "skill_runtime", None) if bot is not None else None
    if runtime is None:
        return False

    try:
        status = await runtime.status(guild_id=guild_id, skill_id="progression")
    except Exception:
        log.debug(
            "Progression signal skipped because Skill status is unavailable guild=%s",
            guild_id,
            exc_info=True,
        )
        return False

    if not getattr(status, "enabled", False):
        return False

    attempts = max(1, min(int(attempts), 3))
    for attempt in range(attempts):
        try:
            response = await runtime.call_management(
                guild_id=guild_id,
                skill_id="progression",
                contract_id=RECORD_SIGNAL_API,
                payload=dict(payload),
            )
            guild = bot.get_guild(int(guild_id)) if hasattr(bot, "get_guild") else None
            if guild is not None:
                try:
                    await emit_progression_award_notice(guild, payload, dict(response or {}))
                except Exception:
                    log.warning("Progression award notice unavailable guild=%s", guild_id)
            return True
        except Exception:
            if attempt + 1 >= attempts:
                log.exception(
                    "Progression signal delivery failed guild=%s provider=%s signal=%s",
                    guild_id,
                    payload.get("provider"),
                    payload.get("signal"),
                )
    return False


async def dispatch_member_progression_signals(bot, before, after, *, now: int | None = None) -> tuple[dict, ...]:
    """Observe one member update and best-effort deliver every derived signal."""
    payloads = progression_member_signals(before, after, now=now)
    for payload in payloads:
        await emit_progression_signal(bot, after.guild.id, payload)
    return payloads


class ProgressionActivity(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._voice_windows = VoiceWindowTracker()
        self._fun_voice = private_achievements.VoiceRules()
        self._fun_sent = set()
        self._completion_cursors = {}
        self._chat_last = {}
        self._daily_message_last = {}
        self._config_cache = {}
        self._rank_cursor = {}
        self._games_cursor = {}
        self._games_checked = set()
        from services.progression_member_ui import XpGuideEntry
        bot.add_view(XpGuideEntry())
        self.voice_sampler.start()
        self.backfill_ranks.start()

    def cog_unload(self):
        self.voice_sampler.cancel()
        self.backfill_ranks.cancel()

    @tasks.loop(minutes=10)
    @tenant_cycle
    async def backfill_ranks(self):
        """Bounded rank backfill: at most 25 members per guild per pass.

        Members already at a rank's level get its role (Skill grants only on
        level-up). Unchanged members cost one read-only status call.
        """
        from database import tenants
        runtime = getattr(self.bot, "skill_runtime", None)
        tenant = tenants.current()
        for guild in tuple(self.bot.guilds):
            if tenant is not None and tenant.guild_id != guild.id:
                continue
            try:
                await self._backfill_games(guild)
            except Exception as exc:
                log.warning("Game achievement backfill skipped guild=%s (%s)", guild.id, type(exc).__name__)
            try:
                ladder = await progression_ranks.load_ladder(runtime, guild.id)
            except Exception:
                ladder = ()
            if not ladder:
                continue
            members = sorted((m for m in guild.members if not m.bot), key=lambda m: m.id)
            cursor = self._rank_cursor.get(guild.id, 0)
            batch = [m for m in members if m.id > cursor][:25]
            self._rank_cursor[guild.id] = batch[-1].id if len(batch) == 25 else 0
            for member in batch:
                try:
                    await progression_ranks.backfill_member_rank(runtime, guild, member, ladder)
                except Exception as exc:
                    log.warning("Progression rank backfill skipped guild=%s (%s)", guild.id, type(exc).__name__)

    async def _backfill_games(self, guild):
        """Achievements for games already in the profile: 25 members per pass, once per bot start.

        The number of reached signals is part of the marker, so a member who
        later reaches the next one is looked at again.
        """
        config = await self._cached_config(guild)
        wanted = progression_games.achievements_by_signal(config)
        if not wanted:
            return
        game_roles = _selectable_game_role_ids()
        candidates = []
        for member in guild.members:
            games = 0 if member.bot else len(_member_role_ids(member) & game_roles)
            reached = sum(1 for signal in wanted if games >= progression_games.GAMES_NEEDED[signal])
            if reached and (guild.id, member.id, reached) not in self._games_checked:
                candidates.append((member.id, games, reached))
        cursor = self._games_cursor.get(guild.id, 0)
        batch = sorted(item for item in candidates if item[0] > cursor)[:25]
        self._games_cursor[guild.id] = batch[-1][0] if len(batch) == 25 else 0
        for member_id, games, reached in batch:
            try:
                status = await self.bot.skill_runtime.call_management(
                    guild_id=guild.id, skill_id="progression", contract_id=progression_ranks.MEMBER_STATUS_API,
                    actor_id=member_id, payload={})
            except Exception as exc:
                log.warning("Game achievement check skipped guild=%s (%s)", guild.id, type(exc).__name__)
                continue
            payloads = progression_games.missing_signals(
                guild.id, member_id, games, wanted, status["achievements"], int(time.time()))
            if all([await emit_progression_signal(self.bot, guild.id, payload) for payload in payloads]):
                self._games_checked.add((guild.id, member_id, reached))

    @backfill_ranks.before_loop
    async def before_backfill_ranks(self):
        await self.bot.wait_until_ready()

    async def _management(self, guild_id: int, contract_id: str, payload: dict):
        runtime = getattr(self.bot, "skill_runtime", None)
        if runtime is None:
            raise RuntimeError("Skill Runtime unavailable")
        return await runtime.call_management(
            guild_id=guild_id,
            skill_id="progression",
            contract_id=contract_id,
            payload=payload,
        )

    async def _enabled_config(self, guild: discord.Guild):
        runtime = getattr(self.bot, "skill_runtime", None)
        if runtime is None:
            return None
        try:
            status = await runtime.status(guild_id=guild.id, skill_id="progression")
            if not status.enabled:
                return None
            response = await self._management(guild.id, GET_CONFIG_API, {})
            return dict(response.get("config") or {})
        except Exception:
            log.exception("Progression config unavailable for guild=%s", guild.id)
            return None

    async def _cached_config(self, guild):
        cached = self._config_cache.get(guild.id)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        config = await self._enabled_config(guild)
        self._config_cache[guild.id] = (time.monotonic() + 120, config)
        return config

    @commands.Cog.listener()
    async def on_message(self, message):
        guild = getattr(message, "guild", None)
        if guild is None or getattr(getattr(message, "author", None), "bot", True):
            return
        signal = boost_message_signal(message)
        if signal is not None:
            await emit_progression_signal(self.bot, guild.id, signal)
            return
        if message.type not in CHAT_TYPES:
            return
        await self._fun_message(guild, message)
        config = await self._cached_config(guild)
        if progression_dailies.enabled_in(config) and not getattr(message, "webhook_id", None):
            created = getattr(message, "created_at", None)
            sent_at = int(created.timestamp()) if created else int(time.time())
            if progression_dailies.message_counts(guild.id, message.author.id, sent_at, self._daily_message_last):
                await self._daily(guild, message.author.id, "messages")
        source = dict(((config or {}).get("xpSources") or {}).get("chat") or {})
        if not source.get("enabled"):
            return
        payload = chat_payload(message, int(source.get("cooldownMinutes", 10)), self._chat_last)
        if payload is None:
            return
        try:
            response = await self._management(guild.id, RECORD_ACTIVITY_API, payload)
        except Exception:
            log.warning("Progression chat observation failed guild=%s", guild.id)
            return
        try:
            await emit_progression_award_notice(guild, payload, dict(response or {}))
        except Exception:
            log.warning("Progression award notice unavailable guild=%s", guild.id)

    async def _daily(self, guild, member_id, task, amount=1):
        try:
            await progression_dailies.progress(getattr(self.bot, "skill_runtime", None), guild, member_id, task, amount)
        except Exception:
            log.warning("Dailies progress unavailable guild=%s task=%s", guild.id, task, exc_info=True)

    async def count_daily(self, guild, member_id, task):
        """For other cogs: count a task while Dailies are on."""
        if progression_dailies.enabled_in(await self._cached_config(guild)):
            await self._daily(guild, member_id, task)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        """Dailies: a reaction on someone else's message."""
        guild = self.bot.get_guild(payload.guild_id) if payload.guild_id else None
        member = getattr(payload, "member", None)
        if guild is None or member is None or member.bot:
            return
        author_id = getattr(payload, "message_author_id", None)
        if author_id is not None and int(author_id) == member.id:
            return
        if progression_dailies.enabled_in(await self._cached_config(guild)):
            await self._daily(guild, member.id, "react")

    async def _fun_message(self, guild, message):
        """Hidden achievements that ask for a message; at most one Skill call per deed."""
        created = getattr(message, "created_at", None)
        if created is None or getattr(message, "webhook_id", None):
            return
        for payload in private_achievements.at_moment(guild.id, message.author.id, "message", created):
            if payload["dedupeKey"] in self._fun_sent:
                continue
            if len(self._fun_sent) >= 50_000:
                self._fun_sent.clear()
            self._fun_sent.add(payload["dedupeKey"])
            await emit_progression_signal(self.bot, guild.id, payload)

    async def _fun_voice_sample(self, guild, minute):
        afk = getattr(guild, "afk_channel", None)
        present, alone = set(), set()
        for channel in guild.voice_channels:
            if afk is not None and getattr(afk, "id", None) == getattr(channel, "id", None):
                continue
            humans = [member.id for member in channel.members if not member.bot]
            present.update(humans)
            if len(humans) == 1:
                alone.update(humans)
        for payload in self._fun_voice.sample(guild.id, present, alone, minute):
            await emit_progression_signal(self.bot, guild.id, payload)

    @commands.Cog.listener()
    async def on_raw_member_remove(self, payload):
        website_consent.forget(payload.guild_id, payload.user.id)
        looking_now.stop(payload.guild_id, payload.user.id)
        looking_alerts.forget(payload.guild_id, payload.user.id)
        game_vote.forget(payload.guild_id, payload.user.id)
        member_messages.forget(payload.guild_id, payload.user.id)
        contact_settings.forget(payload.guild_id, payload.user.id)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        await dispatch_member_progression_signals(self.bot, before, after)
        await self._reconcile_rank(before, after)

    async def _reconcile_rank(self, before, after):
        """Keep one rank role after the Skill grants a higher one (#511 R1)."""
        if getattr(after, "bot", False) or not progression_ranks.added_role_ids(before, after):
            return
        try:
            ladder = await progression_ranks.load_ladder(getattr(self.bot, "skill_runtime", None), after.guild.id)
            if ladder and progression_ranks.added_role_ids(before, after) & {rank.role_id for rank in ladder}:
                await progression_ranks.reconcile_member_rank(after.guild, after, ladder)
        except Exception:
            log.warning("Progression rank reconciliation failed guild=%s", after.guild.id, exc_info=True)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        # The tracker is transient and keyed by guild; no DB or Discord writes.
        guild = member.guild
        policy = self._voice_windows.policies.get(guild.id)
        if policy is not None:
            self._voice_windows.invalidate(guild.id,
                interrupted_voice_members(guild, member, before, after, exclude_deafened=policy[1]))

    @tasks.loop(minutes=1)
    @tenant_cycle
    async def voice_sampler(self):
        for guild in tuple(self.bot.guilds):
            # In admitted multi-tenant operation the existing cycle calls once
            # per scope; never traverse another tenant's outbox.
            from database import tenants
            try:
                tenants.require_guild(guild.id)
            except Exception:
                continue
            from services.progression_completion import deliver_page
            try:
                self._completion_cursors[guild.id] = await deliver_page(self.bot,guild,
                    after=self._completion_cursors.get(guild.id,""))
            except Exception as exc:
                log.warning("Completion page unavailable guild=%s error=%s",guild.id,type(exc).__name__)
            config = await self._enabled_config(guild)
            if config is None:
                self._fun_voice.clear_guild(guild.id)
            else:
                try:
                    await self._fun_voice_sample(guild, int(time.time()) // 60)
                except Exception as exc:
                    log.warning("Fun voice sample skipped guild=%s error=%s", guild.id, type(exc).__name__)
            source = dict(((config or {}).get("xpSources") or {}).get("voice") or {})
            exclude_deafened = source.get("excludeDeafened") is True
            if progression_dailies.enabled_in(config):
                await self._sample_dailies(guild, exclude_deafened)
            if not source.get("enabled"):
                self._voice_windows.clear_guild(guild.id)
                continue
            window = max(1, int(source.get("windowMinutes", 10)))
            minute = int(time.time()) // 60
            eligible = {member.id for channel in guild.voice_channels
                for member in eligible_voice_members(guild, channel, exclude_deafened=exclude_deafened)}
            payloads = self._voice_windows.sample(guild.id, eligible, minute, window,
                policy=(window, exclude_deafened, config.get("revision")))
            for payload in payloads:
                try:
                    response = await self._management(guild.id, RECORD_ACTIVITY_API, payload)
                except Exception:
                    # Keep the exact completed window, not additional unobserved
                    # minutes. The Skill atomically deduplicates a lost response.
                    log.warning("Progression voice observation pending guild=%s", guild.id)
                    continue
                self._voice_windows.ack(guild.id, payload["memberId"], payload["dedupeKey"])
                try:
                    await emit_progression_award_notice(guild, payload, dict(response or {}))
                except Exception:
                    log.warning("Progression award notice unavailable guild=%s", guild.id)

    async def _sample_dailies(self, guild, exclude_deafened):
        """One Dailies voice minute per eligible member (same rule as Voice XP)."""
        runtime = getattr(self.bot, "skill_runtime", None)
        for channel in guild.voice_channels:
            for member in eligible_voice_members(guild, channel, exclude_deafened=exclude_deafened):
                await self._daily(guild, member.id, "voice")
        try:
            await progression_dailies.retry_pending(runtime, guild)
            if int(time.time()) // 60 % 60 == 0:
                progression_dailies.prune(guild.id)
        except Exception:
            log.warning("Dailies maintenance unavailable guild=%s", guild.id)

    @voice_sampler.before_loop
    async def before_voice_sampler(self):
        await self.bot.wait_until_ready()


async def award_completed_lfg(bot, guild: discord.Guild, event: dict) -> None:
    """Award completion XP once per event/member using stable dedupe keys."""
    runtime = getattr(bot, "skill_runtime", None) if bot is not None else None
    if runtime is None:
        return
    try:
        status = await runtime.status(guild_id=guild.id, skill_id="progression")
        if not status.enabled:
            return
    except Exception:
        return

    # The Phase 5 package requires confirmed completion evidence. The legacy
    # LFG roster cannot prove attendance or successful hosting. Preserve the
    # old package's compatibility path only; never silently award on upgrade.
    registry = getattr(runtime, "registry", None)
    if registry is not None and registry.contains("progression"):
        manifest = registry.get("progression").manifest
        if "progression.validate-config.v1" in {api.id for api in manifest.management_apis.exposes}:
            log.debug("Legacy LFG completion excluded from confirmed progression guild=%s", guild.id)
            return

    occurred_at = int(event.get("ended_at") or time.time())
    event_id = int(event["id"])
    host_id = int(event["host_id"])
    joined = {
        int(row["user_id"])
        for row in db.get_lfg_event_members(event_id)
        if row["status"] == "joined"
    }
    joined.add(host_id)

    async def record(member_id: int, source: str):
        try:
            payload = {
                "memberId": member_id,
                "source": source,
                "units": 1,
                "occurredAt": occurred_at,
                "dedupeKey": f"lfg:{event_id}:{source}:{member_id}",
            }
            response = await runtime.call_management(
                guild_id=guild.id,
                skill_id="progression",
                contract_id=RECORD_ACTIVITY_API,
                payload=payload,
            )
            await emit_progression_award_notice(
                guild,
                payload,
                dict(response or {}),
            )
        except Exception:
            log.exception(
                "Progression event award failed guild=%s event=%s member=%s source=%s",
                guild.id, event_id, member_id, source,
            )

    for member_id in sorted(joined):
        await record(member_id, "lfgParticipation")
    await record(host_id, "eventHost")


async def setup(bot: commands.Bot):
    await bot.add_cog(ProgressionActivity(bot))
