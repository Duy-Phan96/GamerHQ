"""Host-owned, invocation-scoped management actor policy. No Discord writes."""
from dataclasses import dataclass

import discord

from database import tenants
from services.server_service import ServerMessageError

ORGANIZE = "event-manager.official.organize.v1"
ADMINISTER = "event-manager.official.administer.v1"
MODERATE = "event-manager.lobby.moderate.v1"


@dataclass(slots=True)
class ManagementInvocation:
    guild_id: int
    skill_id: str
    actor_id: int | None
    active: bool = True
    contract_id: str | None = None
    voice_departure: tuple[str, int] | None = None

    def matches(self, guild_id, skill_id, actor_id):
        return (self.active and type(actor_id) is int and 0 < actor_id < 2**64
                and (self.guild_id, self.skill_id, self.actor_id) == (guild_id, skill_id, actor_id))


class ManagementActorAuthority:
    def __init__(self, guild, invocation):
        self._guild = guild
        self._invocation = invocation

    async def _member(self, member_id):
        member = await self._guild.fetch_member(member_id)
        if member.id != member_id or member.guild.id != self._guild.id or member.bot:
            raise PermissionError("Current human guild membership required.")
        return member

    def _admin(self, member):
        return member.id == self._guild.owner_id or member.guild_permissions.administrator

    async def _event_admin(self, member):
        """Manage every event: server administrators and the event team."""
        return self._admin(member) or await self._event_team(member)

    async def _streamer(self, member):
        """Streamer Hub (owner 2026-12-17): a streamer hosts their own slot event.

        Only the stored managed Streamer role ID, permissionless, counts. It
        lets the streamer organize official events an administrator assigned
        to them; creating events stays with the event team (Host gate).
        """
        from services.streamer_area import role_id
        rid = role_id(self._guild)
        if rid is None:
            return False
        lookup = getattr(self._guild, "get_role", None)
        role = lookup(rid) if lookup else None
        if role is None or role.permissions.value != 0 or role.managed:
            return False
        current = await self._member(member.id)
        return any(held.id == role.id for held in current.roles)

    async def _rank_host(self, member):
        """From Silver a member hosts the events the team confirmed (owner 2026-12-31).

        Only stored, permissionless rank roles count. Like a streamer, the member can
        organize an event that was assigned to them; creating stays with the event team.
        """
        from services import rank_perks
        from services.progression_structure import BASE_RANKS, find_role
        current = await self._member(member.id)
        rank = next((rank for rank in BASE_RANKS if rank.key == rank_perks.rank_of(current)), None)
        if rank is None or not rank_perks.event_limit(current):
            return False
        role = find_role(self._guild, rank)
        return role is not None and role.permissions.value == 0 and not role.managed

    async def _organizer(self, member):
        if self._admin(member):
            return True
        if await self._streamer(member) or await self._rank_host(member):
            return True
        return await self._event_team(member)

    async def _event_team(self, member):
        """Event team (owner 2026-12-21): Event Managers create and manage all
        events, including official ones, but are never Staff or moderators.

        Only the reviewed, permissionless Event Manager mapping counts.
        """
        from services import team_recruitment_roles as roles
        bound = roles.mapping(self._guild, roles.EVENT)
        if not bound:
            return False
        # Reuse reviewed recruitment mapping and current role/overwrite policy.
        role, signature = await roles.inspect_role(self._guild, roles.EVENT, bound["role_id"])
        if signature != bound or roles.mapping(self._guild, roles.EVENT) != bound:
            return False
        current = await self._member(member.id)
        return roles.holds(current, role.id)

    async def _moderator(self, member):
        """Delegate only lobby moderation, never official or server administration."""
        if self._admin(member):
            return True
        from services import team_recruitment_roles as roles
        bound = roles.mapping(self._guild, roles.MOD)
        if not bound:
            return False
        # The same verified, tenant-scoped mapping used for recruitment. Do not
        # infer authority from a role name or broad Discord permission.
        role, signature = await roles.inspect_role(self._guild, roles.MOD, bound["role_id"])
        if role.id != bound["role_id"] or signature != bound:
            return False
        current = await self._member(member.id)
        return roles.mapping(self._guild, roles.MOD) == bound and roles.holds(current, role.id)

    async def allows(self, policy, *, subject_id=None):
        call = self._invocation
        guild = self._guild
        if (not call.matches(guild.id, "event-manager", call.actor_id)
                or policy not in (ORGANIZE, ADMINISTER, MODERATE)):
            return False
        try:
            tenants.require_guild(guild.id)
            actor = await self._member(call.actor_id)
            if subject_id is not None:
                if (policy != ORGANIZE or type(subject_id) is not int
                        or not 0 < subject_id < 2**64 or not await self._event_admin(actor)):
                    return False
                target = await self._member(subject_id)
                result = await self._organizer(target)
                actor = await self._member(call.actor_id)
                result = result and await self._event_admin(actor)
            elif policy == ADMINISTER:
                result = await self._event_admin(actor)
            elif policy == MODERATE:
                result = await self._moderator(actor)
            else:
                result = await self._organizer(actor)
            return bool(result and call.matches(guild.id, "event-manager", call.actor_id))
        except (discord.HTTPException, TimeoutError, PermissionError, ValueError,
                TypeError, KeyError, ServerMessageError):
            return False
