"""Event voice under Create Voice: seen by everyone, open only to players and staff."""
import asyncio
import copy
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from database import db
from hosts.gamerhq.skill_resources import event_voice_departure_identity, event_voice_identity
from services import event_voice_access as access
from test_skill_managed_resources import fixture  # noqa: F401 - shared pytest fixture

KEY = "voice:raid"


def store_event(visibility="public", status="active"):
    with db.connect() as conn:
        conn.execute("INSERT OR REPLACE INTO skill_storage(guild_id,skill_id,storage_key,value_json,updated_at) "
                     "VALUES(1,'event-manager','event.v2:raid',?,0)",
                     (json.dumps({"status": status, "config": {"visibility": visibility}}),))


@pytest.fixture
def area(fixture):  # noqa: F811
    guild, events = fixture.guild, fixture.guild.get_channel(10)
    voice = MagicMock(spec=discord.CategoryChannel)
    voice.id, voice.guild, voice.name = 20, guild, "🔊 VOICE CHANNELS"
    generator = MagicMock(spec=discord.VoiceChannel)
    generator.id, generator.guild, generator.category_id, generator.name = 21, guild, 20, "➕ Create Voice"
    generator.topic = None
    for resource in (voice, generator):
        resource.overwrites_for.side_effect = lambda target: discord.PermissionOverwrite()
    voice.permissions_for.return_value = discord.Permissions(view_channel=True, manage_channels=True)
    staff, player_role = MagicMock(spec=discord.Role), MagicMock(spec=discord.Role)
    for role, moderates in ((staff, True), (player_role, False)):
        role.managed, role.permissions = False, discord.Permissions(manage_messages=moderates)
        role.is_default.return_value = False
    guild.roles = [guild.default_role, staff, player_role]
    guild.default_role.is_default.return_value = True
    fixture.member.bot = False
    known = {10: events, 20: voice, 21: generator}
    guild.get_channel.side_effect = lambda ident: known.get(ident) or next(
        (c for c in fixture.channels if c.id == ident), None)
    order = []

    def create(name, *, category, overwrites, **kwargs):
        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id, channel.guild, channel.category_id, channel.name = 300 + len(fixture.channels), guild, category.id, name
        channel.members, channel.overrides = [], dict(overwrites)
        channel.overwrites_for.side_effect = lambda target: copy.copy(
            channel.overrides.get(target, discord.PermissionOverwrite()))
        channel.permissions_for.return_value = discord.Permissions(view_channel=True, connect=True)

        async def set_permissions(target, *, overwrite, **kw):
            order.append(target)
            if overwrite is None:
                channel.overrides.pop(target, None)
            else:
                channel.overrides[target] = copy.copy(overwrite)
        channel.set_permissions = AsyncMock(side_effect=set_permissions)
        channel.edit = AsyncMock()
        fixture.channels.append(channel)
        return channel
    guild.create_voice_channel = AsyncMock(side_effect=create)
    db.set_setting("managed_category:1:voice-channels", "20")
    db.set_setting("managed_channel:1:create-voice", "21")
    db.set_setting("skill_resources:1:event-manager", '{"categoryId": 10}')
    adapter = fixture.adapter(voice_on_demand=True, voice_join_authorized=lambda: True, policy={"categoryId": 10})
    return SimpleNamespace(guild=guild, member=fixture.member, adapter=adapter, channels=fixture.channels, staff=staff,
                           player_role=player_role, voice=voice, generator=generator, order=order)


def ensure(area, members=(50,)):
    return asyncio.run(area.adapter.ensure_voice(key=KEY, name="Raid", member_ids=members))


def rights(channel, target):
    overwrite = channel.overwrites_for(target)
    return overwrite.view_channel, overwrite.connect


def test_public_event_room_is_shown_under_create_voice_and_locked(area):
    store_event()
    ensure(area)
    room = area.channels[0]
    assert room.category_id == 20
    assert rights(room, area.guild.default_role) == (True, False)
    assert rights(room, area.member) == rights(room, area.staff) == rights(room, area.guild.me) == (True, True)
    assert rights(room, area.player_role) == (None, None)
    # The bot keeps its own access before everyone loses Connect.
    assert area.order.index(area.guild.me) < area.order.index(area.guild.default_role)
    assert event_voice_identity(room, area.member, guild_id=1, key=KEY)
    assert event_voice_departure_identity(room, guild_id=1)[0] == "raid"


def test_member_who_leaves_the_event_loses_connect_but_nothing_else_changes(area):
    store_event()
    ensure(area)
    room = area.channels[0]
    writes = room.set_permissions.await_count
    ensure(area)
    assert room.set_permissions.await_count == writes + 1  # only the player, as before
    ensure(area, members=())
    assert rights(room, area.member) == (None, None)
    assert rights(room, area.guild.default_role) == (True, False)


@pytest.mark.parametrize("visibility,status", (("private", "active"), ("public", "deleted"), (None, None)))
def test_private_or_unreadable_event_stays_hidden(area, visibility, status):
    if visibility:
        store_event(visibility, status)
    ensure(area)
    room = area.channels[0]
    assert area.guild.default_role in room.overrides and rights(room, area.guild.default_role)[0] is False
    assert rights(room, area.staff) == (None, None)
    room.edit.assert_not_awaited()
    assert event_voice_identity(room, area.member, guild_id=1, key=KEY)


def test_event_turned_private_hides_the_room_again(area):
    store_event()
    ensure(area)
    store_event("private")
    ensure(area)
    room = area.channels[0]
    assert rights(room, area.guild.default_role)[0] is False
    assert area.staff not in room.overrides
    assert rights(room, area.member) == (True, True)


def test_hint_is_set_when_opened_and_once_for_the_first_player(area):
    store_event()
    ensure(area)
    room = area.channels[0]
    assert [call.kwargs["status"] for call in room.edit.await_args_list] == ["🔒 Join the event first"]
    ensure(area)
    assert room.edit.await_count == 1
    room.members = [area.member]
    ensure(area)
    ensure(area)
    assert room.edit.await_count == 2


def test_missing_status_right_never_blocks_the_room(area):
    store_event()
    original = area.guild.create_voice_channel.side_effect

    def create(*args, **kwargs):
        channel = original(*args, **kwargs)
        channel.edit.side_effect = discord.Forbidden(MagicMock(status=403), "missing")
        return channel
    area.guild.create_voice_channel.side_effect = create
    assert ensure(area)["channelId"] == "300"


def test_room_opened_in_events_before_the_update_stays_valid(area):
    store_event()
    db.set_setting("managed_channel:1:create-voice", "")
    ensure(area)
    room = area.channels[0]
    assert room.category_id == 10
    db.set_setting("managed_channel:1:create-voice", "21")
    ensure(area)
    assert len(area.channels) == 1 and rights(room, area.guild.default_role) == (True, False)
    assert event_voice_identity(room, area.member, guild_id=1, key=KEY)


def test_without_rights_in_the_voice_area_the_event_category_is_used(area):
    area.voice.permissions_for.return_value = discord.Permissions(view_channel=True)
    assert access.parent_ids(area.guild, {"categoryId": 10}) == (10,)


def test_hint_names_the_board_only_when_it_exists(area):
    area.generator.name = "🎉・events"  # the board carries a decorated name on the real servers
    db.set_setting("managed_channel:1:public-events", "21")
    assert access.hint(area.guild) == "🔒 Join the event first in #events"
