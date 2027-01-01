"""Feature self-test for Staging acceptance.

Runs after every deploy (once per version and commit) and on demand from
``/server dev``. It checks what the existing Server Check does not: installed
Skill versions against the reviewed lock, the Progression rank ladder and its
roles, the public board, Say Thanks, the feature channels with their messages, published guides, profile storage and the
real state of configured test members (readable XP, exactly the right rank
role). These checks never create, edit, assign or delete anything in Discord or
the Skills; only the report itself is posted to the private server log. On
Staging, ``selftest_journeys`` then also runs real member paths and cleans up.

Discord does not let bots press other bots' buttons and user tokens are not
allowed, so member journeys are verified through the same services the
buttons call, not by simulating clicks.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import discord

from database import db

log = logging.getLogger(__name__)

PASS, WARN, FAIL, SKIP = "PASS", "WARN", "FAIL", "SKIP"
ICONS = {PASS: "✅", WARN: "⚠️", FAIL: "❌", SKIP: "➖"}
REQUIRED_SKILLS = ("progression", "event-manager")
MAX_TEST_MEMBERS = 5
SETTLE_SECONDS = 30
LOCK = Path(__file__).resolve().parents[1] / "requirements-skills.lock"
WHEEL = re.compile(r"/([A-Za-z0-9_.]+)-(\d+(?:\.\d+)*(?:[a-z]+\d*)?)-py3-none-any\.whl")


_LAST_FINDINGS: list = []  # full Server Check of the latest run, for last.json only


@dataclass(frozen=True)
class Check:
    area: str
    name: str
    state: str
    detail: str


def members_key(guild_id):
    return f"selftest_members:{guild_id}"


def test_member_ids(guild_id) -> tuple[int, ...]:
    raw = db.get_setting(members_key(guild_id)) or ""
    return tuple(int(value) for value in raw.split(",") if value.isdigit())[:MAX_TEST_MEMBERS]


def parse_member_ids(raw) -> tuple[int, ...]:
    """Discord user IDs (snowflakes), comma/space separated. IDs are not secrets."""
    values = [value for value in re.split(r"[\s,;]+", str(raw or "").strip()) if value]
    ids = []
    for value in values:
        value = value.strip("<@!>")
        if not value.isdigit() or not 15 <= len(value) <= 21:
            raise ValueError(f"Not a Discord user ID: {value[:30]}")
        if int(value) not in ids:
            ids.append(int(value))
    if len(ids) > MAX_TEST_MEMBERS:
        raise ValueError(f"At most {MAX_TEST_MEMBERS} test accounts.")
    return tuple(ids)


def set_test_member_ids(guild_id, ids):
    db.set_setting(members_key(guild_id), ",".join(str(value) for value in ids))


def _normalize(name):
    return re.sub(r"[-_.]+", "-", str(name or "")).lower()


def expected_versions(path=LOCK) -> dict[str, str]:
    """Distribution → version for released wheels pinned in the Skills lock."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return {}
    return {_normalize(name): version for name, version in WHEEL.findall(text)}


PENDING_FLAGS = ("creating", "messagePending", "synchronizationPending", "retiring")


def _pending_resources(guild, skill_id):
    """Managed areas that keep a Skill degraded, with the reason. The Skill health names none."""
    try:
        with db.connect() as connection:
            rows = connection.execute("SELECT resource_key, state_json FROM skill_managed_resources "
                                      "WHERE guild_id=? AND skill_id=? ORDER BY resource_key",
                                      (guild.id, skill_id)).fetchall()
        found = []
        for key, raw in rows:
            flags = [flag for flag in PENDING_FLAGS if json.loads(raw).get(flag)]
            if flags:
                found.append(f"{key} ({', '.join(flags)})")
        return found
    except Exception:
        log.debug("Managed resources unreadable guild=%s", guild.id, exc_info=True)
        return []


async def _skills(bot, guild, add):
    runtime = getattr(bot, "skill_runtime", None)
    if runtime is None:
        add("Skills", "Runtime", FAIL, "Skill runtime is not loaded.")
        return
    expected = expected_versions()
    try:
        statuses = await runtime.statuses(guild_id=guild.id)
    except Exception:
        add("Skills", "Runtime", FAIL, "Skill statuses unavailable.")
        return
    seen = {status.skill_id for status in statuses}
    for skill_id in REQUIRED_SKILLS:
        if skill_id not in seen:
            add("Skills", skill_id, FAIL, "Package missing from the image.")
    for status in statuses:
        required = status.skill_id in REQUIRED_SKILLS
        if not required and not status.installed:
            continue
        wanted = expected.get(_normalize(status.source_distribution))
        if wanted and wanted != status.version:
            add("Skills", status.skill_id, FAIL, f"Version {status.version}, lock pins {wanted}.")
            continue
        ready = status.installed and status.enabled and status.running and status.health == "PASS"
        detail = f"{status.version} · " + ("enabled and healthy" if ready else
            f"installed={status.installed} enabled={status.enabled} running={status.running} health={status.health}")
        if not ready and (pending := _pending_resources(guild, status.skill_id)):
            detail += " · waiting: " + ", ".join(pending[:3]) + (f" and {len(pending) - 3} more" if len(pending) > 3 else "")
        add("Skills", status.skill_id, PASS if ready else FAIL if required else WARN, detail)


def _rank_role_issue(guild, role_id):
    from services.progression_role_policy import require_cosmetic_role
    role = guild.get_role(int(role_id))
    if role is None:
        return "role deleted"
    try:
        require_cosmetic_role(guild, role_id)
    except ValueError as error:
        return str(error)
    return ""


async def _progression(bot, guild, add, *, messages):
    from services import progression_board, progression_ranks
    ladder = await progression_ranks.load_ladder(getattr(bot, "skill_runtime", None), guild.id)
    if not ladder:
        detail = "No enabled level-role ranks configured."
        try:
            from services.progression_structure import rank_diagnosis
            reason = await rank_diagnosis(getattr(bot, "skill_runtime", None), guild)
            detail += " " + reason[:300]
        except Exception:
            log.debug("Rank diagnosis unavailable guild=%s", guild.id, exc_info=True)
        add("Progression", "Ranks", WARN, detail)
    else:
        issues = [f"{rank.name}: {issue}" for rank in ladder
                  if (issue := _rank_role_issue(guild, rank.role_id))]
        names = ", ".join(f"{rank.name} L{rank.level}" for rank in ladder[:10])
        add("Progression", "Ranks", FAIL if issues else PASS,
            "; ".join(issues)[:300] if issues else f"{len(ladder)} ranks: {names}")
    channel_id = progression_board.stored_channel_id()
    channel = guild.get_channel(channel_id) if channel_id else None
    if not channel_id:
        add("Progression", "Public board", WARN, "No board channel linked.")
    elif not isinstance(channel, discord.TextChannel):
        add("Progression", "Public board", FAIL, "Linked board channel no longer exists.")
    else:
        perms = channel.permissions_for(guild.me) if guild.me else None
        if not perms or not (perms.view_channel and perms.send_messages and perms.manage_messages):
            add("Progression", "Public board", FAIL, f"Bot lacks View/Send/Manage Messages in #{channel.name}.")
        elif messages:
            raw = db.get_setting(progression_board.MESSAGE_KEY)
            try:
                message = await channel.fetch_message(int(raw)) if raw and raw.isdigit() else None
            except (discord.NotFound, discord.HTTPException):
                message = None
            ok = message is not None and progression_board.is_board(message)
            add("Progression", "Public board", PASS if ok else FAIL,
                f"Board message in #{channel.name}." if ok else f"Board message missing in #{channel.name}.")
        else:
            add("Progression", "Public board", PASS, f"Linked to #{channel.name}.")
    from services import private_achievements, progression_appreciation, progression_board
    stored = private_achievements.load(guild.id)["rules"]
    add("Progression", "Hidden achievements", PASS if stored else WARN,
        f"{len(stored)} private rules stored." if stored else
        "No private rules stored: hidden achievements cannot be found. /server dev → Private Achievements.")
    try:
        thanks = await progression_appreciation.status(bot, guild.id)
    except Exception:
        thanks = None
    if not thanks or not thanks.get("supported"):
        add("Progression", "Say Thanks", WARN, "Not supported by the installed Skills.")
    else:
        add("Progression", "Say Thanks", PASS if thanks.get("enabled") else WARN,
            f"Enabled · {thanks.get('xp')} XP, {progression_board.limit_text(thanks)}" if thanks.get("enabled")
            else "Supported but switched off.")
    return ladder


def _boards(guild):
    """Feature, channel name, setting of its fixed message. Each feature owns its keys."""
    from services import coin_and_dice, counting, event_calendar, monster_hunt, streamer_schedule
    from services import progression_structure
    return (
        ("XP guide", progression_structure.CHANNEL, progression_structure.INFO_KEY.format(guild_id=guild.id)),
        ("Counting", counting.CHANNEL, counting.message_key(guild)),
        ("Monster Hunt", monster_hunt.CHANNEL, monster_hunt.message_key(guild)),
        ("Coin & Dice", coin_and_dice.CHANNEL, coin_and_dice.message_key(guild)),
        ("Event calendar", event_calendar.CHANNEL, event_calendar.message_key(guild.id)),
        ("Stream schedule", streamer_schedule.CHANNEL, streamer_schedule.message_key(guild.id)),
    )


async def _board(guild, name, message_key, *, messages):
    """State and detail of one feature channel. Reads only."""
    from services.channel_change_service import removed
    if removed(guild, name):
        return SKIP, "Channel removed by an admin."
    raw = db.get_setting(f"managed_channel:{guild.id}:{name}") or ""
    if not raw.isdecimal():
        return SKIP, "Not set up on this server."
    channel = guild.get_channel(int(raw))
    if not isinstance(channel, discord.TextChannel):
        return FAIL, f"Linked channel {name} no longer exists."
    perms = channel.permissions_for(guild.me) if guild.me else None
    needed = {"View Channel": "view_channel", "Send Messages": "send_messages",
              "Read Message History": "read_message_history"}
    missing = [label for label, flag in needed.items() if not getattr(perms, flag, False)]
    if missing:
        return FAIL, f"Bot lacks {', '.join(missing)} in #{channel.name}."
    message_id = db.get_setting(message_key) or ""
    if not message_id.isdecimal():
        return FAIL, f"Message not posted in #{channel.name}."
    if messages:
        try:
            await channel.fetch_message(int(message_id))
        except discord.NotFound:
            return FAIL, f"Message missing in #{channel.name}."
        except discord.HTTPException:
            return WARN, f"Message in #{channel.name} could not be read right now."
    return PASS, f"Channel and message in #{channel.name}."


async def _features(bot, guild, add, *, messages):
    from services import counting
    for label, name, key in _boards(guild):
        state, detail = await _board(guild, name, key, messages=messages)
        if name == counting.CHANNEL and state == PASS and not counting.readable(bot):
            state, detail = WARN, "Message Content Intent is off, so numbers are not counted."
        add("Features", label, state, detail)
    from services import looking_posts
    silent = looking_posts.unpingable(guild)
    add("Features", "Looking for Players", WARN if silent else PASS,
        f"Card appears without a ping in {len(silent)} game channel(s), the role is not open for mentions: "
        + ", ".join(silent[:5]) if silent else "The game roles can be pinged.")
    shared = looking_posts.other_games(guild)
    target = looking_posts.channel(guild, shared)
    ping = target is not None and looking_posts.can_ping(target, guild.get_role(int(shared["role_id"])))
    add("Features", "Looking for Players: more games", PASS if ping else WARN,
        f"Shared card in #{target.name}, role Other Games can be pinged." if ping else
        f"Shared card in #{target.name} without a ping: no role Other Games, or the bot may not ping it." if target else
        "No usable #gaming-chat, so `/looking-for` has no place for games without a role.")
    if messages:
        await _leaderboards(guild, add)


async def _leaderboards(guild, add):
    """The posted XP guide follows the leaderboard switch (text and button)."""
    from services import progression_legends, progression_structure
    raw = [db.get_setting(key) or "" for key in (progression_structure.channel_key(guild),
                                                 progression_structure.INFO_KEY.format(guild_id=guild.id))]
    channel = guild.get_channel(int(raw[0])) if raw[0].isdecimal() else None
    if channel is None or not raw[1].isdecimal():
        return add("Features", "Leaderboards", SKIP, "No XP guide on this server.")
    try:
        message = await channel.fetch_message(int(raw[1]))
    except discord.HTTPException:
        return add("Features", "Leaderboards", WARN, "The XP guide could not be read.")
    opened = progression_legends.is_open(guild.id)
    buttons = [item.label for row in message.components for item in getattr(row, "children", ())]
    shown = "Top 100" in message.content, "Top 100 Legends" in buttons
    state = "on" if opened else "frozen"
    if any(value != opened for value in shown):
        return add("Features", "Leaderboards", FAIL, f"Switched {state}, but the XP guide shows something else.")
    add("Features", "Leaderboards", PASS, f"Leaderboards are {state}; text and buttons of the XP guide match.")


def _storage(guild, add):
    try:
        with db.connect() as connection:
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "member_profile_cards" in tables:
                count = connection.execute("SELECT COUNT(*) FROM member_profile_cards WHERE guild_id=?",
                                           (guild.id,)).fetchone()[0]
                add("Profile", "Membercard storage", PASS, f"{count} stored profile card record(s).")
            else:
                add("Profile", "Membercard storage", PASS, "Created on first profile use.")
    except Exception:
        add("Profile", "Membercard storage", FAIL, "Profile storage unreadable.")


async def _website(bot, guild, add):
    """Builds the same answers the website gets, but only reports numbers."""
    from hosts.gamerhq import public_api
    from services import website_month, website_past_events, website_pulse
    runtime = getattr(bot, "skill_runtime", None)
    if runtime is not None:
        events = await public_api.events(runtime, guild)
        cards = (await public_api.streamers(runtime, guild))["streamers"]
        if events["available"]:
            rows = events["events"]
            complete = all(row["minutes"] > 0 and (row["repeat"] is not None) == row["recurring"] for row in rows)
            add("Website", "Events", PASS if complete else FAIL,
                f"{len(rows)} public session(s), {sum(row['recurring'] for row in rows)} repeating"
                + ("." if complete else "; duration or repetition missing."))
        add("Website", "Streamer cards", PASS,
            f"{len(cards)} shown, {sum(bool(card['events']) for card in cards)} with a next event.")
        window = await website_pulse.voice_window(runtime, guild)
        month = website_month.month_of(time.time())
        rows = [website_month.read(guild.id, ident, month, window=window) for ident in website_month.recent_members(guild.id)]
        known = ", ".join(f"{name} {sum(row[key] is not None for row in rows)}"
                          for key, name in (("voiceMinutes", "voice"), ("events", "events"), ("xp", "XP")))
        add("Website", "Month in review", PASS, f"Known for {len(rows)} recently active member(s): {known}.")
    items = website_past_events.sessions(guild.id)
    if items is None:
        add("Website", "Past events", SKIP, "The Event Manager does not run the events.")
    else:
        add("Website", "Past events", PASS, f"{len(items)} public session(s) in the last {website_past_events.DAYS} days.")


def _guides(guild, add):
    from services import feature_guides
    from services.community_structure_service import core_channel
    try:
        channel = core_channel(guild, "guide")
    except Exception:
        channel = None
    if channel is None:
        add("Guides", "Guide channel", WARN, "No linked guide channel; guides are not posted.")
        return
    missing = [key for key, _ in feature_guides.guides()
               if not db.get_setting(f"feature_guide:{guild.id}:{key}")]
    add("Guides", "Feature guides", FAIL if missing else PASS,
        "Not posted: " + ", ".join(missing) if missing else f"All guides posted in #{channel.name}.")


async def _members(bot, guild, add, ladder):
    ids = test_member_ids(guild.id)
    if not ids:
        add("Test accounts", "Configured", SKIP, "No test accounts set. /server dev → Self-Test → Test Accounts.")
        return
    from services import progression_member_ui, progression_ranks
    runtime = getattr(bot, "skill_runtime", None)
    progression = progression_member_ui.supports_member_progression(bot)
    for index, member_id in enumerate(ids, 1):
        label = f"Test account {index}"
        member = guild.get_member(member_id)
        if member is None:
            add("Test accounts", label, FAIL, "Not a member of this server.")
            continue
        if member.bot:
            add("Test accounts", label, FAIL, "This ID belongs to a bot.")
            continue
        if not progression:
            add("Test accounts", label, SKIP, "Progression unavailable.")
            continue
        try:
            status = await runtime.call_management(guild_id=guild.id, skill_id="progression",
                contract_id=progression_member_ui.STATUS, actor_id=member.id, payload={})
            level, xp = int(status["level"]), int(status["totalXp"])
        except Exception:
            add("Test accounts", label, FAIL, "Progression status unreadable.")
            continue
        detail = f"Level {level} · {xp:,} XP"
        if not ladder:
            add("Test accounts", label, PASS, detail)
            continue
        current, _ = progression_ranks.rank_for_level(ladder, level)
        held = {rank.role_id for rank in ladder} & {role.id for role in member.roles}
        wanted = {rank.role_id for rank in progression_ranks.ranks_for_member(ladder, level)}
        if held == wanted:
            add("Test accounts", label, PASS, detail + (f" · rank {current.name} correct" if current else " · no rank yet"))
        else:
            names = {rank.role_id: rank.name for rank in ladder}
            add("Test accounts", label, FAIL, detail + f" · expected rank {current.name if current else 'none'}, "
                "holds " + (", ".join(sorted(names[i] for i in held)) or "none"))


async def _journeys(bot, guild, add):
    from services import selftest_journeys
    if not selftest_journeys.allowed(bot):
        return
    host = next((ident for ident in test_member_ids(guild.id)
                 if (member := guild.get_member(ident)) and not member.bot), None)
    if host is None:
        add("Journeys", "Event", SKIP, "Needs a test account on this server.")
        return
    for name, journey in (("Event", selftest_journeys.event_journey),
                          ("Delete Member Data", selftest_journeys.erasure_journey),
                          ("Looking for Players", selftest_journeys.looking_journey)):
        try:
            add("Journeys", name, PASS, await journey(bot, guild, host))
        except selftest_journeys.NotPossible as reason:
            add("Journeys", name, SKIP, str(reason))
        except Exception as error:
            log.exception("Self-test journey failed: %s", name)
            add("Journeys", name, FAIL, f"{type(error).__name__}: {error}"[:200])


async def run(guild, bot, *, messages=True) -> list[Check]:
    """Checks only read, journeys run on Staging alone; a failing area never stops the others."""
    checks = []

    def add(area, name, state, detail):
        checks.append(Check(area, name, state, str(detail)[:300]))

    from release_info import get_commit, get_version
    add("Runtime", "Version", PASS, f"{get_version()} · {get_commit()[:12]}")
    from services import loop_watch
    slow, detail = loop_watch.summary()
    add("Runtime", "Button response", WARN if slow else PASS, detail)
    late, detail = loop_watch.answers()
    add("Runtime", "Button answers", WARN if late else PASS, detail)
    add("Runtime", "Bot load", PASS, loop_watch.load())
    try:
        from services.health_service import scan
        findings = await scan(guild, bot, messages=False)
        _LAST_FINDINGS[:] = [{"name": f.name, "state": f.state, "detail": f.detail} for f in findings]
        critical = [f.name for f in findings if f.state == "CRITICAL"]
        review = [f.name for f in findings if f.state in {"REPAIRABLE", "RECONCILE", "MANUAL_REVIEW", "WARN"}]
        add("Server", "Server Check", FAIL if critical else WARN if review else PASS,
            "Critical: " + ", ".join(critical[:6]) if critical else
            f"{len(review)} item(s) need review: " + ", ".join(review[:6]) if review else
            f"{len(findings)} checks passed.")
    except Exception:
        add("Server", "Server Check", FAIL, "Server Check could not run.")
    async def guarded(area, step):
        try:
            return await step()
        except Exception:
            log.exception("Self-test area %s failed", area)
            add(area, "Self-test", FAIL, "Check crashed; see bot log.")

    await guarded("Skills", lambda: _skills(bot, guild, add))
    ladder = await guarded("Progression", lambda: _progression(bot, guild, add, messages=messages)) or ()
    await guarded("Features", lambda: _features(bot, guild, add, messages=messages))
    await guarded("Website", lambda: _website(bot, guild, add))
    _storage(guild, add)
    try:
        _guides(guild, add)
    except Exception:
        log.exception("Self-test guides failed")
        add("Guides", "Self-test", FAIL, "Check crashed; see bot log.")
    await guarded("Test accounts", lambda: _members(bot, guild, add, ladder))
    if not any(check.area == "Skills" and check.state == FAIL for check in checks):
        await guarded("Journeys", lambda: _journeys(bot, guild, add))
    return checks


def counts(checks):
    return {state: sum(check.state == state for check in checks) for state in (PASS, WARN, FAIL, SKIP)}


def report(checks, *, limit=3400):
    total = counts(checks)
    head = (f"✅ {total[PASS]} passed · ⚠️ {total[WARN]} warnings · ❌ {total[FAIL]} failed"
            + (f" · ➖ {total[SKIP]} skipped" if total[SKIP] else ""))
    lines, area = [head], None
    ordered = sorted(checks, key=lambda c: (c.state == PASS, list(ICONS).index(c.state) if c.state != PASS else 0))
    for check in ordered:
        line = f"{ICONS[check.state]} **{check.area} · {check.name}** — " + discord.utils.escape_mentions(check.detail)
        if sum(len(item) + 1 for item in lines) + len(line) > limit:
            lines.append("… more in /server dev → Self-Test.")
            break
        lines.append(line)
    return "\n".join(lines)


def save(checks, path=None, *, guild_id=0):
    """Last result next to the runtime database (one file per guild), for VPS review."""
    target = Path(path) if path else db.current_path().parent / "selftest" / f"last-{int(guild_id)}.json"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        from release_info import get_commit, get_version
        payload = {"version": get_version(), "commit": get_commit(), "finishedAt": int(time.time()),
                   "counts": counts(checks), "checks": [asdict(check) for check in checks],
                   "serverCheck": [f for f in _LAST_FINDINGS if f["state"] != "PASS"]}
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        temporary.replace(target)
    except OSError:
        log.warning("Self-test result file unavailable; the server-log report remains.")


async def after_deploy(guild, bot):
    """Once per version and commit: run, store and post the report to the private server log."""
    from release_info import get_commit, get_version
    from services.server_log_service import emit
    checks = await run(guild, bot, messages=True)
    if any(check.area == "Skills" and check.state == FAIL for check in checks):
        # Event areas synchronize right after a start; only a Skill that stays unhealthy is a finding.
        await asyncio.sleep(SETTLE_SECONDS)
        checks = await run(guild, bot, messages=True)
    save(checks, guild_id=guild.id)
    total = counts(checks)
    title = ("🧪 Self-Test passed" if not total[FAIL] else f"🧪 Self-Test: {total[FAIL]} failed")
    event = f"selftest:{get_version()}:{get_commit()}:" + hashlib.sha256(
        ",".join(map(str, test_member_ids(guild.id))).encode()).hexdigest()[:8]
    await emit(guild, event, title, report(checks), management=False)
    return checks
