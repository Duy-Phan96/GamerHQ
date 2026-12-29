"""Optional installed-wheel acceptance; public Host CI never fetches private code.

Run with the reviewed Event Manager package installed. Only its public entry point,
management contracts and SDK lifecycle are used, never private repository imports.
"""
import asyncio
import importlib.util
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from database import db
from hosts.gamerhq.event_cutover import owns_events
from hosts.gamerhq.skill_packages import load_external_skill_packages
from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
from hosts.gamerhq.web_platform import GamerHQWebPlatformService
from test_skill_managed_resources import fixture as resources
from test_event_authority_cutover import fixture as legacy, prepare, commit

pytestmark = pytest.mark.skipif(importlib.util.find_spec("gamerhq_skill_event_manager") is None,
    reason="Install the approved private Skill artifact for combined acceptance.")


def test_public_install_editor_resources_and_restart_share_one_authority(resources):
    async def scenario():
        guild = resources.guild
        bot = SimpleNamespace(guilds=[guild], get_guild=lambda ident: guild if ident == 1 else None)
        db.set_setting("skill_resources:1:event-manager", json.dumps({"categoryId": 10, "allowPublic": False}))
        def runtime():
            value = GamerHQSkillRuntime(bot)
            load_external_skill_packages(value, ("event-manager",))
            return value
        first = runtime()
        await first.register_all()
        await first.install_skill(guild_id=1, skill_id="event-manager")
        assert owns_events(1)
        async def call(target, operation, payload):
            return await target.call_management(guild_id=1, skill_id="event-manager",
                contract_id=f"event-manager.{operation}.v1", payload=payload, actor_id=50)
        draft = (await call(first, "describe", {}))["defaultDraft"]
        draft.update(name="Customer Raid", kind="recurring", weekdays=[0, 2, 4], visibility="private",
            members="50", voiceEnabled=False, requestId="customer-raid")
        await call(first, "validate", draft)
        created = (await call(first, "create", draft))["event"]
        assert created["ownerId"] == "50"
        await first.enable_skill(guild_id=1, skill_id="event-manager")
        await call(first, "reconcile", {"eventId": created["id"]})
        await first.close()
        second = runtime()
        await second.register_all()
        assert await second.restore_guild(guild_id=1) == ("event-manager",)
        try:
            assert (await second.status(guild_id=1, skill_id="event-manager")).health == "PASS"
            current = (await call(second, "get", {"eventId": created["id"]}))["event"]
            current.pop("id")
            current.update(eventId=created["id"], name="Updated Customer Raid", members="")
            await call(second, "validate", current)
            await call(second, "update", current)
            await call(second, "reconcile", {"eventId": created["id"]})
            await call(second, "reconcile", {"eventId": created["id"]})
            state = (await call(second, "get", {"eventId": created["id"]}))["state"]
            assert state["chat"]["channelId"] == "100"
            assert len(resources.channels) == len(resources.messages) == 1
            assert guild.create_text_channel.await_count == 1
            assert len((await call(second, "history", {"eventId": created["id"]}))["occurrences"]) > 1
            with pytest.raises(db.sqlite3.IntegrityError, match="authority"):
                db.create_lfg_event(guild_id=1, host_id=50, title="Legacy duplicate", start_at=2000000000,
                    max_players=5, invite_lead_minutes=15)
        finally:
            await second.close()
    asyncio.run(scenario())


def test_legacy_install_requires_transactional_cutover_before_domain_enable(legacy):
    async def scenario():
        with pytest.raises(ValueError, match="cutover"):
            await legacy.runtime.enable_skill(guild_id=1, skill_id="event-manager")
        plan = await prepare(legacy.runtime, guild_id=1)
        assert commit(legacy, plan)
        web = GamerHQWebPlatformService(bot=legacy.runtime.bot, skill_runtime=legacy.runtime)
        public_status = await web.get_skill(guild_id=1, skill_id="event-manager", authorized_guild_ids=[1])
        assert public_status["state"]["configured"] is True
        await legacy.runtime.enable_skill(guild_id=1, skill_id="event-manager")
        rows = await legacy.runtime.call_management(guild_id=1, skill_id="event-manager",
            contract_id="event-manager.list.v1", payload={})
        assert rows["events"][0]["legacyEventIds"] == [legacy.event["id"]]
        assert owns_events(1)
    asyncio.run(scenario())


def test_compact_discord_builder_uses_public_skill_persistence_without_duplicate_resources(resources):
    """Real installed Skill + Host SQLite/resources; Discord itself is synthetic."""
    from cogs.event_manager import open_editor
    from cogs import event_manager
    from cogs.event_editor import WeekdayView, EventPreviewView
    from cogs import lfg

    async def scenario():
        guild, member = resources.guild, resources.member
        member.guild_permissions.administrator = False
        member.guild_permissions.manage_guild = False
        bot = SimpleNamespace(guilds=[guild], get_guild=lambda ident: guild if ident == 1 else None)
        db.set_setting("skill_resources:1:event-manager", json.dumps({"categoryId": 10, "allowPublic": False}))
        runtime = GamerHQSkillRuntime(bot)
        bot.skill_runtime = runtime
        load_external_skill_packages(runtime, ("event-manager",))
        await runtime.register_all()
        await runtime.install_skill(guild_id=1, skill_id="event-manager")
        await runtime.enable_skill(guild_id=1, skill_id="event-manager")

        def interaction():
            return SimpleNamespace(client=bot, guild=guild, user=member,
                response=SimpleNamespace(edit_message=AsyncMock(), send_message=AsyncMock(), defer=AsyncMock()),
                followup=SimpleNamespace(send=AsyncMock()), edit_original_response=AsyncMock())

        async def call(op, payload):
            return await runtime.call_management(guild_id=1, skill_id="event-manager",
                contract_id=f"event-manager.{op}.v1", payload=payload, actor_id=50)

        try:
            create = interaction()
            await open_editor(create)
            builder = create.followup.send.await_args.kwargs["view"]
            assert builder.draft["timezone"] == "Europe/Berlin"
            days = WeekdayView(builder)
            days.selected = {0, 2, 4}
            await days.apply_days.callback(interaction())
            builder.draft.update(name="Compact Raid", game="Arena", description="Practice", voiceEnabled=False)
            preview = interaction()
            await builder.preview.callback(preview)
            view = preview.edit_original_response.await_args.kwargs["view"]
            assert isinstance(view, EventPreviewView) and not view.confirm.disabled
            # No legacy persistence or per-occurrence resource creator may run.
            real_call, interrupted = event_manager.call, False
            async def interrupted_create(interaction, operation, payload):
                nonlocal interrupted
                result = await real_call(interaction, operation, payload)
                if operation == "create" and not interrupted:
                    interrupted = True
                    raise RuntimeError("Synthetic lost create response after commit")
                return result
            with patch.object(lfg, "persist_event_draft", side_effect=AssertionError("legacy write")), \
                    patch.object(lfg, "create_private_event_channel", side_effect=AssertionError("legacy resources")), \
                    patch.object(event_manager, "call", side_effect=interrupted_create):
                await view.confirm.callback(interaction())
                assert not builder.submitted
                await view.confirm.callback(interaction())
                await view.confirm.callback(interaction())
            rows = await call("list", {})
            assert len(rows["events"]) == 1
            event = rows["events"][0]
            assert event["config"]["weekdays"] == [0, 2, 4]
            assert event["config"]["game"] == "Arena"
            assert event["config"]["description"] == "Practice"
            original_revision = event["revision"]

            edit = interaction()
            await open_editor(edit, event["id"])
            editor = edit.followup.send.await_args.kwargs["view"]
            assert editor.revision == original_revision
            editor.draft["name"] = "Edited Compact Raid"
            preview = interaction()
            await editor.preview.callback(preview)
            edit_view = preview.edit_original_response.await_args.kwargs["view"]
            assert edit_view.confirm.label == "Save changes"
            await edit_view.confirm.callback(interaction())
            await call("reconcile", {"eventId": event["id"]})
            current = (await call("get", {"eventId": event["id"]}))["state"]
            assert current["config"]["name"] == "Edited Compact Raid"
            assert current["revision"] > original_revision
            assert current["chat"]["channelId"] == "100"
            assert len(resources.channels) == len(resources.messages) == 1
            assert guild.create_text_channel.await_count == 1
            assert len((await call("history", {"eventId": event["id"]}))["occurrences"]) > 1
            assert owns_events(1)
        finally:
            await runtime.close()

    asyncio.run(scenario())


def test_installed_skill_departure_transfers_owner_and_retires_native_area(resources):
    """Actual wheel, SQLite and trusted resource adapter; synthetic Discord."""
    import discord
    from unittest.mock import MagicMock

    async def scenario():
        guild = resources.guild
        successor = MagicMock(spec=discord.Member)
        successor.id, successor.guild = 60, guild
        guild.get_member.side_effect = {50: resources.member, 60: successor}.get
        bot = SimpleNamespace(guilds=[guild], get_guild=lambda ident: guild if ident == 1 else None)
        db.set_setting("skill_resources:1:event-manager", json.dumps({"categoryId": 10, "allowPublic": True}))
        runtime = GamerHQSkillRuntime(bot)
        load_external_skill_packages(runtime, ("event-manager",))
        await runtime.register_all()
        await runtime.install_skill(guild_id=1, skill_id="event-manager")
        await runtime.enable_skill(guild_id=1, skill_id="event-manager")
        async def call(op, payload, actor=50):
            return await runtime.call_management(guild_id=1, skill_id="event-manager",
                contract_id=f"event-manager.{op}.v1", payload=payload, actor_id=actor)
        try:
            draft = (await call("describe", {}))["defaultDraft"]
            draft.update(name="Departure Raid", visibility="public", kind="once", weekdays=[],
                         voiceEnabled=False, requestId="departure-raid", members="50")
            event = (await call("create", draft))["event"]
            payload = {"eventId": event["id"]}
            await call("reconcile", payload)
            channel = resources.channels[0]
            async def remove(**kwargs):
                resources.channels.remove(channel)
            channel.delete.side_effect = remove
            await call("attendance", {**payload, "action": "join"}, actor=60)
            await call("reconcile", payload)
            assert channel.test_overrides[successor].view_channel is True
            await call("attendance", {**payload, "action": "leave"})
            await call("reconcile", payload)
            current = (await call("get", payload))["state"]
            assert current["ownerId"] == "60"
            assert channel.test_overrides[resources.member].view_channel is None
            assert channel.test_overrides[guild.default_role].view_channel is False
            await call("attendance", {**payload, "action": "leave"}, actor=60)
            await call("reconcile", payload)
            await call("reconcile", payload)
            assert (await call("list", {}))["events"] == []
            state = (await call("get", payload))["state"]
            assert state["status"] == "deleted" and state["areaRetired"]
            assert not resources.channels
            channel.delete.assert_awaited_once()
            guild.create_text_channel.assert_awaited_once()
        finally:
            await runtime.close()
    asyncio.run(scenario())


def test_installed_event_scoped_voice_runtime_uses_one_owned_room_without_occurrence(resources):
    """Actual installed wheel, trusted Runtime and managed resource SQLite; no Gateway."""
    from datetime import date, timedelta
    from unittest.mock import MagicMock
    import discord

    async def scenario():
        guild, member = resources.guild, resources.member
        member.bot = False
        outsider = MagicMock(spec=discord.Member)
        outsider.id, outsider.guild, outsider.bot = 60, guild, False
        guild.get_member.side_effect = {50: member, 60: outsider}.get
        guild.fetch_member = AsyncMock(side_effect=lambda ident: {50: member, 60: outsider}[ident])

        def create(name, **kwargs):
            channel = MagicMock(spec=discord.VoiceChannel)
            channel.id, channel.guild, channel.category_id = 300, guild, 10
            channel.name, channel.members, channel.voice_states = name, [], {}
            channel.overwrites_for.return_value = discord.PermissionOverwrite()
            channel.set_permissions = AsyncMock()
            channel.edit = AsyncMock()
            resources.channels.append(channel)
            return channel

        guild.create_voice_channel = AsyncMock(side_effect=create)
        bot = SimpleNamespace(guilds=[guild], get_guild=lambda ident: guild if ident == 1 else None)
        db.set_setting("skill_resources:1:event-manager", json.dumps({"categoryId": 10, "allowPublic": False}))
        runtime = GamerHQSkillRuntime(bot)
        guild.unavailable = False
        now = 1000
        runtime.event_voice_observations.ready = lambda: True
        runtime.event_voice_observations.clock = lambda: now
        load_external_skill_packages(runtime, ("event-manager",))
        await runtime.register_all()
        if not any(api.id == "event-manager.event-voice-join.v1"
                   for api in runtime.registry.get("event-manager").manifest.management_apis.exposes):
            pytest.skip("Requires the event-scoped voice candidate wheel.")
        await runtime.install_skill(guild_id=1, skill_id="event-manager")
        await runtime.enable_skill(guild_id=1, skill_id="event-manager")

        async def call(op, payload, actor=50):
            return await runtime.call_management(guild_id=1, skill_id="event-manager",
                contract_id=f"event-manager.{op}.v1", payload=payload, actor_id=actor)

        try:
            draft = (await call("describe", {}))["defaultDraft"]
            assert draft["voiceEnabled"] is True
            draft.update(name="Future Raid", kind="once", weekdays=[],
                startDate=(date.today() + timedelta(days=60)).isoformat(),
                visibility="private", members="50", requestId="future-raid")
            created = (await call("create", draft))["event"]
            payload = {"eventId": created["id"], "eventRevision": created["revision"]}
            await call("reconcile", {"eventId": created["id"]})
            history = (await call("get", {"eventId": created["id"]}))["history"]
            assert history["occurrences"] == []
            guild.create_voice_channel.assert_not_awaited()

            from skill_runtime.runtime.management_router import SkillManagementError
            with pytest.raises(SkillManagementError):
                await call("event-voice-join", payload, actor=60)
            guild.create_voice_channel.assert_not_awaited()
            first = await call("event-voice-join", payload)
            again = await call("event-voice-join", payload)
            assert first["resourceKey"] == again["resourceKey"] == "voice:" + created["id"]
            assert first["channelId"] == again["channelId"] == "300"
            guild.create_voice_channel.assert_awaited_once()
            # services/event_voice_access.is_public reads exactly this stored shape.
            with db.connect() as conn:
                stored = json.loads(conn.execute("SELECT value_json FROM skill_storage WHERE skill_id='event-manager' "
                    "AND storage_key=?", ("event.v2:" + created["id"],)).fetchone()[0])
            assert (stored["status"], stored["config"]["visibility"]) == ("active", "private")
            assert guild.create_voice_channel.await_args.args[0] == "Future Raid"
            assert (await call("get", {"eventId": created["id"]}))["history"] == history
            assert len(resources.messages) == 1
            if any(api.id == "event-manager.event-voice-retire.v1"
                   for api in runtime.registry.get("event-manager").manifest.management_apis.exposes):
                room = guild.get_channel(300)
                room.delete = AsyncMock(side_effect=lambda **kw: resources.channels.remove(room))
                retire = {"eventId": created["id"], "channelId": "300"}
                with pytest.raises(PermissionError):
                    await call("event-voice-retire", retire)
                assert await call("event-voice-retire", retire, actor=None) == {"retired": False}
                room.voice_states, room.members = {50: object()}, [member]
                runtime.event_voice_observations.transition(guild, 50, None, room)
                room.voice_states, room.members = {}, []
                runtime.event_voice_observations.transition(guild, 50, room, None)
                now += 3
                assert await call("event-voice-retire", retire, actor=None) == {"retired": True}
                room.delete.assert_awaited_once()
                assert (await call("get", {"eventId": created["id"]}))["history"] == history
                assert len(resources.messages) == 1
        finally:
            await runtime.close()
    asyncio.run(scenario())
