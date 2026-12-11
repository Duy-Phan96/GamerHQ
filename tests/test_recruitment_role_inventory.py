"""Offline regression for the Production recruitment role inventory (#496)."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, PropertyMock, patch

import discord
import pytest

from services import team_recruitment_roles as roles
from tests.test_serverhome_setup_inventory import fixture


@pytest.mark.parametrize("kind", [roles.MOD, roles.EVENT, roles.COMMENTATOR])
def test_role_validation_real_guild_serverhome_and_fail_closed(kind):
    async def check():
        guild, raw = fixture()
        def role(ident, position, **flags):
            return discord.Role(
                guild=guild, state=guild._state,
                data={"id": str(ident), "name": "synthetic-role",
                      "permissions": str(discord.Permissions(**flags).value),
                      "position": position, "managed": False, "hoist": False,
                      "mentionable": False, "color": 0})
        everyone = role(guild.id, 0, view_channel=True)
        team = role(112, 1, **({"manage_messages": True} if kind == roles.MOD else {}))
        host_role = role(113, 10, manage_roles=True)
        host = SimpleNamespace(id=10, guild=guild, top_role=host_role,
                               guild_permissions=discord.Permissions(manage_roles=True))
        settings = {}
        with (
            patch.object(discord.Guild, "me", new_callable=PropertyMock, return_value=host),
            patch.object(discord.Guild, "default_role", new_callable=PropertyMock, return_value=everyone),
            patch.object(discord.Guild, "fetch_roles", new_callable=AsyncMock,
                         return_value=[everyone, team, host_role]),
            patch.object(discord.Guild, "fetch_member", new_callable=AsyncMock, return_value=host),
            patch.object(type(guild._state.http), "get_all_guild_channels", new_callable=AsyncMock) as rest,
            patch.object(roles.tenants, "require_guild"),
            patch.object(roles.db, "get_setting", side_effect=settings.get),
            patch.object(roles.db, "get_managed_roles", return_value=[]),
            patch.object(roles.db, "get_all_games", return_value=[]),
        ):
            rest.return_value = raw
            with pytest.raises(discord.InvalidData):
                await guild.fetch_channels()
            selected, signature = await roles.inspect_role(guild, kind, team.id)
            assert selected is team
            assert signature == {"role_id": team.id, "permissions": team.permissions.value}
            assert list(guild.channels) == []

            # Unknown or unsafe opaque shape must not be silently skipped.
            for change in ({"type": 99}, {"parent_id": "222"},
                           {"permission_overwrites": [{"id": str(team.id)}]},
                           {"guild_id": "112"}):
                bad = deepcopy(raw)
                bad[-1].update(change)
                rest.return_value = bad
                with pytest.raises(ValueError):
                    await roles.inspect_role(guild, kind, team.id)
            rest.return_value = raw
            settings[f"managed_category:{guild.id}:staff"] = "333"
            with pytest.raises(ValueError, match="opaque"):
                await roles.inspect_role(guild, kind, team.id)
            settings.clear()

            # An unrelated channel ACL must still block the role.
            bad = deepcopy(raw)
            bad[1]["permission_overwrites"] = [
                {"id": str(team.id), "type": 0, "deny": "0",
                 "allow": str(discord.Permissions(manage_roles=True).value)}]
            rest.return_value = bad
            with pytest.raises(roles.ServerMessageError, match="unexpected"):
                await roles.inspect_role(guild, kind, team.id)

            # A fresh private parent can be absent in Gateway cache.
            bad = deepcopy(raw)
            view = str(discord.Permissions(view_channel=True).value)
            bad[0]["permission_overwrites"] = [
                {"id": str(guild.id), "type": 0, "allow": "0", "deny": view}]
            bad[1]["permission_overwrites"] = [
                {"id": str(team.id), "type": 0, "allow": view, "deny": "0"}]
            rest.return_value = bad
            with pytest.raises(roles.ServerMessageError, match="unrelated private"):
                await roles.inspect_role(guild, kind, team.id)
            settings[f"managed_category:{guild.id}:staff"] = "222"
            if kind == roles.MOD:
                await roles.inspect_role(guild, kind, team.id)
            else:
                with pytest.raises(roles.ServerMessageError, match="unrelated private"):
                    await roles.inspect_role(guild, kind, team.id)

            # Revalidation may not grant against an incomplete parent list.
            settings.clear()
            rest.return_value = bad[1:]
            with pytest.raises(roles.ServerMessageError, match="parent inventory"):
                await roles.inspect_role(guild, kind, team.id)
    asyncio.run(check())
