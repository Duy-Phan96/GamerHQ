"""Composition root for the portable Skill Runtime inside GamerHQ."""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass
import logging
import time

from skill_runtime.contracts.capabilities import SkillCapability
from skill_runtime.contracts.context import SkillContext, SkillRegistrationContext
from skill_runtime.contracts.errors import CapabilityUnavailableError, ResourceNotFoundError
from skill_runtime.runtime.api_router import SkillApiRouter
from skill_runtime.runtime.event_bus import EventBus
from skill_runtime.runtime.management_router import SkillManagementRouter, SkillManagementError
from skill_runtime.runtime.manager import SkillManager
from skill_runtime.runtime.registry import SkillRegistry
from skill_runtime.runtime.scheduler import SchedulerEngine, ScopedScheduler
from skill_runtime.runtime.scoped import ScopedEventBus, ScopedSkillApi
from skill_runtime.runtime.registration import ScopedSchedulerRegistration, ScopedSkillApiRegistration, ScopedSkillManagementRegistration

from config import GAMERHQ_SKILL_SECRET_KEY

from .skill_discord import DISCORD_HOST_CAPABILITIES, GamerHQDiscordAdapter
from .skill_host import (
    CapabilityPermissions,
    GamerHQSkillAudit,
    GamerHQSkillStateStore,
    GamerHQSkillStorage,
)
from .skill_scheduler import GamerHQSchedulerStore
from .skill_http import GamerHQExternalHttp
from .skill_secrets import GamerHQSkillSecrets
from .skill_resources import GamerHQManagedResources, event_voice_departure_identity
from .event_voice_observations import EventVoiceObservations
from database import db, tenants
from services.discord_permissions import DiscordPermissionPreflightError, installation_issues
import json


HOST_CAPABILITIES = frozenset({
    *DISCORD_HOST_CAPABILITIES,
    SkillCapability.SCHEDULER_JOBS.value,
    SkillCapability.STORAGE_SKILL.value,
    SkillCapability.STORAGE_ATOMIC.value,
    SkillCapability.DISCORD_RESOURCES_MANAGE.value,
    SkillCapability.EVENTS_EMIT.value,
    SkillCapability.EVENTS_SUBSCRIBE.value,
    SkillCapability.SKILL_API_CALL.value,
    SkillCapability.AUDIT_WRITE.value,
    SkillCapability.HTTP_EXTERNAL.value,
})
_MANAGEMENT_ACTOR = ContextVar("skill_management_actor", default=None)
_MANAGEMENT_AUTHORITY = ContextVar("skill_management_authority", default=None)


@dataclass(frozen=True, slots=True)
class GuildSkillStatus:
    skill_id: str
    name: str
    version: str
    description: str
    enabled: bool
    running: bool
    health: str
    health_detail: str
    required_capabilities: tuple[str, ...]
    missing_capabilities: tuple[str, ...]
    installed: bool = True
    configured: bool = True
    source_kind: str = "built-in"
    source_distribution: str | None = None
    management_available: bool = False
    management_schema_available: bool = False


class GamerHQSkillRuntime:
    """Owns one process-local Runtime and GamerHQ's host adapters."""

    def __init__(self, bot):
        self.bot = bot
        self.event_voice_observations = EventVoiceObservations(
            ready=lambda: (self.bot.is_ready() is True and self.bot.intents.voice_states is True
                           and self.bot.get_cog("EventManager") is not None))
        self.registry = SkillRegistry()
        self.state = GamerHQSkillStateStore()
        self.scheduler_store = GamerHQSchedulerStore()
        self.events = EventBus(self.registry, availability=self.state.is_enabled)
        self.apis = SkillApiRouter(self.registry, availability=self.state.is_enabled)
        self.management = SkillManagementRouter(
            self.registry,
            availability=self.state.is_installed,
        )
        self.scheduler = SchedulerEngine(
            self.registry,
            self.scheduler_store,
            availability=self.state.is_enabled,
        )
        self.manager = SkillManager(
            self.registry,
            self.state,
            self.context,
            self.registration_context,
        )
        self.log = logging.getLogger("gamerhq.skills")
        self.host_capabilities = set(HOST_CAPABILITIES)
        if GAMERHQ_SKILL_SECRET_KEY:
            self.host_capabilities.add(SkillCapability.SKILL_SECURE_STORAGE.value)
        self._scheduler_stop = asyncio.Event()
        self._scheduler_task: asyncio.Task | None = None
        self._sources: dict[str, tuple[str, str | None]] = {}
        self._unavailable_external: dict[str, str] = {}

    def register(
        self,
        skill,
        *,
        source_kind: str = "built-in",
        source_distribution: str | None = None,
    ) -> None:
        if source_kind not in {"built-in", "external"}:
            raise ValueError("Skill source kind must be built-in or external.")
        self.registry.register(skill)
        self._sources[skill.manifest.id] = (source_kind, source_distribution)
        self.clear_external_unavailable(skill.manifest.id)

    def source(self, skill_id: str) -> tuple[str, str | None]:
        self.registry.get(skill_id)
        return self._sources.get(skill_id, ("built-in", None))

    def record_external_unavailable(self, skill_id: str) -> None:
        if self.registry.contains(skill_id):
            return
        self._unavailable_external[skill_id] = "package_unavailable"

    def clear_external_unavailable(self, skill_id: str) -> None:
        self._unavailable_external.pop(skill_id, None)

    def _unavailable_status(self, skill_id: str) -> GuildSkillStatus:
        return GuildSkillStatus(
            skill_id=skill_id,
            name=skill_id.replace("-", " ").title(),
            version="unknown",
            description="Configured external Skill package is unavailable.",
            installed=False,
            configured=False,
            enabled=False,
            running=False,
            health="UNAVAILABLE",
            health_detail="The configured external Skill package could not be loaded.",
            required_capabilities=(),
            missing_capabilities=(),
            source_kind="external",
            source_distribution=None,
            management_available=False,
            management_schema_available=False,
        )

    async def register_all(self) -> None:
        await self.manager.register_all()

    async def registration_context(self, skill_id: str) -> SkillRegistrationContext:
        self.registry.get(skill_id)
        return SkillRegistrationContext(
            skill_id=skill_id,
            scheduler=ScopedSchedulerRegistration(
                self.scheduler,
                skill_id=skill_id,
                context_factory=self.context,
            ),
            management=ScopedSkillManagementRegistration(
                self.management,
                skill_id=skill_id,
                context_factory=self.context,
            ),
            skills=ScopedSkillApiRegistration(
                self.apis,
                skill_id=skill_id,
                context_factory=self.context,
            ),
            logger=logging.getLogger(f"gamerhq.skill.{skill_id}"),
        )

    def _require_scope(self, guild_id: int):
        tenants.require_guild(guild_id)
        routes = getattr(self.bot, "guild_routes", None)
        if routes is not None:
            routes.require_runtime_scope(guild_id)

    def _guild(self, guild_id: int):
        self._require_scope(guild_id)
        guild = self.bot.get_guild(int(guild_id))
        if guild is None:
            raise ResourceNotFoundError("Guild is not available to the GamerHQ host.")
        return guild

    def permissions(self, skill_id: str) -> CapabilityPermissions:
        skill = self.registry.get(skill_id)
        return CapabilityPermissions(skill.manifest.permissions, available=self.host_capabilities)

    async def context(self, guild_id: int, skill_id: str) -> SkillContext:
        guild = self._guild(guild_id)
        permissions = self.permissions(skill_id)
        permissions.require_all_declared()
        policy_raw = db.get_setting(f"skill_resources:{guild.id}:{skill_id}") if permissions.allows("discord.resources.manage") else None
        policy = json.loads(policy_raw) if policy_raw else {}
        from .management_actor_authority import ManagementActorAuthority
        invocation = _MANAGEMENT_AUTHORITY.get()
        authority = None
        if invocation is not None and invocation.matches(guild.id, skill_id, _MANAGEMENT_ACTOR.get()):
            authority = ManagementActorAuthority(guild, invocation)
        exposed = {api.id for api in self.registry.get(skill_id).manifest.management_apis.exposes}
        on_demand_voice = skill_id == "event-manager" and bool(exposed & {
            "event-manager.voice-join.v1", "event-manager.event-voice-join.v1"})
        direct_invites = skill_id == "event-manager" and {
            "event-manager.invite-notification-claim.v1", "event-manager.invite-notification-result.v1"
        } <= exposed
        def explicit_voice_join():
            return (invocation is not None
                    and invocation.matches(guild.id, skill_id, _MANAGEMENT_ACTOR.get())
                    and invocation.contract_id in ("event-manager.voice-join.v1", "event-manager.event-voice-join.v1"))
        return SkillContext(
            guild_id=guild.id,
            skill_id=skill_id,
            discord=GamerHQDiscordAdapter(
                guild=guild,
                skill_id=skill_id,
                permissions=permissions,
            ),
            events=ScopedEventBus(
                self.events,
                guild_id=guild.id,
                skill_id=skill_id,
            ),
            scheduler=ScopedScheduler(
                self.scheduler,
                guild_id=guild.id,
                skill_id=skill_id,
            ),
            storage=GamerHQSkillStorage(
                guild_id=guild.id,
                skill_id=skill_id,
                permissions=permissions,
            ),
            secrets=GamerHQSkillSecrets(
                guild_id=guild.id,
                skill_id=skill_id,
                permissions=permissions,
                encryption_key=GAMERHQ_SKILL_SECRET_KEY,
            ),
            http=GamerHQExternalHttp(
                permissions=permissions,
            ),
            audit=GamerHQSkillAudit(
                guild=guild,
                skill_id=skill_id,
                permissions=permissions,
            ),
            permissions=permissions,
            skills=ScopedSkillApi(
                self.apis,
                guild_id=guild.id,
                skill_id=skill_id,
            ),
            logger=logging.getLogger(f"gamerhq.skill.{skill_id}"),
            resources=GamerHQManagedResources(guild=guild, skill_id=skill_id, permissions=permissions, policy=policy,
                user_lookup=getattr(self.bot, "fetch_user", None), voice_on_demand=on_demand_voice,
                voice_join_authorized=explicit_voice_join, voice_observations=self.event_voice_observations,
                direct_invites_enabled=direct_invites,
                voice_join_actor=_MANAGEMENT_ACTOR.get() if explicit_voice_join() else None,
                voice_departure=invocation.voice_departure if (
                    invocation is not None and invocation.active and invocation.actor_id is None
                    and invocation.guild_id == guild_id and invocation.skill_id == skill_id
                    and invocation.contract_id == "event-manager.event-voice-retire.v1") else None),
            actor_id=_MANAGEMENT_ACTOR.get(),
            management_authority=authority,
        )

    def management_ui_schema(self, skill_id: str):
        """Return only the portable declarative UI contract for one registered Skill."""
        skill = self.registry.get(skill_id)
        return skill.manifest.management_ui

    def _configuration_mutation_contracts(self, skill_id: str) -> frozenset[str]:
        skill = self.registry.get(skill_id)
        schema = skill.manifest.management_ui
        if schema is None:
            return frozenset()

        contracts = {schema.write_contract}
        for section in schema.sections:
            for field in section.fields:
                collection = field.collection
                if collection is None:
                    continue
                operations = collection.operations
                for contract_id in (
                    operations.create_contract,
                    operations.update_contract,
                    operations.set_active_contract,
                    operations.delete_contract,
                ):
                    if contract_id:
                        contracts.add(contract_id)
        return frozenset(contracts)

    async def list_message_channels(self, *, guild_id: int, skill_id: str, actor_id: int):
        """Host management discovery; not a new portable Skill capability."""
        from services.skill_channels import message_channels
        guild = self._guild(guild_id)
        permissions = self.permissions(skill_id)
        permissions.require(SkillCapability.DISCORD_CHANNELS_READ.value)
        permissions.require(SkillCapability.DISCORD_MESSAGES_SEND.value)
        if not await self.state.is_installed(guild_id=guild_id, skill_id=skill_id) or not await self.state.is_enabled(guild_id=guild_id, skill_id=skill_id):
            raise SkillManagementError("Target Skill is not enabled for this guild.")
        return await message_channels(guild, actor_id=actor_id)

    async def retire_departed_event_voice(self, guild, channel):
        """Trusted gateway continuation; old Skill packages retain scheduler cleanup."""
        skill_id = "event-manager"
        self._require_scope(guild.id)
        if not self.registry.contains(skill_id):
            return
        exposed = self.registry.get(skill_id).manifest.management_apis.exposes
        if not any(api.id == "event-manager.event-voice-retire.v1" for api in exposed):
            return
        identity = event_voice_departure_identity(channel, guild_id=guild.id)
        if identity is not None:
            await self.call_management(guild_id=guild.id, skill_id=skill_id,
                contract_id="event-manager.event-voice-retire.v1",
                payload={"eventId": identity[0], "channelId": str(channel.id)})

    async def call_management(
        self,
        *,
        guild_id: int,
        skill_id: str,
        contract_id: str,
        payload,
        actor_id=None,
    ):
        self._require_scope(guild_id)
        departure = None
        if skill_id == "event-manager" and contract_id == "event-manager.event-voice-retire.v1":
            from collections.abc import Mapping
            if (actor_id is not None or not isinstance(payload, Mapping)
                    or set(payload) != {"eventId", "channelId"}
                    or not isinstance(payload["channelId"], str)
                    or not payload["channelId"].isascii() or not payload["channelId"].isdecimal()
                    or not 1 <= len(payload["channelId"]) <= 20):
                raise PermissionError("Event voice retirement requires trusted Host departure evidence.")
            guild = self._guild(guild_id)
            channel_id = int(payload["channelId"])
            if not 0 < channel_id < 2**64 or str(channel_id) != payload["channelId"]:
                raise PermissionError("Invalid voice identity.")
            channel = guild.get_channel(channel_id)
            identity = event_voice_departure_identity(channel, guild_id=guild_id)
            if (identity is None or identity[0] != payload["eventId"]
                    or not self.event_voice_observations.departure_ready(
                        guild, channel, grace_until=identity[1], now=time.time())):
                return {"retired": False}
            departure = (identity[0], channel_id)
        if skill_id == "event-manager" and contract_id in (
                "event-manager.cleanup-list.v1", "event-manager.cleanup-preview.v1", "event-manager.cleanup.v1"):
            if type(actor_id) is not int or not 0 < actor_id < 2**64:
                raise PermissionError("Deleted event cleanup requires a trusted server administrator.")
            member = await self._guild(guild_id).fetch_member(actor_id)
            if member.id != actor_id or member.guild.id != guild_id or not (
                    member.guild_permissions.administrator or member.guild_permissions.manage_guild):
                raise PermissionError("Only server administrators can review deleted event cleanup.")
        if skill_id == "event-manager" and contract_id not in ("event-manager.migrate-plan.v1", "event-manager.list.v1", "event-manager.get.v1", "event-manager.history.v1"):
            self._require_event_authority(guild_id)
        if actor_id is not None and (type(actor_id) is not int or not 0 < actor_id < 2**64):
            raise ValueError("Invalid trusted management actor identity.")
        # Runtime API 1's discord_channel field does not express a send
        # requirement. Bind the existing Recurring Posts write contracts to
        # the reusable Host destination check, without changing the SDK.
        if skill_id == "recurring-posts" and contract_id in (
            "recurring-posts.validate.v1", "recurring-posts.create.v1", "recurring-posts.update.v1",
        ):
            from services.skill_channels import require_message_channel
            from skill_runtime.contracts.errors import HostPermissionDeniedError, TransientHostError
            permissions = self.permissions(skill_id)
            permissions.require(SkillCapability.DISCORD_CHANNELS_READ.value)
            permissions.require(SkillCapability.DISCORD_MESSAGES_SEND.value)
            if not await self.state.is_installed(guild_id=guild_id, skill_id=skill_id) or not await self.state.is_enabled(guild_id=guild_id, skill_id=skill_id):
                raise SkillManagementError("Target Skill is not enabled for this guild.")
            try:
                channel_id = int(payload["channelId"])
                if channel_id <= 0:
                    raise ValueError("Invalid channel.")
                await require_message_channel(self._guild(guild_id), channel_id=channel_id, actor_id=actor_id)
            except (KeyError, TypeError, ValueError):
                raise SkillManagementError("Choose a valid destination channel.") from None
            except (HostPermissionDeniedError, ResourceNotFoundError, TransientHostError) as exc:
                raise SkillManagementError(str(exc)) from exc
        from .management_actor_authority import ManagementInvocation
        if skill_id == "event-manager" and contract_id in (
                "event-manager.voice-join.v1", "event-manager.event-voice-join.v1", "event-manager.invite-notification-claim.v1",
                "event-manager.invite-notification-result.v1"):
            if type(actor_id) is not int or not 0 < actor_id < 2**64:
                raise PermissionError("Current human guild membership required.")
            member = await self._guild(guild_id).fetch_member(actor_id)
            if member.id != actor_id or member.guild.id != guild_id or member.bot:
                raise PermissionError("Current human guild membership required.")
        invocation = ManagementInvocation(guild_id, skill_id, actor_id, contract_id=contract_id,
                                          voice_departure=departure)
        authority_token = _MANAGEMENT_AUTHORITY.set(invocation)
        token = _MANAGEMENT_ACTOR.set(actor_id)
        try:
            if skill_id == "event-manager" and contract_id == "event-manager.update.v1":
                from services import public_event_cards
                async with public_event_cards.guild_lock(guild_id):
                    await public_event_cards.before_private_update(self, guild_id, payload)
                    result = await self.management.call(guild_id=guild_id, skill_id=skill_id, contract_id=contract_id, payload=payload)
            elif skill_id == "progression" and contract_id == "progression.update-config.v1":
                from collections.abc import Mapping
                from services import progression_team_role_guard as guard
                async with guard.guild_lock(guild_id):
                    config = payload.get("config") if isinstance(payload, Mapping) else None
                    if isinstance(config, Mapping) and "rewards" in config:
                        guard.require_no_team_rewards(self._guild(guild_id), config)
                    result = await self.management.call(guild_id=guild_id, skill_id=skill_id, contract_id=contract_id, payload=payload)
            else:
                result = await self.management.call(guild_id=guild_id, skill_id=skill_id, contract_id=contract_id, payload=payload)
        finally:
            invocation.active = False
            _MANAGEMENT_AUTHORITY.reset(authority_token)
            _MANAGEMENT_ACTOR.reset(token)
        if contract_id in self._configuration_mutation_contracts(skill_id):
            skill = self.registry.get(skill_id)
            await self.state.set_configured(
                guild_id=guild_id,
                skill_id=skill_id,
                configured=True,
                version=skill.manifest.version,
            )
        return result

    async def install_skill(self, *, guild_id: int, skill_id: str) -> bool:
        self._require_scope(guild_id)
        skill = self.registry.get(skill_id)
        changed = await self.state.install(
            guild_id=guild_id,
            skill_id=skill_id,
            version=skill.manifest.version,
        )
        if skill_id == "event-manager":
            from .event_cutover import claim_empty_tenant
            claim_empty_tenant(guild_id)
        return changed

    async def enable_skill(self, *, guild_id: int, skill_id: str) -> bool:
        self._require_scope(guild_id)
        issue = await self.discord_permission_issue(guild_id, self.registry.get(skill_id).manifest)
        if issue:
            raise DiscordPermissionPreflightError(issue)
        if skill_id == "event-manager":
            self._require_event_authority(guild_id)
        # Context creation validates every required capability before lifecycle
        # code or persistent enabled state is touched.
        await self.context(guild_id, skill_id)
        changed = await self.manager.enable(guild_id=guild_id, skill_id=skill_id)
        try:
            await self.manager.start(guild_id=guild_id, skill_id=skill_id)
        except Exception:
            if changed:
                await self.manager.disable(guild_id=guild_id, skill_id=skill_id)
            raise
        return changed

    async def discord_permission_issue(self, guild_id, manifest):
        required = getattr(manifest, "discord_guild_permissions", ())
        return await installation_issues(self._guild(guild_id), required) if required else ""

    def _require_event_authority(self, guild_id):
        from .event_cutover import claim_empty_tenant
        if not claim_empty_tenant(guild_id):
            raise ValueError("Legacy Event Manager data requires verified migration and authority cutover first.")

    async def disable_skill(self, *, guild_id: int, skill_id: str) -> bool:
        self._require_scope(guild_id)
        changed = await self.manager.disable(guild_id=guild_id, skill_id=skill_id)
        await self.events.unsubscribe_skill(guild_id=guild_id, skill_id=skill_id)
        return changed

    async def restore_guild(self, *, guild_id: int) -> tuple[str, ...]:
        self._require_scope(guild_id)
        started: list[str] = []
        for skill_id in await self.state.enabled_skill_ids(guild_id=guild_id):
            if not self.registry.contains(skill_id):
                self.log.warning(
                    "Persisted Skill is not registered guild=%s skill=%s",
                    guild_id,
                    skill_id,
                )
                continue
            try:
                issue = await self.discord_permission_issue(guild_id, self.registry.get(skill_id).manifest)
                if issue:
                    self.log.warning("Skill restore blocked by Discord permission preflight guild=%s skill=%s: %s",
                                     guild_id, skill_id, issue)
                    continue
                if await self.manager.start(guild_id=guild_id, skill_id=skill_id):
                    started.append(skill_id)
            except Exception:
                self.log.exception(
                    "Skill restore failed guild=%s skill=%s",
                    guild_id,
                    skill_id,
                )
        return tuple(started)

    async def start_scheduler(self, *, poll_seconds: float = 15.0) -> bool:
        await self.register_all()
        if self._scheduler_task and not self._scheduler_task.done():
            return False
        self._scheduler_stop = asyncio.Event()
        routes = getattr(self.bot, "guild_routes", None)
        work = (routes.serve_scheduler(self, self._scheduler_stop, poll_seconds) if routes is not None else
                self.scheduler.serve(self._scheduler_stop, poll_seconds=poll_seconds))
        self._scheduler_task = asyncio.create_task(
            work,
            name="gamerhq-skill-scheduler",
        )
        return True

    async def stop_scheduler(self) -> bool:
        task = self._scheduler_task
        if task is None:
            return False
        self._scheduler_stop.set()
        try:
            await task
        finally:
            self._scheduler_task = None
        return True

    async def close(self) -> None:
        await self.stop_scheduler()
        routes = getattr(self.bot, "guild_routes", None)
        guild_ids = (sorted(routes.allowed) if routes is not None else
                     [guild.id for guild in getattr(self.bot, "guilds", ())])
        for guild_id in guild_ids:
            try:
                if routes is None:
                    await self.manager.stop_guild(guild_id=guild_id)
                else:
                    with routes.scope(guild_id):
                        await self.manager.stop_guild(guild_id=guild_id)
            except Exception:
                self.log.exception("Skill shutdown failed guild=%s", guild_id)

    async def status(self, *, guild_id: int, skill_id: str) -> GuildSkillStatus:
        self._require_scope(guild_id)
        if not self.registry.contains(skill_id) and skill_id in self._unavailable_external:
            return self._unavailable_status(skill_id)
        skill = self.registry.get(skill_id)
        permissions = self.permissions(skill_id)
        missing = permissions.missing_declared()
        installed = await self.state.is_installed(guild_id=guild_id, skill_id=skill_id)
        configured = await self.state.is_configured(guild_id=guild_id, skill_id=skill_id)
        enabled = await self.state.is_enabled(guild_id=guild_id, skill_id=skill_id)
        running = self.manager.is_running(guild_id=guild_id, skill_id=skill_id)
        discord_issue = await self.discord_permission_issue(guild_id, skill.manifest) if installed else ""

        if not installed:
            health = "NOT_INSTALLED"
            detail = "Skill package is available in the host but has not been added to this guild."
        elif missing:
            health = "UNAVAILABLE"
            detail = "Required host capabilities are unavailable."
        elif discord_issue:
            health = "UNAVAILABLE"
            detail = discord_issue
        elif not enabled:
            health = "DISABLED"
            detail = "Skill is disabled for this guild."
        else:
            try:
                report = await self.manager.health(guild_id=guild_id, skill_id=skill_id)
            except CapabilityUnavailableError:
                health = "UNAVAILABLE"
                detail = "Required host capabilities are unavailable."
            except Exception:
                health = "ERROR"
                detail = "Skill health check failed."
            else:
                health = report.state
                detail = report.detail

        source_kind, source_distribution = self.source(skill_id)
        return GuildSkillStatus(
            skill_id=skill.manifest.id,
            name=skill.manifest.name,
            version=skill.manifest.version,
            description=skill.manifest.description,
            installed=installed,
            configured=configured,
            enabled=enabled,
            running=running,
            health=health,
            health_detail=detail,
            required_capabilities=tuple(skill.manifest.permissions),
            missing_capabilities=missing,
            source_kind=source_kind,
            source_distribution=source_distribution,
            management_available=bool(skill.manifest.management_apis.exposes),
            management_schema_available=skill.manifest.management_ui is not None,
        )

    async def statuses(self, *, guild_id: int) -> tuple[GuildSkillStatus, ...]:
        result = []
        for skill in self.registry.all():
            result.append(await self.status(guild_id=guild_id, skill_id=skill.manifest.id))
        for skill_id in sorted(self._unavailable_external):
            if not self.registry.contains(skill_id):
                result.append(self._unavailable_status(skill_id))
        return tuple(sorted(result, key=lambda item: item.skill_id))
