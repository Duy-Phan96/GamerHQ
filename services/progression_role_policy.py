"""Shared Progression role checks; no role or permission mutation."""
from database import db, tenants
from services.role_service import assignable
from services.staff_access import key as staff_key


def require_unreserved_role(guild, role):
    tenants.require_guild(guild.id)
    if db.get_setting(staff_key(guild)) == str(role.id):
        raise ValueError("The mapped private Staff role cannot be a Progression reward.")
    if any(int(row["role_id"]) == role.id for row in db.get_managed_roles() if row.get("role_id")):
        raise ValueError("Managed profile and notification roles cannot be Progression rewards.")
    if any(str(row.get("role_id")) == str(role.id) for row in db.get_all_games(active_only=False)):
        raise ValueError("Game roles cannot be Progression rewards.")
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
