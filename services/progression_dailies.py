"""Dailies: four simple tasks per day that give a little XP (owner request 2026-12-17).

Owner 2026-12-29: two monster hits replace the post in #hobbies.
Owner 2026-12-30: 2 messages are enough (before: 10).

No quest system. The Host counts trusted Discord activity per member and day
(Europe/Berlin), stores it in ``member_daily_tasks`` and, when a task is done,
records one unit of the ``dailies`` XP source through the public
``progression.record-activity.v1`` contract. The Skill applies the XP value and
daily cap; the dedupe key makes every task count once per day.

Owner decision 2026-12-17: 10 XP per task plus 10 XP bonus for all four (max 50/day).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from database import dailies as store

log = logging.getLogger(__name__)

SOURCE = "dailies"
RECORD_ACTIVITY_API = "progression.record-activity.v1"
TIMEZONE = ZoneInfo("Europe/Berlin")
TASK_XP = 10
BONUS_UNITS = 1
# The Skill counts its daily cap per UTC day, the Dailies reset at Berlin
# midnight. Double room keeps one Berlin day from clipping the next one.
SOURCE_POLICY = {"enabled": True, "xp": TASK_XP, "dailyCap": 2 * TASK_XP * 5}
BONUS = "bonus"
# Anti-spam: messages sent in a row count as one. The bot has no
# message content intent, so only the time between messages can be checked.
MESSAGE_GAP_SECONDS = 15
KEEP_DAYS = 7


@dataclass(frozen=True)
class DailyTask:
    key: str
    emoji: str
    label: str
    goal: int
    unit: str = ""


TASKS = (
    DailyTask("react", "👍", "React to a post", 1),
    DailyTask("messages", "💬", "Write 2 messages", 2),
    DailyTask("hunt", "🐲", "Hit the monster in #monster-hunt twice", 2),
    DailyTask("voice", "🎙️", "Spend 30 minutes in voice", 30, " min"),
)
TASK_KEYS = frozenset(task.key for task in TASKS)
GOALS = {task.key: task.goal for task in TASKS}


def today(now: float | None = None) -> str:
    return datetime.fromtimestamp(now if now is not None else time.time(), TIMEZONE).date().isoformat()


def next_reset(now: float | None = None) -> int:
    local = datetime.fromtimestamp(now if now is not None else time.time(), TIMEZONE)
    midnight = datetime.combine(local.date() + timedelta(days=1), datetime.min.time(), TIMEZONE)
    return int(midnight.astimezone(timezone.utc).timestamp())


def enabled_in(config) -> bool:
    return bool(((config or {}).get("xpSources") or {}).get(SOURCE, {}).get("enabled"))


def dedupe_key(guild_id: int, member_id: int, day: str, task: str) -> str:
    return f"dailies:{guild_id}:{member_id}:{day}:{task}"


async def _award(runtime, guild, member_id: int, day: str, task: str, now: int) -> bool:
    payload = {"memberId": int(member_id), "source": SOURCE, "units": 1, "occurredAt": int(now),
               "dedupeKey": dedupe_key(guild.id, member_id, day, task)}
    try:
        response = await runtime.call_management(guild_id=guild.id, skill_id="progression",
                                                 contract_id=RECORD_ACTIVITY_API, payload=payload)
    except Exception:
        log.warning("Dailies XP pending guild=%s task=%s", guild.id, task)
        return False
    store.mark_awarded(guild.id, member_id, day, task)
    try:
        from cogs.progression_activity import emit_progression_award_notice
        await emit_progression_award_notice(guild, payload, dict(response or {}))
    except Exception:
        log.warning("Progression award notice unavailable guild=%s", guild.id)
    return True


async def progress(runtime, guild, member_id: int, task: str, amount: int = 1, *, now: float | None = None) -> bool:
    """Count trusted activity; award the task (and the bonus) once when it completes.

    Returns True when this call completed the task.
    """
    if task not in TASK_KEYS or runtime is None:
        return False
    moment = int(now if now is not None else time.time())
    day = today(moment)
    if not store.add_progress(guild.id, member_id, day, task, amount, GOALS[task], moment):
        return False
    await _award(runtime, guild, member_id, day, task, moment)
    if BONUS_UNITS:
        done = store.day_progress(guild.id, member_id, day)
        if all(done.get(key, (0, False))[1] for key in TASK_KEYS) and store.add_progress(
                guild.id, member_id, day, BONUS, 1, 1, moment):
            await _award(runtime, guild, member_id, day, BONUS, moment)
    return True


async def retry_pending(runtime, guild, *, now: float | None = None) -> int:
    """Deliver XP for completed tasks whose award failed earlier today."""
    moment = int(now if now is not None else time.time())
    day = today(moment)
    delivered = 0
    for member_id, task in store.pending_awards(guild.id, day):
        delivered += await _award(runtime, guild, member_id, day, task, moment)
    return delivered


def prune(guild_id: int, *, now: float | None = None) -> None:
    moment = now if now is not None else time.time()
    store.prune(guild_id, today(moment - KEEP_DAYS * 86400))


def message_counts(guild_id: int, member_id: int, at: int, last: dict) -> bool:
    """True when this message may count for the daily; ``last`` keeps the last counted one."""
    key = (guild_id, member_id)
    if at < last.get(key, 0) + MESSAGE_GAP_SECONDS:
        return False
    if len(last) >= 10_000:
        last.clear()
    last[key] = at
    return True


def lines(state: dict) -> list[str]:
    result = []
    for task in TASKS:
        value, done = state.get(task.key, (0, False))
        mark = "✅" if done else "⬜"
        counter = "" if task.goal == 1 else f" ({min(value, task.goal)}/{task.goal}{task.unit})"
        result.append(f"{mark} {task.emoji} {task.label}{counter} · +{TASK_XP} XP")
    if BONUS_UNITS:
        bonus = state.get(BONUS, (0, False))[1]
        result.append(f"{'✅' if bonus else '⬜'} ⭐ All four done · +{TASK_XP * BONUS_UNITS} XP bonus")
    return result


def member_view(guild_id: int, member_id: int, *, now: float | None = None) -> dict:
    moment = now if now is not None else time.time()
    state = store.day_progress(guild_id, member_id, today(moment))
    return {"lines": lines(state), "resetAt": next_reset(moment),
            "tasks": [{"key": task.key, "label": task.label, "value": min(value, task.goal), "goal": task.goal,
                       "unit": task.unit.strip(), "done": done, "xp": TASK_XP}
                      for task in TASKS for value, done in (state.get(task.key, (0, False)),)],
            "bonus": {"xp": TASK_XP * BONUS_UNITS, "done": state.get(BONUS, (0, False))[1]},
            "done": sum(1 for key in TASK_KEYS if state.get(key, (0, False))[1])}


def planned_source(config):
    """Add the dailies XP source once; an owner's later change is kept."""
    sources = dict((config or {}).get("xpSources") or {})
    if SOURCE in sources:
        return None
    return dict(SOURCE_POLICY)
