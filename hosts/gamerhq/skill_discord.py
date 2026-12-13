"""Discord.py adapter for portable Skill Runtime Discord capabilities.

The adapter is scoped to one guild + Skill identity. Portable Skill code never
receives a Discord client, Guild, Channel or Message object through this API.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import discord

from database import tenants
from skill_runtime.contracts.capabilities import SkillCapability
from skill_runtime.contracts.context import DiscordChannelInfo, DiscordMemberInfo
from skill_runtime.contracts.errors import (
    CapabilityUnavailableError,
    HostPermissionDeniedError,
    InvalidHostOperationError,
    ResourceNotFoundError,
    TransientHostError,
)

from .skill_host import CapabilityPermissions, _valid_identity


DISCORD_HOST_CAPABILITIES = frozenset({
    SkillCapability.DISCORD_CHANNELS_READ.value,
    SkillCapability.DISCORD_MEMBERS_READ.value,
    SkillCapability.DISCORD_MESSAGES_SEND.value,
    SkillCapability.DISCORD_EMBEDS_SEND.value,
    SkillCapability.DISCORD_ROLES_MANAGE.value,
})


def _channel_kind(channel: object) -> str:
    if isinstance(channel, discord.TextChannel):
        return "text"
    if isinstance(channel, discord.Thread):
        return "thread"
    if isinstance(channel, discord.ForumChannel):
        return "forum"
    if isinstance(channel, discord.VoiceChannel):
        return "voice"
    if isinstance(channel, discord.StageChannel):
        return "stage"
    return "unknown"


def _translate_discord_error(exc: BaseException) -> BaseException:
    if isinstance(exc, discord.Forbidden):
        return HostPermissionDeniedError("Discord denied this Skill operation.")
    if isinstance(exc, discord.NotFound):
        return ResourceNotFoundError("The Discord resource is no longer available.")
    if isinstance(exc, discord.HTTPException):
        status = int(getattr(exc, "status", 0) or 0)
        if status == 429 or status >= 500:
            return TransientHostError("Discord is temporarily unavailable.")
        return InvalidHostOperationError("Discord rejected this Skill operation.")
    return TransientHostError("Discord operation failed.")


class GamerHQDiscordAdapter:
    """Narrow Discord capability adapter bound to exactly one guild + Skill."""

    def __init__(
        self,
        *,
        guild: discord.Guild,
        skill_id: str,
        permissions: CapabilityPermissions,
    ):
        _valid_identity(guild.id, skill_id)
        self.guild = guild
        self.guild_id = guild.id
        self.skill_id = skill_id
        self.permissions = permissions

    async def get_member(self, *, member_id: int) -> DiscordMemberInfo:
        tenants.require_guild(self.guild_id)
        self.permissions.require(SkillCapability.DISCORD_MEMBERS_READ.value)
        if int(member_id) <= 0:
            raise InvalidHostOperationError("member_id must be positive.")
        member = self.guild.get_member(int(member_id))
        if member is None:
            try:
                member = await self.guild.fetch_member(int(member_id))
            except (discord.Forbidden, discord.NotFound, discord.HTTPException) as exc:
                translated = _translate_discord_error(exc)
                if isinstance(translated, TransientHostError):
                    raise translated from exc
                raise ResourceNotFoundError("Discord member was not found in this guild.") from exc
        if int(getattr(getattr(member, "guild", None), "id", 0)) != self.guild_id:
            raise ResourceNotFoundError("Discord member was not found in this guild.")
        joined_at = getattr(member, "joined_at", None)
        return DiscordMemberInfo(
            id=int(member.id),
            display_name=str(getattr(member, "display_name", getattr(member, "name", "")))[:100],
            role_ids=tuple(sorted(int(role.id) for role in getattr(member, "roles", ()) if not role.is_default())),
            joined_at=joined_at.isoformat() if joined_at is not None else None,
            is_bot=bool(getattr(member, "bot", False)),
        )

    def _reward_role(self, role_id: int):
        tenants.require_guild(self.guild_id)
        self.permissions.require(SkillCapability.DISCORD_ROLES_MANAGE.value)
        if int(role_id) <= 0:
            raise InvalidHostOperationError("role_id must be positive.")
        role = self.guild.get_role(int(role_id))
        me = getattr(self.guild, "me", None)
        if role is None:
            raise ResourceNotFoundError("Discord role was not found in this guild.")
        if role.is_default() or role.managed:
            raise InvalidHostOperationError("Managed/default roles cannot be Skill rewards.")
        # Reward roles are cosmetic/access markers only. Never allow a Skill to
        # grant Discord permission-bearing roles.
        if int(getattr(role.permissions, "value", 0)) != 0:
            raise InvalidHostOperationError("Permission-bearing roles cannot be Skill rewards.")
        if me is None or not me.guild_permissions.manage_roles or not (role < me.top_role):
            raise HostPermissionDeniedError("GamerHQ cannot safely manage this reward role.")
        if self.skill_id == "progression":
            from services.progression_role_policy import require_unreserved_role
            try:
                require_unreserved_role(self.guild, role)
            except ValueError as exc:
                raise InvalidHostOperationError(str(exc)) from exc
        return role

    def _reserve_progression_role_effect(self, member, role):
        if self.skill_id != "progression":
            return
        if getattr(getattr(member, "guild", None), "id", None) != self.guild_id:
            raise ResourceNotFoundError("Discord member was not found in this guild.")
        from services import progression_team_role_guard as guard
        try:
            guard.reserve_reward_role(self.guild, role.id)
        except (ValueError, TypeError, KeyError) as exc:
            raise InvalidHostOperationError("Progression role effect conflicts with reviewed team roles.") from exc

    async def grant_role(self, *, member_id: int, role_id: int) -> bool:
        role = self._reward_role(role_id)
        member = self.guild.get_member(int(member_id))
        if member is None:
            try:
                member = await self.guild.fetch_member(int(member_id))
            except (discord.Forbidden, discord.NotFound, discord.HTTPException) as exc:
                raise _translate_discord_error(exc) from exc
        if self.skill_id == "progression" and (
                getattr(member, "bot", False) or getattr(getattr(member, "guild", None), "id", None) != self.guild_id):
            raise InvalidHostOperationError("Progression rewards require a current human member.")
        if self.skill_id == "progression" and self.permissions.allows(SkillCapability.STORAGE_ATOMIC.value):
            # Candidate level-role effects must remain cosmetic at the point
            # of grant. The public grant_role contract carries no grant purpose;
            # fail closed for access-bearing roles until a purpose-bound public
            # contract exists. Old 0.2.0 behavior remains compatible.
            from services.progression_role_policy import require_no_channel_grants
            role = self._reward_role(role_id)
            try:
                require_no_channel_grants(self.guild, role)
            except ValueError as exc:
                raise InvalidHostOperationError(str(exc)) from exc
        self._reserve_progression_role_effect(member, role)
        if role in member.roles:
            return False
        try:
            await member.add_roles(role, reason=f"Skill reward: {self.skill_id}")
        except (discord.Forbidden, discord.NotFound, discord.HTTPException) as exc:
            raise _translate_discord_error(exc) from exc
        return True

    async def remove_role(self, *, member_id: int, role_id: int) -> bool:
        role = self._reward_role(role_id)
        member = self.guild.get_member(int(member_id))
        if member is None:
            try:
                member = await self.guild.fetch_member(int(member_id))
            except (discord.Forbidden, discord.NotFound, discord.HTTPException) as exc:
                raise _translate_discord_error(exc) from exc
        self._reserve_progression_role_effect(member, role)
        if role not in member.roles:
            return False
        try:
            await member.remove_roles(role, reason=f"Skill reward revoke: {self.skill_id}")
        except (discord.Forbidden, discord.NotFound, discord.HTTPException) as exc:
            raise _translate_discord_error(exc) from exc
        return True

    async def _channel(self, channel_id: int):
        tenants.require_guild(self.guild_id)
        if int(channel_id) <= 0:
            raise InvalidHostOperationError("channel_id must be positive.")
        resolver = getattr(self.guild, "get_channel_or_thread", None)
        channel = resolver(int(channel_id)) if resolver else self.guild.get_channel(int(channel_id))
        if channel is None:
            try:
                channel = await self.guild.fetch_channel(int(channel_id))
            except (discord.NotFound, discord.Forbidden, discord.InvalidData, AttributeError) as exc:
                raise ResourceNotFoundError("Discord channel was not found in this guild.") from exc
            except discord.HTTPException as exc:
                raise _translate_discord_error(exc) from exc
        channel_guild = getattr(channel, "guild", None)
        if channel_guild is None or int(getattr(channel_guild, "id", 0)) != self.guild_id:
            raise ResourceNotFoundError("Discord channel was not found in this guild.")
        return channel

    async def get_channel(self, *, channel_id: int) -> DiscordChannelInfo:
        self.permissions.require(SkillCapability.DISCORD_CHANNELS_READ.value)
        from services.skill_channels import is_message_channel, require_readable_text_channel
        channel = await self._channel(channel_id)
        if is_message_channel(channel):
            channel = await require_readable_text_channel(self.guild, channel_id=int(channel_id))
        elif (self.guild.me is None or not callable(getattr(channel, "permissions_for", None))
              or not channel.permissions_for(self.guild.me).view_channel):
            raise HostPermissionDeniedError("Bot channel permission View Channel is missing.")
        return DiscordChannelInfo(
            id=int(channel.id),
            name=str(getattr(channel, "name", ""))[:100],
            kind=_channel_kind(channel),
        )

    @staticmethod
    def _embed(value: Mapping[str, Any] | None) -> discord.Embed | None:
        if value is None:
            return None
        try:
            return discord.Embed.from_dict(dict(value))
        except (TypeError, ValueError, KeyError) as exc:
            raise InvalidHostOperationError("Embed payload is invalid.") from exc

    @staticmethod
    def _allowed_mentions(value: Mapping[str, Any] | None) -> discord.AllowedMentions:
        if value is None:
            return discord.AllowedMentions.none()
        supported = {"everyone", "users", "roles", "replied_user"}
        unknown = set(value) - supported
        if unknown:
            raise InvalidHostOperationError("allowed_mentions contains unsupported fields.")
        try:
            return discord.AllowedMentions(**{key: value[key] for key in value})
        except (TypeError, ValueError) as exc:
            raise InvalidHostOperationError("allowed_mentions is invalid.") from exc

    @staticmethod
    def _link_view(value: tuple[Mapping[str, str], ...] | None) -> discord.ui.View | None:
        if value is None:
            return None
        if len(value) > 5:
            raise InvalidHostOperationError("A Discord message supports at most 5 link buttons.")
        view = discord.ui.View(timeout=None)
        for item in value:
            if not isinstance(item, Mapping):
                raise InvalidHostOperationError("Link button payload is invalid.")
            if set(item) != {"label", "url"}:
                raise InvalidHostOperationError("Link button payload must contain label and url.")
            label = str(item["label"]).strip()
            url = str(item["url"]).strip()
            parsed = urlsplit(url)
            if not label or len(label) > 80:
                raise InvalidHostOperationError("Link button label must be 1-80 characters.")
            if parsed.scheme.lower() != "https" or not parsed.hostname:
                raise InvalidHostOperationError("Link button URL must use HTTPS.")
            view.add_item(
                discord.ui.Button(
                    style=discord.ButtonStyle.link,
                    label=label,
                    url=url,
                )
            )
        return view

    async def send_message(
        self,
        *,
        channel_id: int,
        content: str | None = None,
        embed: Mapping[str, Any] | None = None,
        allowed_mentions: Mapping[str, Any] | None = None,
        link_buttons: tuple[Mapping[str, str], ...] | None = None,
    ) -> int:
        self.permissions.require(SkillCapability.DISCORD_MESSAGES_SEND.value)
        if embed is not None:
            self.permissions.require(SkillCapability.DISCORD_EMBEDS_SEND.value)
        if content is None and embed is None:
            raise InvalidHostOperationError("A message needs content or an embed.")
        if content is not None and len(content) > 2000:
            raise InvalidHostOperationError("Message content exceeds Discord's limit.")

        from services.skill_channels import is_message_channel, require_message_channel
        channel = await self._channel(channel_id)
        if is_message_channel(channel):
            channel = await require_message_channel(self.guild, channel_id=int(channel_id), embed=embed is not None)
        if not hasattr(channel, "send"):
            raise InvalidHostOperationError("This Discord channel cannot receive messages.")
        try:
            message = await channel.send(
                content=content,
                embed=self._embed(embed),
                allowed_mentions=self._allowed_mentions(allowed_mentions),
                view=self._link_view(link_buttons),
            )
        except (discord.Forbidden, discord.NotFound, discord.HTTPException) as exc:
            raise _translate_discord_error(exc) from exc
        except InvalidHostOperationError:
            raise
        except (TypeError, ValueError) as exc:
            raise InvalidHostOperationError("Discord message payload is invalid.") from exc
        return int(message.id)

    async def edit_own_message(
        self,
        *,
        channel_id: int,
        message_id: int,
        content: str | None = None,
        embed: Mapping[str, Any] | None = None,
    ) -> None:
        raise CapabilityUnavailableError(
            "Editing Skill-owned Discord messages is not provided by this host version."
        )

    async def delete_own_message(self, *, channel_id: int, message_id: int) -> None:
        raise CapabilityUnavailableError(
            "Deleting Skill-owned Discord messages is not provided by this host version."
        )
