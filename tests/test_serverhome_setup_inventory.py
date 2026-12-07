"""Offline regression: exact opaque ServerHome shape, no Discord requests."""
from copy import deepcopy
import discord
import pytest
from services.channel_inventory import project
from services.server_operations import GuildSnapshot


def fixture():
    state = discord.Client(intents=discord.Intents.none())._connection
    guild = discord.Guild(data={
        "id": "111", "name": "synthetic", "owner_id": "999", "roles": [],
        "channels": [], "members": [], "emojis": [], "features": [],
    }, state=state)
    return guild, [
        {"id": "222", "type": 4, "name": "events", "position": 0, "permission_overwrites": []},
        {"id": "223", "type": 0, "name": "create-event", "position": 0,
         "parent_id": "222", "permission_overwrites": []},
        {"id": "333", "type": 20, "parent_id": None, "permission_overwrites": []},
    ]


def test_serverhome_is_counted_but_not_a_managed_model():
    guild, raw = fixture()
    inventory = project(guild, raw)
    assert inventory.total_count == 3
    assert inventory.opaque_ids == {333}
    assert [channel.id for channel in inventory] == [222, 223]
    assert isinstance(inventory[0], discord.CategoryChannel)
    assert isinstance(inventory[1], discord.TextChannel)
    snapshot = GuildSnapshot(guild, inventory, [])
    assert snapshot.opaque_channel_ids == {333}
    assert snapshot.get_channel(333) is None
    with pytest.raises(ValueError, match="opaque"):
        inventory.verify_bindings("333")


@pytest.mark.parametrize("change", ["duplicate", "unknown", "parent", "overwrite", "child", "cross_guild", "second"])
def test_other_inventory_shapes_fail_closed(change):
    guild, raw = fixture()
    raw = deepcopy(raw)
    if change == "duplicate":
        raw[1]["id"] = "222"
    elif change == "unknown":
        raw[2]["type"] = 99
    elif change == "parent":
        raw[2]["parent_id"] = "222"
    elif change == "overwrite":
        raw[2]["permission_overwrites"] = [{"id": "111"}]
    elif change == "child":
        raw[1]["parent_id"] = "333"
    elif change == "cross_guild":
        raw[2]["guild_id"] = "112"
    elif change == "second":
        raw.append({"id": "334", "type": 20})
    with pytest.raises(ValueError):
        project(guild, raw)


def test_fetch_real_guild_uses_bounded_raw_inventory_without_gateway():
    import asyncio
    from unittest.mock import AsyncMock, patch
    from services.channel_inventory import fetch
    guild, raw = fixture()
    with patch.object(type(guild._state.http), "get_all_guild_channels", new_callable=AsyncMock) as rest:
        rest.return_value = raw
        result = asyncio.run(fetch(guild))
        assert result.total_count == 3
        rest.assert_awaited_once_with(guild.id)
        assert list(guild.channels) == []
