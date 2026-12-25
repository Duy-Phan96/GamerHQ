import asyncio
import copy
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from database import db
from hosts.gamerhq.skill_host import CapabilityPermissions
from hosts.gamerhq.skill_resources import GamerHQManagedResources, event_channel_identity
from skill_runtime.contracts.errors import CapabilityUnavailableError, InvalidHostOperationError, TransientHostError


@pytest.fixture
def fixture():
    with tempfile.TemporaryDirectory() as directory, patch.object(db, "DB_PATH", Path(directory) / "resources.db"):
        db.init_db()
        guild = MagicMock(spec=discord.Guild)
        guild.id = 1
        guild._state = MagicMock()
        guild.me = MagicMock(spec=discord.Member)
        guild.me.id = 999
        guild.default_role = MagicMock(spec=discord.Role)
        guild.default_role.id = 1
        parent = MagicMock(spec=discord.CategoryChannel)
        parent.id, parent.guild = 10, guild
        member = MagicMock(spec=discord.Member)
        member.id, member.guild = 50, guild
        guild.get_member.side_effect = lambda ident: member if ident == 50 else None
        channels, messages = [], []
        guild.get_channel.side_effect = lambda ident: next((c for c in [parent, *channels] if c.id == ident), None)
        guild.fetch_channels = AsyncMock(side_effect=lambda: list(channels))
        def make_channel(name, **kwargs):
            channel = MagicMock(spec=discord.TextChannel)
            channel.id, channel.name, channel.guild, channel.category_id, channel.topic = 100 + len(channels), name, guild, parent.id, kwargs["topic"]
            overrides = dict(kwargs["overwrites"])
            channel.overwrites_for.side_effect = lambda target: copy.copy(overrides.get(target, discord.PermissionOverwrite()))
            async def set_permissions(target, *, overwrite, **kwargs):
                overrides[target] = copy.copy(overwrite)
            channel.set_permissions = AsyncMock(side_effect=set_permissions)
            async def edit(**kwargs):
                channel.topic = kwargs.get("topic", channel.topic)
            channel.edit = AsyncMock(side_effect=edit)
            async def send(**kwargs):
                view = kwargs.get("view")
                components = [SimpleNamespace(children=view.children)] if view else []
                message = SimpleNamespace(id=200 + len(messages), author=guild.me, embeds=[kwargs["embed"]],
                                          components=components, edit=AsyncMock())
                messages.append(message)
                return message
            channel.send = AsyncMock(side_effect=send)
            channel.fetch_message = AsyncMock(side_effect=lambda ident: next(m for m in messages if m.id == ident))
            async def history(**kwargs):
                for message in messages:
                    yield message
            channel.history.side_effect = history
            channel.test_overrides = overrides
            channels.append(channel)
            return channel
        guild.create_text_channel = AsyncMock(side_effect=make_channel)
        policy = {"categoryId": 10, "allowPublic": False, "maxResources": 10}
        def adapter(**kw):
            return GamerHQManagedResources(guild=guild, skill_id=kw.pop("skill_id", "event-manager"),
                permissions=CapabilityPermissions(("discord.resources.manage",)), policy=kw.pop("policy", policy), **kw)
        yield SimpleNamespace(guild=guild, member=member, channels=channels, messages=messages, adapter=adapter)


def spec(**changes):
    return {"key": "event:raid", "name": "Raid", "visibility": "private", "member_ids": (50,), "chat_enabled": True,
            "overview": "Next raid at 19:00", **changes}


def test_owner_review_authorizes_only_bound_event_public_policy(fixture):
    import json
    from hosts.gamerhq.skill_resources import review_event_public_areas, enable_event_public_areas
    guild = fixture.guild
    guild.owner_id = 50
    parent = guild.get_channel(10)
    parent.permissions_for.return_value = discord.Permissions(
        view_channel=True, manage_channels=True, manage_roles=True,
        send_messages=True, read_message_history=True, embed_links=True)
    key = "skill_resources:1:event-manager"
    original = {"categoryId": 10, "allowPublic": False, "maxResources": 10, "voiceCategoryId": 20}
    db.set_setting(key, json.dumps(original))
    db.set_setting("skill_resources:1:other-skill", '{"allowPublic": false}')
    db.set_setting("managed_category:1:events", "10")
    with pytest.raises(PermissionError):
        review_event_public_areas(guild, 51)
    reviewed = review_event_public_areas(guild, 50)
    assert not reviewed["allowed"]
    assert json.loads(db.get_setting(key)) == original
    with pytest.raises(PermissionError):
        enable_event_public_areas(guild, 51, reviewed)
    parent.permissions_for.return_value.manage_roles = False
    with pytest.raises(ValueError, match="Manage Roles"):
        enable_event_public_areas(guild, 50, reviewed)
    parent.permissions_for.return_value.manage_roles = True
    db.set_setting("managed_category:1:events", "11")
    with pytest.raises(ValueError, match="binding"):
        enable_event_public_areas(guild, 50, reviewed)
    db.set_setting("managed_category:1:events", "10")
    db.set_setting(key, json.dumps({**original, "maxResources": 9}))
    with pytest.raises(ValueError, match="changed"):
        enable_event_public_areas(guild, 50, reviewed)
    db.set_setting(key, json.dumps(original))
    assert enable_event_public_areas(guild, 50, reviewed)
    policy = json.loads(db.get_setting(key))
    assert policy == {**original, "allowPublic": True}
    assert db.get_setting("skill_resources:1:other-skill") == '{"allowPublic": false}'
    guild.create_text_channel.assert_not_awaited()

    async def scenario():
        adapter = fixture.adapter(policy=policy)
        await adapter.ensure_area(**spec(key="event:public", visibility="public"))
        await adapter.ensure_area(**spec(key="event:private"))
        assert fixture.channels[0].test_overrides[guild.default_role].view_channel is False
        assert fixture.channels[1].test_overrides[guild.default_role].view_channel is False
        with pytest.raises(InvalidHostOperationError):
            await fixture.adapter(skill_id="other-skill").ensure_area(**spec(visibility="public"))
    asyncio.run(scenario())


def test_restart_and_retries_keep_one_channel_one_card_and_revoke_member_access(fixture):
    async def scenario():
        first = await fixture.adapter().ensure_area(**spec())
        assert await fixture.adapter().ensure_area(**spec(overview="Updated raid")) == first
        channel = fixture.channels[0]
        assert channel.test_overrides[fixture.member].view_channel is True
        assert channel.test_overrides[fixture.guild.default_role].view_channel is False
        await fixture.adapter().ensure_area(**spec(member_ids=()))
        assert channel.test_overrides[fixture.member].view_channel is None
        assert fixture.guild.create_text_channel.await_count == 1
        assert channel.send.await_count == 1
        assert len(fixture.messages) == 1
    asyncio.run(scenario())


def test_named_event_channels_use_durable_identity_and_keep_chat_when_disabled(fixture):
    async def scenario():
        adapter = fixture.adapter()
        first = await adapter.ensure_area(**spec(name="GamerHQ Event"))
        second = await adapter.ensure_area(**spec(key="event:other", name="GamerHQ Event"))
        channel, other = fixture.channels
        assert channel.name == other.name == "gamerhq-event"
        assert first["channelId"] != second["channelId"]
        card = fixture.messages[0]
        control = card.components[0].children[0].custom_id
        assert card.embeds[0].footer.text is None
        assert event_channel_identity(channel, guild_id=1, message_id=card.id, control_id=control) == "raid"
        assert event_channel_identity(channel, guild_id=2) is None
        assert event_channel_identity(other, guild_id=1, message_id=card.id, control_id=control) is None
        assert event_channel_identity(channel, guild_id=1, message_id=card.id, control_id=control + "0") is None
        assert await adapter.ensure_area(**spec(name="Custom Title", chat_enabled=False)) == first
        channel.edit.assert_awaited_with(name="custom-title", reason="Host-managed resource configuration")
        assert channel.test_overrides[fixture.member].send_messages is False
        assert await adapter.ensure_area(**spec(name="Custom Title")) == first
        assert channel.test_overrides[fixture.member].send_messages is True
        fixture.channels.remove(channel)
        with pytest.raises(InvalidHostOperationError, match="previously bound"):
            await adapter.ensure_area(**spec(name="Custom Title"))
        assert fixture.guild.create_text_channel.await_count == 2
    asyncio.run(scenario())


def test_uncertain_channel_creation_recovers_by_persisted_marker_without_duplication(fixture):
    async def scenario():
        create = fixture.guild.create_text_channel.side_effect
        async def uncertain(*args, **kwargs):
            create(*args, **kwargs)
            raise TimeoutError("synthetic remote timeout")
        fixture.guild.create_text_channel.side_effect = uncertain
        with pytest.raises(TimeoutError):
            await fixture.adapter().ensure_area(**spec())
        fixture.guild.create_text_channel.side_effect = create
        await fixture.adapter().ensure_area(**spec())
        assert fixture.guild.create_text_channel.await_count == 1
        assert len(fixture.channels) == 1
    asyncio.run(scenario())


def test_uncertain_creation_with_no_owned_match_fails_closed(fixture):
    async def scenario():
        fixture.guild.create_text_channel.side_effect = TimeoutError("synthetic")
        with pytest.raises(TimeoutError):
            await fixture.adapter().ensure_area(**spec())
        with pytest.raises(TransientHostError):
            await fixture.adapter().ensure_area(**spec())
        assert fixture.guild.create_text_channel.await_count == 1
    asyncio.run(scenario())


def test_uncertain_publication_recovers_owned_message_without_duplicate(fixture):
    async def scenario():
        await fixture.adapter().ensure_area(**spec())
        channel = fixture.channels[0]
        with db.connect() as conn:
            import json
            row = conn.execute("SELECT state_json FROM skill_managed_resources").fetchone()
            state = json.loads(row[0])
            state.pop("messageId")
            state["messagePending"] = True
            conn.execute("UPDATE skill_managed_resources SET state_json=?", (json.dumps(state),))
        await fixture.adapter().ensure_area(**spec())
        assert channel.send.await_count == 1
    asyncio.run(scenario())


def test_policy_membership_and_ambiguity_fail_without_publication(fixture):
    async def scenario():
        with pytest.raises(CapabilityUnavailableError):
            await fixture.adapter(policy={}).ensure_area(**spec())
        with pytest.raises(InvalidHostOperationError):
            await fixture.adapter().ensure_area(**spec(visibility="public"))
        await fixture.adapter().ensure_area(**spec())
        clone = MagicMock(spec=discord.TextChannel)
        # A second channel with this area's marker stays ambiguous, also after ours got its readable topic.
        clone.id, clone.topic = 101, fixture.guild.create_text_channel.await_args.kwargs["topic"]
        fixture.channels.append(clone)
        with pytest.raises(InvalidHostOperationError):
            await fixture.adapter().ensure_area(**spec())
        assert fixture.channels[0].send.await_count == 1
    asyncio.run(scenario())


@pytest.mark.parametrize("other", [False, True])
def test_departed_members_are_revoked_by_id_without_a_user_lookup(fixture, other):
    """2026-12-24: two-server mode refuses GET /users/{id}; the event chat stayed pending."""
    async def scenario():
        await fixture.adapter().ensure_area(**spec())
        channel = fixture.channels[0]
        stored = channel.test_overrides[fixture.member]
        if other:
            stored.attach_files = False  # set by staff, must survive
        channel.overwrites_for.side_effect = lambda target: copy.copy(
            stored if target.id == 50 else channel.test_overrides.get(target, discord.PermissionOverwrite()))
        fixture.guild.get_member.side_effect = lambda ident: None
        http = fixture.guild._state.http
        gone = lambda code: discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), {"code": code, "message": "x"})
        http.delete_channel_permissions = AsyncMock(side_effect=gone(10003))
        http.edit_channel_permissions = AsyncMock()
        adapter = fixture.adapter()
        if not other:
            with pytest.raises(discord.NotFound):  # anything but "Unknown Overwrite" stays pending
                await adapter.ensure_area(**spec(member_ids=()))
            assert (await adapter.health())["state"] == "DEGRADED"
        http.delete_channel_permissions.side_effect = gone(10009)
        await adapter.ensure_area(**spec(member_ids=()))
        assert (await adapter.health())["state"] == "PASS"
        if other:
            deny = discord.Permissions(attach_files=True).value
            assert http.edit_channel_permissions.await_args.args == (channel.id, 50, "0", str(deny), 1)
            http.delete_channel_permissions.assert_not_awaited()
        else:
            assert http.delete_channel_permissions.await_args.args == (channel.id, 50)
            http.edit_channel_permissions.assert_not_awaited()
    asyncio.run(scenario())


def test_reusing_retired_resource_keys_cannot_bypass_the_active_quota(fixture):
    adapter = fixture.adapter(policy={"categoryId": 10, "maxResources": 1})
    with adapter._claim("retired", "voice") as (state, save):
        state["reserved"] = False
        save()
    with adapter._claim("active", "text"):
        with pytest.raises(InvalidHostOperationError, match="quota"):
            with adapter._claim("retired", "voice"):
                pytest.fail("A retired key bypassed the resource quota")
        # Idempotent retirement does not reserve a new active resource.
        with adapter._claim("retired", "voice", reserve=False):
            pass


def test_occupied_voice_is_retained_and_empty_owned_voice_is_retired(fixture):
    async def scenario():
        voice = MagicMock(spec=discord.VoiceChannel)
        voice.id, voice.guild, voice.category_id, voice.members = 300, fixture.guild, 10, [fixture.member]
        fixture.channels.append(voice)
        adapter = fixture.adapter()
        with adapter._claim("voice:session", "voice") as (state, save):
            state["channelId"] = voice.id
            save()
        assert await adapter.retire_voice(key="voice:session") is False
        voice.delete.assert_not_awaited()
        voice.members = []
        assert await adapter.retire_voice(key="voice:session") is True
        voice.delete.assert_awaited_once()
        assert (await adapter.health())["state"] == "PASS"
    asyncio.run(scenario())


def test_uncertain_voice_retirement_recovers_without_deleting_another_channel(fixture):
    async def scenario():
        voice = MagicMock(spec=discord.VoiceChannel)
        voice.id, voice.guild, voice.category_id, voice.members = 300, fixture.guild, 10, []
        fixture.channels.append(voice)
        adapter = fixture.adapter()
        with adapter._claim("voice:session", "voice") as (state, save):
            state["channelId"] = voice.id
            save()
        async def uncertain(**kwargs):
            fixture.channels.remove(voice)
            raise TimeoutError("Synthetic response loss after remote deletion")
        voice.delete.side_effect = uncertain
        with pytest.raises(TimeoutError):
            await adapter.retire_voice(key="voice:session")
        assert (await adapter.health())["state"] == "DEGRADED"
        assert await adapter.retire_voice(key="voice:session") is True
        voice.delete.assert_awaited_once()
        assert (await adapter.health())["state"] == "PASS"
    asyncio.run(scenario())


def test_adopted_legacy_voice_uses_its_original_category_and_is_never_automatically_deleted(fixture):
    async def scenario():
        parent = MagicMock(spec=discord.CategoryChannel)
        parent.id, parent.guild = 20, fixture.guild
        original = fixture.guild.get_channel.side_effect
        fixture.guild.get_channel.side_effect = lambda ident: parent if ident == 20 else original(ident)
        voice = MagicMock(spec=discord.VoiceChannel)
        voice.id, voice.guild, voice.category_id, voice.members = 300, fixture.guild, 20, []
        voice.overwrites_for.side_effect = lambda target: discord.PermissionOverwrite(view_channel=False, connect=False)
        fixture.channels.append(voice)
        adapter = fixture.adapter(policy={"categoryId": 10, "voiceCategoryId": 20})
        with adapter._claim("voice:legacy", "voice") as (state, save):
            state.update(channelId=300, retainLegacy=True)
            save()
        result = await adapter.ensure_voice(key="voice:legacy", name="Legacy Raid", member_ids=(50,))
        assert result["channelId"] == "300"
        fixture.guild.create_voice_channel.assert_not_awaited()
        assert await adapter.retire_voice(key="voice:legacy") is False
        voice.delete.assert_not_awaited()
        assert (await adapter.health())["state"] == "PASS"
    asyncio.run(scenario())


def test_public_event_discovery_never_opens_participant_text_area(fixture):
    async def scenario():
        policy = {"categoryId": 10, "allowPublic": True, "maxResources": 10}
        adapter = fixture.adapter(policy=policy)
        first = await adapter.ensure_area(**spec(visibility="public"))
        channel = fixture.channels[0]
        everyone = fixture.guild.default_role
        # Inspect actual create request, not just the subsequent repair.
        creation = fixture.guild.create_text_channel.call_args.kwargs["overwrites"]
        assert creation[everyone].view_channel is False
        assert creation[everyone].send_messages is False
        assert channel.test_overrides[fixture.member].view_channel is True
        # Simulate a previously created RC8 public channel, then reconcile
        # with the same event/resource identity and no remaining participant.
        channel.test_overrides[everyone] = discord.PermissionOverwrite(
            view_channel=True, send_messages=True)
        assert await fixture.adapter(policy=policy).ensure_area(
            **spec(visibility="public", member_ids=())) == first
        assert channel.test_overrides[everyone].view_channel is False
        assert channel.test_overrides[everyone].send_messages is False
        assert channel.test_overrides[fixture.member].view_channel is None
        assert await fixture.adapter(policy=policy).ensure_area(
            **spec(visibility="public")) == first
        assert channel.test_overrides[fixture.member].view_channel is True
        assert fixture.guild.create_text_channel.await_count == 1
        assert channel.send.await_count == 1

    asyncio.run(scenario())


def test_other_skill_public_area_contract_is_unchanged(fixture):
    async def scenario():
        adapter = fixture.adapter(skill_id="other-skill",
            policy={"categoryId": 10, "allowPublic": True, "maxResources": 10})
        await adapter.ensure_area(**spec(visibility="public"))
        channel = fixture.channels[0]
        assert channel.test_overrides[fixture.guild.default_role].view_channel is True
        assert channel.test_overrides[fixture.guild.default_role].send_messages is True

    asyncio.run(scenario())


def test_retire_native_area_is_retry_safe_and_cannot_recreate(fixture):
    async def scenario():
        adapter = fixture.adapter()
        await adapter.ensure_area(**spec())
        channel = fixture.channels[0]
        async def delete(**kwargs):
            fixture.channels.remove(channel)
            raise TimeoutError("Synthetic lost deletion response")
        channel.delete.side_effect = delete
        with pytest.raises(TimeoutError):
            await adapter.retire_area(key="event:raid")
        assert (await adapter.health())["state"] == "DEGRADED"
        assert await adapter.retire_area(key="event:raid") is True
        assert await adapter.retire_area(key="event:raid") is True
        channel.delete.assert_awaited_once()
        with pytest.raises(InvalidHostOperationError, match="cannot be recreated"):
            await adapter.ensure_area(**spec())
        assert (await adapter.health())["state"] == "PASS"
    asyncio.run(scenario())


def test_retire_area_refuses_changed_marker_and_other_skills(fixture):
    async def scenario():
        adapter = fixture.adapter()
        await adapter.ensure_area(**spec())
        channel = fixture.channels[0]
        channel.topic = "Unmanaged content"
        with pytest.raises(InvalidHostOperationError, match="ownership"):
            await adapter.retire_area(key="event:raid")
        channel.delete.assert_not_awaited()
        with pytest.raises(InvalidHostOperationError, match="limited"):
            await fixture.adapter(skill_id="other-skill").retire_area(key="event:raid")
    asyncio.run(scenario())


def test_template_binding_requires_owner_verified_core_mapping_and_preserves_policy(fixture):
    import json
    from hosts.gamerhq.skill_resources import review_template_event_binding, apply_template_event_binding
    guild = fixture.guild
    guild.owner_id = 50
    guild.get_role.return_value = guild.default_role
    with db.connect() as conn:
        conn.execute("INSERT INTO skill_guild_state(guild_id,skill_id,installed,configured,enabled,version,updated_at) "
                     "VALUES (1,'event-manager',1,1,1,'0.1.4',0)")
    key = "skill_resources:1:event-manager"
    mapping = "managed_category:1:events"
    with patch("services.discord_permissions.snapshot_permissions", return_value=discord.Permissions.all()):
        with pytest.raises(PermissionError):
            review_template_event_binding(guild, 51, 10, guild.me)
        plan = review_template_event_binding(guild, 50, 10, guild.me)
        assert plan["categoryId"] == 10
        assert db.get_setting(key) is None
        with pytest.raises(ValueError, match="mapping"):
            apply_template_event_binding(guild, 50, plan, guild.me)
        db.set_setting(mapping, "10")
        assert apply_template_event_binding(guild, 50, plan, guild.me)
        policy = json.loads(db.get_setting(key))
        assert policy == {"categoryId": 10, "allowPublic": False, "maxResources": 100}
        assert review_template_event_binding(guild, 50, 10, guild.me) is None
        with pytest.raises(ValueError):
            apply_template_event_binding(guild, 50, plan, guild.me)
        assert json.loads(db.get_setting(key)) == policy
    guild.create_text_channel.assert_not_awaited()


@pytest.mark.parametrize("key", ("voice:raid", "voice:raid:123"))
def test_on_demand_voice_only_explicit_join_creates_and_scheduler_cannot_recreate(fixture, key):
    async def scenario():
        explicit = False
        now = 1000
        guild = fixture.guild
        guild.unavailable = False
        from hosts.gamerhq.event_voice_observations import EventVoiceObservations
        observer = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
        adapter = fixture.adapter(voice_on_demand=True, voice_join_authorized=lambda: explicit,
                                  voice_observations=observer, clock=lambda: now)
        sequence = 300
        def create(name, **kwargs):
            nonlocal sequence
            channel = MagicMock(spec=discord.VoiceChannel)
            channel.id, channel.guild, channel.category_id = sequence, guild, 10
            sequence += 1
            channel.name, channel.members, channel.voice_states = name, [], {}
            channel.overwrites_for.return_value = discord.PermissionOverwrite()
            channel.set_permissions = AsyncMock()
            channel.edit = AsyncMock()
            async def remove(**kwargs):
                fixture.channels.remove(channel)
            channel.delete = AsyncMock(side_effect=remove)
            fixture.channels.append(channel)
            return channel
        guild.create_voice_channel = AsyncMock(side_effect=create)
        spec = {"key": key, "name": "Raid", "member_ids": (50,)}
        with pytest.raises(TransientHostError, match="absent"):
            await adapter.ensure_voice(**spec)
        guild.create_voice_channel.assert_not_awaited()
        explicit = True
        first = await adapter.ensure_voice(**spec)
        explicit = False
        assert first["channelId"] == "300"
        assert await adapter.ensure_voice(**spec) == first
        guild.create_voice_channel.assert_awaited_once()
        voice = fixture.channels[0]
        assert not await adapter.retire_voice(key=spec["key"])
        now += 121
        assert not await adapter.retire_voice(key=spec["key"])
        now += 121
        voice.voice_states = {50: object()}
        assert not await adapter.retire_voice(key=spec["key"])
        voice.delete.assert_not_awaited()
        voice.voice_states = {}
        assert not await adapter.retire_voice(key=spec["key"])
        now += 121
        observer.invalidate(guild.id, voice.id)  # intervening join/leave
        assert not await adapter.retire_voice(key=spec["key"])
        now += 121
        assert await adapter.retire_voice(key=spec["key"])
        voice.delete.assert_awaited_once()
        with pytest.raises(TransientHostError, match="absent"):
            await adapter.ensure_voice(**spec)
        guild.create_voice_channel.assert_awaited_once()
        explicit = True
        second = await adapter.ensure_voice(**spec)
        assert second["channelId"] == "301" and second["resourceKey"] == first["resourceKey"]
    asyncio.run(scenario())


def test_on_demand_missing_or_uncertain_voice_is_not_recreated_by_scheduler(fixture):
    async def scenario():
        guild = fixture.guild
        guild.create_voice_channel = AsyncMock()
        adapter = fixture.adapter(voice_on_demand=True, voice_join_authorized=lambda: False)
        key = "voice:missing"
        with adapter._claim(key, "voice") as (state, save):
            state["channelId"] = 300
            save()
        with pytest.raises(TransientHostError, match="absent"):
            await adapter.ensure_voice(key=key, name="Raid", member_ids=(50,))
        assert await adapter.retire_voice(key=key)
        guild.create_voice_channel.assert_not_awaited()
        for flag in ("creating", "retainLegacy"):
            key = "voice:" + flag
            with adapter._claim(key, "voice") as (state, save):
                state[flag] = True
                save()
            assert not await adapter.retire_voice(key=key)
        guild.create_voice_channel.assert_not_awaited()
    asyncio.run(scenario())


def test_compatible_event_card_adds_voice_without_replacing_manage(fixture):
    async def scenario():
        adapter = fixture.adapter(voice_on_demand=True)
        await adapter.ensure_area(**spec())
        channel, card = fixture.channels[0], fixture.messages[0]
        controls = card.components[0].children
        assert [control.label for control in controls] == ["Manage", "Join Event Voice"]
        for control in controls:
            assert event_channel_identity(channel, guild_id=1, message_id=card.id,
                                          control_id=control.custom_id) == "raid"
            assert event_channel_identity(channel, guild_id=1, message_id=card.id + 1,
                                          control_id=control.custom_id) is None
        assert event_channel_identity(channel, guild_id=2, message_id=card.id,
                                      control_id=controls[1].custom_id) is None
    asyncio.run(scenario())


def test_voice_link_identity_requires_unique_owned_binding_and_effective_participant_acl(fixture):
    from hosts.gamerhq.skill_resources import event_voice_identity
    guild, member = fixture.guild, fixture.member
    member.bot = False
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.id, channel.guild, channel.category_id = 300, guild, 10
    role_access = discord.PermissionOverwrite(view_channel=False)
    member_access = discord.PermissionOverwrite(view_channel=True, connect=True)
    channel.overwrites_for.side_effect = lambda target: role_access if target == guild.default_role else member_access
    channel.permissions_for.return_value = discord.Permissions(view_channel=True, connect=True)
    db.set_setting("skill_resources:1:event-manager", '{"categoryId": 10}')
    adapter = fixture.adapter()
    key = "voice:raid:123"
    with adapter._claim(key, "voice") as (state, save):
        state.update(channelId=300, members={"50": [None, None]}, synchronizationPending=False)
        save()
    assert event_voice_identity(channel, member, guild_id=1, key=key)
    assert not event_voice_identity(channel, member, guild_id=1, key="voice:other:123")
    assert not event_voice_identity(channel, member, guild_id=2, key=key)
    channel.permissions_for.return_value.connect = False
    assert not event_voice_identity(channel, member, guild_id=1, key=key)
    channel.permissions_for.return_value.connect = True
    member_access.connect = False
    assert not event_voice_identity(channel, member, guild_id=1, key=key)
    member_access.connect = True
    role_access.view_channel = True
    assert not event_voice_identity(channel, member, guild_id=1, key=key)
    role_access.view_channel = False
    with adapter._claim(key, "voice") as (state, save):
        state["synchronizationPending"] = True
        save()
    assert not event_voice_identity(channel, member, guild_id=1, key=key)
    with adapter._claim(key, "voice") as (state, save):
        state["synchronizationPending"] = False
        state["members"] = {}
        save()
    assert not event_voice_identity(channel, member, guild_id=1, key=key)
    with adapter._claim(key, "voice") as (state, save):
        state["members"] = {"50": [None, None]}
        save()
    with fixture.adapter(skill_id="other-skill")._claim("foreign", "voice") as (state, save):
        state["channelId"] = 300
        save()
    assert not event_voice_identity(channel, member, guild_id=1, key=key)


def test_direct_invitation_card_and_recipient_acl_are_bound_to_owned_text(fixture):
    async def scenario():
        from hosts.gamerhq.skill_resources import event_invitation_identity
        guild, member = fixture.guild, fixture.member
        member.bot = False
        db.set_setting("skill_resources:1:event-manager", '{"categoryId": 10}')
        adapter = fixture.adapter(voice_on_demand=True, direct_invites_enabled=True)
        await adapter.ensure_area(**spec())
        channel, card = fixture.channels[0], fixture.messages[0]
        controls = card.components[0].children
        assert [control.label for control in controls] == ["Manage", "Join Event Voice", "Review Invitation"]
        assert event_channel_identity(channel, guild_id=1, message_id=card.id, control_id=controls[2].custom_id) == "raid"
        channel.permissions_for.return_value = discord.Permissions(view_channel=True, send_messages=True,
                                                                  read_message_history=True)
        assert event_invitation_identity(channel, member, guild_id=1, event_id="raid")
        assert not event_invitation_identity(channel, member, guild_id=2, event_id="raid")
        assert not event_invitation_identity(channel, member, guild_id=1, event_id="other")
        channel.permissions_for.return_value.read_message_history = False
        assert not event_invitation_identity(channel, member, guild_id=1, event_id="raid")
        channel.permissions_for.return_value.read_message_history = True
        await adapter.ensure_area(**spec(member_ids=()))
        assert not event_invitation_identity(channel, member, guild_id=1, event_id="raid")
    asyncio.run(scenario())


def test_event_scoped_voice_refuses_existing_or_uncertain_occurrence_resource(fixture):
    adapter = fixture.adapter(voice_on_demand=True, voice_join_authorized=lambda: True)
    with adapter._claim("voice:raid:123", "voice") as (state, save):
        state["creating"] = True
        save()
    with pytest.raises(TransientHostError, match="Previous event voice"):
        with adapter._claim("voice:raid", "voice"):
            pytest.fail("A second voice room must not be reserved")
    # Simulate reviewed retirement of the exact old owned resource.
    with adapter._claim("voice:raid:123", "voice", reserve=False) as (state, save):
        state.pop("creating")
        state["reserved"] = False
        save()
    with adapter._claim("voice:raid", "voice") as (state, save):
        state["channelId"] = 300
        save()
    with pytest.raises(TransientHostError, match="Previous event voice"):
        with adapter._claim("voice:raid:456", "voice"):
            pytest.fail("Legacy join must not create another room")
    with adapter._claim("voice:other:123", "voice"):
        pass


def test_occupied_legacy_voice_blocks_event_room_until_verified_retirement(fixture):
    async def scenario():
        now = 1000
        guild = fixture.guild
        guild.unavailable = False
        from hosts.gamerhq.event_voice_observations import EventVoiceObservations
        observer = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
        adapter = fixture.adapter(voice_on_demand=True, voice_join_authorized=lambda: True,
                                  voice_observations=observer, clock=lambda: now)
        legacy = MagicMock(spec=discord.VoiceChannel)
        legacy.id, legacy.guild, legacy.category_id = 300, guild, 10
        legacy.name, legacy.members, legacy.voice_states = "Raid", [fixture.member], {50: object()}
        fixture.channels.append(legacy)
        async def remove(**kwargs):
            fixture.channels.remove(legacy)
        legacy.delete = AsyncMock(side_effect=remove)
        with adapter._claim("voice:raid:123", "voice") as (state, save):
            state["channelId"] = legacy.id
            save()
        guild.create_voice_channel = AsyncMock()
        assert not await adapter.retire_voice(key="voice:raid:123")
        with pytest.raises(TransientHostError, match="Previous event voice"):
            await adapter.ensure_voice(key="voice:raid", name="Raid", member_ids=(50,))
        legacy.delete.assert_not_awaited()
        guild.create_voice_channel.assert_not_awaited()
        legacy.members, legacy.voice_states = [], {}
        assert not await adapter.retire_voice(key="voice:raid:123")
        now += 121
        assert await adapter.retire_voice(key="voice:raid:123")
        legacy.delete.assert_awaited_once()
        replacement = MagicMock(spec=discord.VoiceChannel)
        replacement.id, replacement.guild, replacement.category_id = 301, guild, 10
        replacement.name, replacement.members, replacement.voice_states = "Raid", [], {}
        replacement.overwrites_for.return_value = discord.PermissionOverwrite()
        replacement.set_permissions = AsyncMock()
        guild.create_voice_channel.return_value = replacement
        assert await adapter.ensure_voice(key="voice:raid", name="Raid", member_ids=(50,)) == {
            "channelId": "301", "resourceKey": "voice:raid"}
        guild.create_voice_channel.assert_awaited_once()
    asyncio.run(scenario())

def test_departure_retirement_checks_exact_binding_and_occupied_room(fixture):
    async def scenario():
        from hosts.gamerhq.event_voice_observations import EventVoiceObservations
        from hosts.gamerhq.skill_resources import event_voice_departure_identity
        guild = fixture.guild
        guild.unavailable = False
        now = 1000
        observer = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
        channel = MagicMock(spec=discord.VoiceChannel)
        channel.id, channel.guild, channel.category_id = 300, guild, 10
        channel.members, channel.voice_states = [], {}
        channel.delete = AsyncMock(side_effect=lambda **kw: fixture.channels.remove(channel))
        fixture.channels.append(channel)
        db.set_setting("skill_resources:1:event-manager", '{"categoryId": 10}')
        adapter = fixture.adapter(voice_on_demand=True, voice_observations=observer,
                                  voice_departure=("raid", 300), clock=lambda: now)
        with adapter._claim("voice:raid", "voice") as (state, save):
            state.update(channelId=300, joinGraceUntil=1120)
            save()
        assert event_voice_departure_identity(channel, guild_id=1) == ("raid", 1120)
        observer.join_requested(guild, channel, actor_id=50, previous_grace=0, grace_until=1120, now=now)
        assert not await adapter.retire_voice(key="voice:raid")
        observer.transition(guild, 50, channel, None)
        now += 3
        channel.voice_states = {50: object()}
        assert not await adapter.retire_voice(key="voice:raid")
        channel.delete.assert_not_awaited()
        channel.voice_states = {}
        assert observer.transition(guild, 50, channel, None)
        now += 3
        wrong = fixture.adapter(voice_on_demand=True, voice_observations=observer,
                                voice_departure=("raid", 301), clock=lambda: now)
        assert not await wrong.retire_voice(key="voice:raid")
        with adapter._claim("voice:raid", "voice", reserve=False) as (state, save):
            state["retainLegacy"] = True
            save()
        assert event_voice_departure_identity(channel, guild_id=1) is None
        assert not await adapter.retire_voice(key="voice:raid")
        with adapter._claim("voice:raid", "voice", reserve=False) as (state, save):
            state.pop("retainLegacy")
            save()
        assert await adapter.retire_voice(key="voice:raid")
        channel.delete.assert_awaited_once()
        with adapter._claim("voice:raid", "voice", reserve=False) as (state, save):
            assert "channelId" not in state and not state["reserved"]
    asyncio.run(scenario())


def test_chat_off_area_with_missing_channel_is_closed_without_recreating(fixture):
    """Production 2026-12-23: a deleted imported event kept refreshing its area after
    its channel was removed in Discord; the refresh failed forever and health stayed
    DEGRADED. A verified absence is closed; nothing is created."""
    async def scenario():
        adapter = fixture.adapter()
        await adapter.ensure_area(**spec())
        fixture.channels.clear()
        with pytest.raises(InvalidHostOperationError, match="previously bound event channel is missing"):
            await adapter.ensure_area(**spec())
        with db.connect() as conn:  # as left in Production by an interrupted refresh
            conn.execute("UPDATE skill_managed_resources SET state_json=json_set(state_json,'$.synchronizationPending',json('true'))")
        assert (await adapter.health())["state"] == "DEGRADED"
        assert await adapter.ensure_area(**spec(chat_enabled=False)) is None
        assert await adapter.ensure_area(**spec(chat_enabled=False)) is None
        fixture.guild.create_text_channel.assert_awaited_once()
        assert (await adapter.health())["state"] == "PASS"
        with pytest.raises(InvalidHostOperationError, match="cannot be recreated"):
            await adapter.ensure_area(**spec())
    asyncio.run(scenario())


def test_chat_off_area_with_existing_channel_is_still_refreshed(fixture):
    async def scenario():
        adapter = fixture.adapter()
        await adapter.ensure_area(**spec())
        area = await adapter.ensure_area(**spec(chat_enabled=False))
        assert area["channelId"] == str(fixture.channels[0].id)
        assert (await adapter.health())["state"] == "PASS"
    asyncio.run(scenario())


def test_event_chat_with_the_readable_topic_stays_owned_refreshable_and_retirable(fixture):
    from hosts.gamerhq.skill_resources import event_reminder_identity
    from services.event_chat_topic import TOPIC, is_skill_topic

    async def scenario():
        db.set_setting("skill_resources:1:event-manager", '{"categoryId": 10}')
        adapter = fixture.adapter(voice_on_demand=True)
        await adapter.ensure_area(**spec())
        channel, card = fixture.channels[0], fixture.messages[0]
        channel.topic = TOPIC
        await adapter.ensure_area(**spec())
        assert len(fixture.channels) == 1 and len(fixture.messages) == 1
        assert event_channel_identity(channel, guild_id=1, message_id=card.id) == "raid"
        card.channel, card.guild = channel, channel.guild
        channel.guild.me = card.author
        assert event_reminder_identity(channel, card, guild_id=1, event_id="raid", voice=True)
        card.components[0].children[1].custom_id = "gamerhq:event:voice:" + "b" * 32
        assert event_reminder_identity(channel, card, guild_id=1, event_id="raid")
        assert not event_reminder_identity(channel, card, guild_id=1, event_id="raid", voice=True)
        assert await adapter.retire_area(key="event:raid") is True
        channel.delete.assert_awaited_once()
    asyncio.run(scenario())
    assert is_skill_topic(TOPIC) and is_skill_topic("skill-resource:x")
    assert not is_skill_topic(None) and not is_skill_topic("Plan your week")


def test_readable_topic_does_not_open_other_skills_or_imported_areas(fixture):
    from services.event_chat_topic import TOPIC, owned

    async def scenario():
        adapter = fixture.adapter(skill_id="other-skill")
        await adapter.ensure_area(**spec())
        fixture.channels[0].topic = TOPIC
        with pytest.raises(InvalidHostOperationError, match="marker changed"):
            await adapter.ensure_area(**spec())
    asyncio.run(scenario())
    assert not owned(TOPIC, "Private GamerHQ event #1 · Raid")
    assert not owned(None, None)


def test_finished_event_chat_gets_the_readable_topic_once(fixture):
    from services.event_chat_topic import TOPIC

    async def scenario():
        adapter = fixture.adapter()
        await adapter.ensure_area(**spec())
        channel = fixture.channels[0]
        assert fixture.guild.create_text_channel.await_args.kwargs["topic"].startswith("skill-resource:")
        assert channel.topic == TOPIC
        await adapter.ensure_area(**spec())
        assert [("topic" in call.kwargs) for call in channel.edit.await_args_list] == [True, False]
        assert len(fixture.channels) == 1
    asyncio.run(scenario())


def test_other_skill_channels_keep_their_marker(fixture):
    async def scenario():
        await fixture.adapter(skill_id="other-skill").ensure_area(**spec())
        assert fixture.channels[0].topic.startswith("skill-resource:")
        assert "topic" not in fixture.channels[0].edit.await_args.kwargs
    asyncio.run(scenario())
