"""Host-owned reciprocal role separation. No Skill-private payload inspection."""
import asyncio
import json
from collections.abc import Mapping
from weakref import WeakValueDictionary

from database import db, tenants
from services.server_service import ServerMessageError

_locks = WeakValueDictionary()


def guild_lock(guild_id):
    tenants.require_guild(guild_id)
    lock = _locks.get(guild_id)
    if lock is None:
        lock = _locks[guild_id] = asyncio.Lock()
    return lock


def history_key(guild_id, role_id):
    return f"progression_reward_role_seen:{guild_id}:{role_id}"


def _role_id(value):
    if type(value) is str and value.isascii() and value.isdecimal() and len(value) <= 20:
        value = int(value)
    if type(value) is not int or not 0 < value < 2**64:
        raise ValueError("Reward role identity could not be verified.")
    return value


def reward_role_ids(config):
    if not isinstance(config, Mapping) or not isinstance(config.get("rewards"), (list, tuple)):
        raise ValueError("Progression reward configuration could not be verified.")
    found = set()
    for reward in config["rewards"]:
        if not isinstance(reward, Mapping) or not isinstance(reward.get("grants"), (list, tuple)):
            raise ValueError("Progression reward configuration could not be verified.")
        for grant in reward["grants"]:
            if not isinstance(grant, Mapping) or not isinstance(grant.get("type"), str):
                raise ValueError("Progression reward configuration could not be verified.")
            if grant["type"] in ("role", "channel_access"):
                found.add(_role_id(grant.get("roleId")))
    return found


def require_no_team_rewards(guild, config):
    """Check all submitted reward roles, including disabled and access rewards."""
    from services.progression_role_policy import _team_role_mappings
    tenants.require_guild(guild.id)
    reward_ids = reward_role_ids(config)
    for bound in _team_role_mappings(guild):
        if bound is None:
            continue
        if not isinstance(bound, dict) or type(bound.get("role_id")) is not int:
            raise ValueError("Team role mapping could not be verified.")
        if _role_id(bound["role_id"]) in reward_ids:
            raise ValueError("Reviewed team roles cannot be Progression rewards.")


def require_no_history(guild, role_id, *, conn=None):
    tenants.require_guild(guild.id)
    key = history_key(guild.id, role_id)
    if conn is None:
        value = db.get_setting(key)
    else:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        value = row["value"] if row is not None else None
    if value is not None:
        raise ServerMessageError("Use a dedicated team role that has not been used for Progression rewards.")


def reserve_reward_role(guild, role_id):
    """Record intent before the external effect, including ambiguous outcomes.

    The same SQLite writer transaction used for team mapping excludes the
    reverse race. Existing mappings and malformed evidence fail closed.
    """
    from services import team_recruitment_roles as team
    tenants.require_guild(guild.id)
    role_id = _role_id(role_id)
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for kind in team.tickets.TEAM_APPLICATIONS:
            row = conn.execute("SELECT value FROM settings WHERE key=?", (team.key(guild, kind),)).fetchone()
            if row is None:
                continue
            bound = json.loads(row["value"])
            if not isinstance(bound, dict) or type(bound.get("role_id")) is not int:
                raise ValueError("Team role mapping could not be verified.")
            if _role_id(bound["role_id"]) == role_id:
                raise ValueError("Reviewed team roles cannot be Progression rewards.")
        conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO NOTHING",
                     (history_key(guild.id, role_id), "1"))


async def require_not_configured_reward(guild, role_id, runtime):
    """Use only the public Progression read contract; retained unknown state blocks."""
    tenants.require_guild(guild.id)
    with db.connect() as conn:
        installed = conn.execute(
            "SELECT installed FROM skill_guild_state WHERE guild_id=? AND skill_id=?",
            (guild.id, "progression")).fetchone()
        stored = conn.execute(
            "SELECT 1 FROM skill_storage WHERE guild_id=? AND skill_id=? LIMIT 1",
            (guild.id, "progression")).fetchone()
    if not (installed and installed["installed"]):
        if stored is not None:
            raise ServerMessageError("Retained Progression data needs owner review before team role mapping.")
        return
    if runtime is None:
        raise ServerMessageError("Progression configuration is unavailable; team role mapping needs review.")
    try:
        response = await runtime.call_management(
            guild_id=guild.id, skill_id="progression",
            contract_id="progression.get-config.v1", payload={})
        configured = reward_role_ids(response["config"])
    except Exception as exc:
        raise ServerMessageError("Progression configuration could not be verified.") from exc
    if role_id in configured:
        raise ServerMessageError("Choose a dedicated role, not a configured Progression reward.")


async def require_unheld(guild, role_id):
    """A new team binding may not silently confer authority on old holders."""
    tenants.require_guild(guild.id)
    if guild.me is None or guild.get_role(role_id) is None:
        raise ServerMessageError("Current team role or member inventory is unavailable.")
    saw_host = False
    try:
        async for member in guild.fetch_members(limit=None):
            if member.guild.id != guild.id:
                raise ValueError("Foreign member inventory.")
            saw_host = saw_host or member.id == guild.me.id
            if any(role.id == role_id for role in member.roles):
                raise ServerMessageError("Choose a dedicated role with no existing members.")
    except ServerMessageError:
        raise
    except Exception as exc:
        raise ServerMessageError("Current role holders could not be verified.") from exc
    if not saw_host:
        raise ServerMessageError("Current role holders could not be verified.")
