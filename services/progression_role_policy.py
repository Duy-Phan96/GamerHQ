"""Shared Progression role checks; no role or permission mutation."""
from importlib import import_module

from database import db, tenants
from services.role_service import assignable
from services.staff_access import key as staff_key


def _team_role_mappings(guild):
    """Reuse the reviewed Phase 4 mapping API when the companion is installed.

    Absence of the module is supported on earlier Host revisions. A broken
    import or invalid mapping is not equivalent to absence: fail closed.
    """
    try:
        team = import_module("services.team_recruitment_roles")
    except ModuleNotFoundError as exc:
        if exc.name != "services.team_recruitment_roles":
            raise
        return ()
    # The recruitment registry is the authority for supported positions.
    # Includes Commentator and future reviewed positions without copying
    # their keys, role names or settings schema.
    kinds = team.tickets.TEAM_APPLICATIONS
    if not isinstance(kinds, dict) or not {team.MOD, team.EVENT} <= set(kinds):
        raise ValueError("Team role registry could not be verified.")
    return tuple(team.mapping(guild, kind) for kind in kinds)


def require_unreserved_role(guild, role):
    tenants.require_guild(guild.id)
    if db.get_setting(staff_key(guild)) == str(role.id):
        raise ValueError("The mapped private Staff role cannot be a Progression reward.")
    if any(int(row["role_id"]) == role.id for row in db.get_managed_roles() if row.get("role_id")):
        raise ValueError("Managed profile and notification roles cannot be Progression rewards.")
    if any(str(row.get("role_id")) == str(role.id) for row in db.get_all_games(active_only=False)):
        raise ValueError("Game roles cannot be Progression rewards.")
    for mapping in _team_role_mappings(guild):
        if mapping is not None:
            if not isinstance(mapping, dict) or type(mapping.get("role_id")) is not int or mapping["role_id"] <= 0:
                raise ValueError("Team role mapping could not be verified.")
            if mapping["role_id"] == role.id:
                raise ValueError("Reviewed team roles cannot be Progression rewards.")
    return role


def require_no_channel_grants(guild, role):
    """Check current channel/category overrides; fail closed on missing evidence."""
    channels = getattr(guild, "channels", None)
    if channels is None:
        raise ValueError("Current channel permissions could not be verified.")
    for channel in channels:
        lookup = getattr(channel, "overwrites_for", None)
        if not callable(lookup):
            raise ValueError("Current channel permissions could not be verified.")
        if lookup(role).pair()[0].value:
            raise ValueError("Roles with explicit channel permissions are not cosmetic level roles.")
    return role


def require_cosmetic_role(guild, role_id):
    role = guild.get_role(int(role_id))
    if not assignable(role, guild):
        raise ValueError("Choose a permissionless, manageable, non-Staff role.")
    require_unreserved_role(guild, role)
    return require_no_channel_grants(guild, role)
