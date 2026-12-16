"""Read-only feature self-test for Staging acceptance (stage 1).

Runs after every deploy (once per version and commit) and on demand from
``/server dev``. It checks what the existing Server Check does not: installed
Skill versions against the reviewed lock, the Progression rank ladder and its
roles, the public board, Say Thanks, published guides, profile storage and the
real state of configured test members (readable XP, exactly the right rank
role). It never creates, edits, assigns or deletes anything in Discord or the
Skills; only the report itself is posted to the private server log.

Discord does not let bots press other bots' buttons and user tokens are not
allowed, so member journeys are verified through the same services the
buttons call, not by simulating clicks.
"""
from __future__ import annotations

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
        add("Progression", "Ranks", WARN, "No enabled level-role ranks configured.")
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
    from services import progression_appreciation
    try:
        thanks = await progression_appreciation.status(bot, guild.id)
    except Exception:
        thanks = None
    if not thanks or not thanks.get("supported"):
        add("Progression", "Say Thanks", WARN, "Not supported by the installed Skills.")
    else:
        add("Progression", "Say Thanks", PASS if thanks.get("enabled") else WARN,
            f"Enabled · {thanks.get('xp')} XP, cap {thanks.get('dailyCap')}/day" if thanks.get("enabled")
            else "Supported but switched off.")
    return ladder


def _read_only(guild, channel):
    everyone = channel.overwrites_for(guild.default_role)
    return everyone.view_channel is not False and everyone.send_messages is False


async def _structure(guild, add, ladder, *, messages):
    """Bot-created structure: #xp-progression, rank roles, #membercards."""
    from services import progression_board, progression_structure as xp
    raw = db.get_setting(xp.channel_key(guild))
    channel = guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
    if not isinstance(channel, discord.TextChannel):
        add("Structure", "#xp-progression", FAIL, "Not created yet. /server manage → Update/Repair creates it.")
    else:
        problems = []
        if not _read_only(guild, channel):
            problems.append("members can post")
        if progression_board.stored_channel_id() != channel.id:
            problems.append("board is not in this channel")
        if messages and not problems:
            info = db.get_setting(xp.INFO_KEY.format(guild_id=guild.id))
            try:
                message = await channel.fetch_message(int(info)) if info and info.isdigit() else None
            except (discord.NotFound, discord.HTTPException):
                message = None
            if message is None or not (message.content or "").startswith(xp.INFO_HEADER):
                problems.append("pinned XP explainer missing")
        add("Structure", "#xp-progression", FAIL if problems else PASS,
            "; ".join(problems) if problems else f"#{channel.name}: read-only, explainer and board present.")
    top = getattr(getattr(guild, "me", None), "top_role", None)
    ladder_roles = {rank.role_id for rank in ladder}
    missing, bad = [], []
    for rank in xp.RANKS:
        raw = db.get_setting(xp.role_key(guild, rank))
        role = guild.get_role(int(raw)) if raw and str(raw).isdigit() else None
        if role is None:
            missing.append(rank.name)
        elif role.permissions.value != 0 or (top is not None and role >= top) or role.id not in ladder_roles:
            bad.append(rank.name)
    if missing or bad:
        add("Structure", "Rank roles", FAIL,
            (f"Missing: {', '.join(missing)}. " if missing else "")
            + (f"Has permissions, is above the bot or no enabled reward: {', '.join(bad)}." if bad else ""))
    else:
        add("Structure", "Rank roles", PASS, f"All {len(xp.RANKS)} ranks exist, permissionless, below the bot, linked.")
    from services.community_structure_service import core_channel
    try:
        cards = core_channel(guild, "membercards")
    except Exception:
        cards = None
    if cards is None:
        add("Structure", "#membercards", FAIL, "Not created yet. /server manage → Update/Repair creates it.")
    else:
        add("Structure", "#membercards", PASS if _read_only(guild, cards) else FAIL,
            f"#{cards.name} is read-only for members." if _read_only(guild, cards) else "Members can post.")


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
        wanted = {current.role_id} if current else set()
        if held == wanted:
            add("Test accounts", label, PASS, detail + (f" · rank {current.name} correct" if current else " · no rank yet"))
        else:
            names = {rank.role_id: rank.name for rank in ladder}
            add("Test accounts", label, FAIL, detail + f" · expected rank {current.name if current else 'none'}, "
                "holds " + (", ".join(sorted(names[i] for i in held)) or "none"))


async def run(guild, bot, *, messages=True) -> list[Check]:
    """All checks are read-only; a failing area never stops the others."""
    checks = []

    def add(area, name, state, detail):
        checks.append(Check(area, name, state, str(detail)[:300]))

    from release_info import get_commit, get_version
    add("Runtime", "Version", PASS, f"{get_version()} · {get_commit()[:12]}")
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
    _storage(guild, add)
    try:
        _guides(guild, add)
    except Exception:
        log.exception("Self-test guides failed")
        add("Guides", "Self-test", FAIL, "Check crashed; see bot log.")
    await guarded("Structure", lambda: _structure(guild, add, ladder, messages=messages))
    await guarded("Test accounts", lambda: _members(bot, guild, add, ladder))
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
    save(checks, guild_id=guild.id)
    total = counts(checks)
    title = ("🧪 Self-Test passed" if not total[FAIL] else f"🧪 Self-Test: {total[FAIL]} failed")
    event = f"selftest:{get_version()}:{get_commit()}:" + hashlib.sha256(
        ",".join(map(str, test_member_ids(guild.id))).encode()).hexdigest()[:8]
    await emit(guild, event, title, report(checks), management=False)
    return checks
