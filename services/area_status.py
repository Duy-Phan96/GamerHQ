"""Short Server Check status per `/server manage` area.

Keeps the result of the last read-only Server Check per server in memory, so the
menus can show it without a new scan. It never scans, repairs or stores anything.
"""
import time
from dataclasses import dataclass

from services.health_presentation import Priority, project

MAX_AGE = 15 * 60     # older results are not shown any more
FRESH_FOR = 60        # opening the menu again within this time needs no new scan

AREAS = ('Server & Structure', 'Members', 'Community Features', 'Logs')
_BY_CHECK_AREA = {
    'Support': 'Members',
    'Games': 'Community Features',
    'Community': 'Community Features',
    'LFG & Voice': 'Community Features',
    'Integrations': 'Community Features',
}
_ICONS = {Priority.CRITICAL: '❌', Priority.ACTION: '⚠️', Priority.RECOMMENDATION: '💡'}


@dataclass(frozen=True)
class AreaStatus:
    icon: str
    # (title, next action) of every open point, most important first.
    open_points: tuple[tuple[str, str], ...]


_results: dict[int, tuple[float, dict[str, AreaStatus]]] = {}


def area_for(row):
    if row.rule.destination == 'server_log':
        return 'Logs'
    return _BY_CHECK_AREA.get(row.rule.area, 'Server & Structure')


def summarize(findings):
    """Areas without a single check are left out: no result is not a green result."""
    rows = {}
    for row in project(findings).findings:   # sorted, most important first
        rows.setdefault(area_for(row), []).append(row)
    result = {}
    for area, entries in rows.items():
        points = {}
        for row in entries:
            if row.priority < Priority.RECOMMENDATION:
                continue
            # Unknown findings share one generic rule; their stable names keep them apart.
            key = row.technical_name if row.rule.check_id == 'unclassified' else row.rule.check_id
            points.setdefault(key, (row.rule.title, row.rule.next_action))
        result[area] = AreaStatus(_ICONS.get(entries[0].priority, '✅'), tuple(points.values()))
    return result


def remember(guild_id, findings, *, now=None):
    _results[guild_id] = (time.time() if now is None else now, summarize(findings))


def latest(guild_id, *, now=None):
    """Return ``(checked_at, {area: AreaStatus})`` or ``None`` when nothing recent exists."""
    entry = _results.get(guild_id)
    if entry is None or (time.time() if now is None else now) - entry[0] > MAX_AGE:
        return None
    return entry


def is_fresh(guild_id, *, now=None):
    now = time.time() if now is None else now
    entry = latest(guild_id, now=now)
    return entry is not None and now - entry[0] <= FRESH_FOR
