from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Mapping, Protocol

import json

from .events import EventDeliveryReport, EventEnvelope


@dataclass(frozen=True, slots=True)
class DiscordMemberInfo:
    id: int
    display_name: str
    role_ids: tuple[int, ...]
    joined_at: str | None
    is_bot: bool


@dataclass(frozen=True, slots=True)
class DiscordChannelInfo:
    id: int
    name: str
    kind: str


class DiscordPort(Protocol):
    async def get_member(self, *, member_id: int) -> DiscordMemberInfo: ...
    async def get_channel(self, *, channel_id: int) -> DiscordChannelInfo: ...
    async def grant_role(self, *, member_id: int, role_id: int) -> bool: ...
    async def remove_role(self, *, member_id: int, role_id: int) -> bool: ...
    async def send_message(self, *, channel_id: int, content: str | None = None, embed: Mapping[str, Any] | None = None,
                           allowed_mentions: Mapping[str, Any] | None = None,
                           link_buttons: tuple[Mapping[str, str], ...] | None = None) -> int: ...
    async def edit_own_message(self, *, channel_id: int, message_id: int, content: str | None = None,
                               embed: Mapping[str, Any] | None = None) -> None: ...
    async def delete_own_message(self, *, channel_id: int, message_id: int) -> None: ...


class EventBusPort(Protocol):
    async def emit(self, event: EventEnvelope) -> EventDeliveryReport: ...
    async def subscribe(self, event_id: str, handler: Callable[[EventEnvelope], Awaitable[None]]) -> None: ...


@dataclass(frozen=True, slots=True)
class SchedulerJobStatus:
    key: str
    handler_id: str
    next_run_at: int
    last_run_at: int | None
    failure_count: int
    revision: int


class SchedulerPort(Protocol):
    async def upsert_job(
        self,
        *,
        key: str,
        handler_id: str,
        schedule: Mapping[str, Any],
        payload: Mapping[str, Any],
    ) -> None: ...
    async def remove_job(self, *, key: str) -> None: ...
    async def get_job(self, *, key: str) -> SchedulerJobStatus | None: ...


class SkillStoragePort(Protocol):
    async def get(self, key: str) -> Any | None: ...
    async def set(self, key: str, value: Any) -> None: ...
    async def delete(self, key: str) -> None: ...
    async def transact(self, *, checks: Mapping[str, Any | None], writes: Mapping[str, Any | None]) -> bool:
        """Atomically compare all keys and apply all writes in this namespace.

        None expects absence in checks and deletes in writes. A conflict writes
        nothing. Requires storage.atomic; no cross-guild or cross-Skill access.
        """
        ...
    async def compare_and_set(self, key: str, expected: Any | None, value: Any) -> bool:
        """Atomically replace a JSON value; None expects an absent key.

        Requires storage.atomic in addition to storage.skill. JSON null is not
        supported by this operation. Equality is structural JSON equality.
        """
        ...
    async def list_keys(self, *, prefix: str, after: str = "", limit: int = 100) -> tuple[str, ...]:
        """Return sorted namespace-local keys, exclusively after the cursor."""
        ...


@dataclass(frozen=True, slots=True)
class ExternalHttpResponse:
    status: int
    headers: Mapping[str, str]
    body: str

    def json(self) -> Any:
        return json.loads(self.body)


class ExternalHttpPort(Protocol):
    async def request(
        self,
        *,
        method: str,
        url: str,
        headers: Mapping[str, str] | None = None,
        query: Mapping[str, str | int | float | bool] | None = None,
        json_body: Any | None = None,
        timeout_seconds: float = 15.0,
    ) -> ExternalHttpResponse: ...


class SkillSecretStorePort(Protocol):
    async def get(self, key: str) -> str | None: ...
    async def set(self, key: str, value: str) -> None: ...
    async def delete(self, key: str) -> None: ...


class AuditPort(Protocol):
    async def write(self, *, action: str, target: str | None = None, metadata: Mapping[str, Any] | None = None) -> None: ...


class PermissionPort(Protocol):
    def allows(self, capability: str) -> bool: ...
    def require(self, capability: str) -> None: ...


class ManagementActorAuthorityPort(Protocol):
    """Optional Host policy for an authenticated management invocation.

    Decisions are current, guild-/Skill-/actor-bound and read-only. Unknown
    policies and unavailable authorization fail closed. This is not a Skill
    capability grant. A subject other than the caller requires a separate
    Host policy check; callers cannot select an authority identity.
    """
    async def allows(self, policy: str, *, subject_id: int | None = None) -> bool: ...


class SkillApiPort(Protocol):
    async def call(self, *, skill_id: str, contract_id: str, payload: Mapping[str, Any]) -> Mapping[str, Any]: ...


class SchedulerRegistrationPort(Protocol):
    def register_handler(
        self,
        handler_id: str,
        handler: Callable[["SkillContext", Any], Awaitable[None]],
    ) -> None: ...


class SkillManagementRegistrationPort(Protocol):
    def expose(
        self,
        contract_id: str,
        handler: Callable[["SkillContext", Mapping[str, Any]], Awaitable[Mapping[str, Any]]],
    ) -> None: ...


class SkillApiRegistrationPort(Protocol):
    def expose(
        self,
        contract_id: str,
        handler: Callable[["SkillContext", Mapping[str, Any]], Awaitable[Mapping[str, Any]]],
    ) -> None: ...


class SkillLogger(Protocol):
    def info(self, message: str, *args: object) -> None: ...
    def warning(self, message: str, *args: object) -> None: ...
    def error(self, message: str, *args: object) -> None: ...


class ManagedResourcePort(Protocol):
    async def ensure_area(self, *, key: str, name: str, visibility: str,
                          member_ids: tuple[int, ...], chat_enabled: bool, overview: str) -> Mapping[str, Any]: ...
    async def ensure_voice(self, *, key: str, name: str, member_ids: tuple[int, ...]) -> Mapping[str, Any]: ...
    async def retire_voice(self, *, key: str) -> bool:
        """Delete only an owned empty temporary voice channel; occupied returns False."""
        ...
    async def health(self) -> Mapping[str, Any]: ...


class ManagedAreaRetirementPort(ManagedResourcePort, Protocol):
    """Optional SDK 0.3.1 extension. Older managed-resource ports remain valid."""

    async def retire_area(self, *, key: str) -> bool:
        """Retire only an authorized owned area; refuse ambiguous or protected resources.

        True means the area is absent; False means retirement is deferred.
        Implementations must be idempotent and preserve an ownership record.
        """
        ...


@dataclass(frozen=True, slots=True)
class SkillContext:
    """Only supported boundary through which a portable Skill reaches its host."""

    guild_id: int
    skill_id: str
    discord: DiscordPort
    events: EventBusPort
    scheduler: SchedulerPort
    storage: SkillStoragePort
    secrets: SkillSecretStorePort
    http: ExternalHttpPort
    audit: AuditPort
    permissions: PermissionPort
    skills: SkillApiPort
    logger: SkillLogger
    resources: ManagedResourcePort | None = None
    actor_id: int | None = None
    management_authority: ManagementActorAuthorityPort | None = None

    def __post_init__(self) -> None:
        if self.guild_id <= 0:
            raise ValueError("guild_id must be positive.")
        if not self.skill_id:
            raise ValueError("skill_id is required.")


@dataclass(frozen=True, slots=True)
class SkillRegistrationContext:
    """Process-level binding surface used only during Skill registration."""

    skill_id: str
    scheduler: SchedulerRegistrationPort
    management: SkillManagementRegistrationPort
    skills: SkillApiRegistrationPort
    logger: SkillLogger

    def __post_init__(self) -> None:
        if not self.skill_id:
            raise ValueError("skill_id is required.")
