"""Offline native moderator adapter regressions; no Discord I/O."""
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from cogs import lobby_moderation as mod
from skill_runtime import ManagementConflictError

ROW = {"eventId": "raid", "name": "Community Raid", "startAt": 2000000000,
       "eventRevision": 3, "occurrenceRevision": 5, "registered": 2, "capacity": 5,
       "status": "scheduled"}
PROOF = {**ROW, "actorId": "20", "reason": "Disruption", "retention": "Retain history."}
RESULT = {"eventId": "raid", "startAt": ROW["startAt"], "state": "cancelled", "synchronizationPending": True}


class LobbyModerationHostTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.settings = {"managed_channel:1:mod-commands": "100", "managed_category:1:staff": "200",
                         "lobby_moderation_board:1": "300"}
        self.settings_patch = patch.object(mod.db, "get_setting", side_effect=self.settings.get)
        self.settings_patch.start()
        self.addCleanup(self.settings_patch.stop)

    def interaction(self, actor_id=20, *, guild_id=1, contracts=None):
        guild = SimpleNamespace(id=guild_id, owner_id=10, me=SimpleNamespace(id=999))
        actor = MagicMock(spec=discord.Member)
        actor.id, actor.guild, actor.bot = actor_id, guild, False
        actor.guild_permissions = discord.Permissions.none()
        channel = MagicMock(spec=discord.TextChannel)
        channel.id, channel.guild, channel.category_id = 100, guild, 200
        channel.mention = "<#100>"
        guild.fetch_channel = AsyncMock(return_value=channel)
        guild.fetch_member = AsyncMock(return_value=actor)
        names = mod.OPERATIONS if contracts is None else contracts
        manifest = SimpleNamespace(management_apis=SimpleNamespace(exposes=[
            SimpleNamespace(id=f"event-manager.{name}.v1") for name in names]))
        runtime = SimpleNamespace(registry=SimpleNamespace(contains=lambda _: True,
            get=lambda _: SimpleNamespace(manifest=manifest)), call_management=AsyncMock())
        message = SimpleNamespace(id=300, author=guild.me, guild=guild, channel=channel,
            content=mod.CONTENT, embeds=[], attachments=[], components=[
                SimpleNamespace(children=[SimpleNamespace(custom_id=mod.ENTRY_ID)])])
        return SimpleNamespace(guild=guild, user=actor, channel=channel, message=message,
            client=SimpleNamespace(skill_runtime=runtime),
            response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock(),
                edit_message=AsyncMock(), send_modal=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()), edit_original_response=AsyncMock())

    async def test_native_startup_restores_shared_moderator_entry_for_existing_boards(self):
        from cogs import event_manager
        from services.tenant_routing import GuildViewStore

        # A fresh dispatcher has no message-specific view from publication.
        # Run the actual native extension setup, not the legacy LobbyAdmin cog.
        store = GuildViewStore(SimpleNamespace())
        routes = SimpleNamespace(store=SimpleNamespace(primary_guild=1),
                                 interaction=MagicMock(side_effect=lambda _: nullcontext()))
        bot = SimpleNamespace(guild_routes=routes, add_view=store.add_view,
                              add_cog=AsyncMock())
        await event_manager.setup(bot)
        entries = [view for view in store.persistent_views
                   if any(item.custom_id == mod.ENTRY_ID for item in view.children)]
        assert len(entries) == 1
        view = entries[0]
        assert view.timeout is None and view._gamerhq_shared_entry
        bot.add_cog.assert_awaited_once()
        assert isinstance(bot.add_cog.await_args.args[0], event_manager.EventManager)
        admins = [item for item in store.persistent_views
                  if any(child.custom_id == "gamerhq:lobby_admin:open" for child in item.children)]
        assert len(admins) == 1
        assert admins[0].timeout is None and admins[0]._gamerhq_shared_entry

        self.settings.update({"managed_channel:2:mod-commands": "100",
                              "managed_category:2:staff": "200",
                              "lobby_moderation_board:2": "300"})

        async def click(interaction):
            interaction.guild_id = interaction.guild.id
            interaction.client.guild_routes = routes
            interaction.message.interaction_metadata = None
            interaction.data = {"custom_id": mod.ENTRY_ID,
                                "component_type": discord.ComponentType.button.value}
            # Capture the item selected by the real store, then await the
            # actual scoped scheduled callback deterministically.
            with patch.object(view, "_dispatch_item") as dispatch:
                store.dispatch_view(discord.ComponentType.button.value,
                                    mod.ENTRY_ID, interaction)
                dispatch.assert_called_once()
                item, routed = dispatch.call_args.args
                assert routed is interaction
            await view._scheduled_task(item, routed)

        for guild_id in (1, 2):
            interaction = self.interaction(guild_id=guild_id)
            with patch.object(mod, "moderator_call",
                              AsyncMock(return_value={"lobbies": [ROW]})) as api:
                await click(interaction)
                interaction.response.defer.assert_awaited_once_with(ephemeral=True)
                api.assert_awaited_once_with(interaction, "lobby-list", {})
                assert interaction.followup.send.await_args.kwargs["ephemeral"] is True
                routes.interaction.assert_called_with(interaction)

        wrong_board = self.interaction()
        wrong_board.message.id = 301
        with patch.object(mod, "moderator_call", AsyncMock()) as api:
            await click(wrong_board)
            api.assert_not_awaited()
            assert wrong_board.followup.send.await_args.kwargs["ephemeral"] is True

        revoked = self.interaction()
        with patch.object(mod, "moderator_call",
                          AsyncMock(side_effect=PermissionError("role removed"))) as api:
            await click(revoked)
            api.assert_awaited_once_with(revoked, "lobby-list", {})
            assert revoked.followup.send.await_args.kwargs["ephemeral"] is True
            assert "unavailable" in revoked.followup.send.await_args.args[0]

    def test_generic_board_requires_exact_mapping_message_and_author(self):
        interaction = self.interaction()
        assert mod.entry_matches(interaction)
        interaction.message.id = 301
        assert not mod.entry_matches(interaction)
        interaction.message.id = 300
        interaction.message.author = SimpleNamespace(id=1000)
        assert not mod.entry_matches(interaction)
        interaction.message.author = interaction.guild.me
        interaction.message.channel = SimpleNamespace(id=101)
        assert not mod.entry_matches(interaction)
        interaction.message.channel = interaction.channel
        interaction.channel.category_id = None
        self.settings.pop("managed_category:1:staff")
        assert not mod.bound_channel(interaction)
        assert not mod.entry_matches(self.interaction(guild_id=2))

    async def test_native_authority_and_contract_gate_no_legacy_sql_or_generic_mutation(self):
        interaction = self.interaction()
        with patch.object(mod, "owns_events", return_value=True), \
             patch("cogs.event_manager.call", AsyncMock(return_value={"lobbies": [ROW]})) as api:
            assert await mod.moderator_call(interaction, "lobby-list", {}) == {"lobbies": [ROW]}
            api.assert_awaited_once_with(interaction, "lobby-list", {})
            for operation in ("update", "delete", "reconcile", "official-reassign"):
                with self.assertRaises(PermissionError):
                    await mod.moderator_call(interaction, operation, {})
            for missing in mod.OPERATIONS:
                with self.assertRaises(ValueError):
                    await mod.moderator_call(self.interaction(contracts=mod.OPERATIONS - {missing}), "lobby-list", {})
            interaction.channel.id = 101
            with self.assertRaises(PermissionError):
                await mod.moderator_call(interaction, "lobby-list", {})
            api.assert_awaited_once()
        with patch.object(mod, "owns_events", return_value=False), \
             patch("cogs.event_manager.call", AsyncMock()) as api:
            with self.assertRaises(ValueError):
                await mod.moderator_call(self.interaction(), "lobby-list", {})
            api.assert_not_awaited()

    async def test_private_redacted_overview_and_pagination(self):
        interaction = self.interaction()
        rows = [{**ROW, "eventId": str(i), "name": f"Raid {i}", "token": "private-token",
                 "ownerId": "hidden-owner", "answers": {"q": "secret-answer"}}
                for i in range(8)]
        with patch.object(mod, "moderator_call", AsyncMock(return_value={"lobbies": rows})):
            await mod.open_list(interaction, 99)
        sent = interaction.followup.send.await_args
        assert sent.kwargs["ephemeral"] is True
        assert "Page 2/2" in sent.args[0]
        assert "Raid 6" in sent.args[0] and "Raid 7" in sent.args[0]
        for secret in ("private-token", "hidden-owner", "secret-answer"):
            assert secret not in sent.args[0]
        assert len(sent.kwargs["view"].children[0].options) == 2

    async def test_confirm_rejects_foreign_actor_guild_expired_or_revoked(self):
        interaction = self.interaction()
        for other in (self.interaction(21), self.interaction(guild_id=2)):
            view = mod.ModeratorClose(interaction, PROOF)
            with patch.object(mod, "moderator_call", AsyncMock()) as api:
                await view.confirm.callback(other)
                api.assert_not_awaited()
        view = mod.ModeratorClose(interaction, PROOF)
        view.expires = 0
        with patch.object(mod, "moderator_call", AsyncMock()) as api:
            await view.confirm.callback(interaction)
            api.assert_not_awaited()
        for error in (PermissionError("role removed"), ManagementConflictError("stale revision")):
            view = mod.ModeratorClose(interaction, PROOF)
            with patch.object(mod, "moderator_call", AsyncMock(side_effect=error)) as api, \
                 patch.object(mod, "synchronize_closed_lobby", AsyncMock()) as sync:
                await view.confirm.callback(interaction)
                api.assert_awaited_once_with(interaction, "lobby-close-confirm",
                                             {"preview": PROOF, "confirmed": True})
                sync.assert_not_awaited()
                await view.confirm.callback(interaction)
                api.assert_awaited_once()

    async def test_only_exact_committed_closure_reconciles_and_refreshes(self):
        interaction = self.interaction()
        runtime = interaction.client.skill_runtime
        with patch("cogs.event_manager.require_event_ready", AsyncMock()) as ready, \
             patch("services.public_event_cards.sync", AsyncMock()) as cards:
            for wrong in ({**RESULT, "eventId": "other"}, {**RESULT, "startAt": 10},
                          {**RESULT, "state": "active"}, {**RESULT, "synchronizationPending": False}):
                with self.assertRaises(ValueError):
                    await mod.synchronize_closed_lobby(interaction, wrong, PROOF)
            runtime.call_management.assert_not_awaited()
            ready.assert_not_awaited()
            await mod.synchronize_closed_lobby(interaction, RESULT, PROOF)
            runtime.call_management.assert_awaited_once_with(guild_id=1, skill_id="event-manager",
                contract_id="event-manager.reconcile.v1", payload={"eventId": "raid"})
            cards.assert_awaited_once_with(runtime, interaction.guild, only_event_id="raid")

    async def test_confirm_success_is_single_use_and_sync_failure_does_not_repeat_close(self):
        interaction = self.interaction()
        view = mod.ModeratorClose(interaction, PROOF)
        with patch.object(mod, "moderator_call", AsyncMock(return_value=RESULT)) as api, \
             patch.object(mod, "synchronize_closed_lobby", AsyncMock(side_effect=TimeoutError)) as sync:
            await view.confirm.callback(interaction)
            assert "synchronization may be pending" in interaction.edit_original_response.await_args.kwargs["content"]
            await view.confirm.callback(interaction)
            api.assert_awaited_once()
            sync.assert_awaited_once()

    async def test_setup_fresh_admin_denial_and_explicit_reconfirmation(self):
        interaction = self.interaction()
        with patch.object(mod, "owns_events", return_value=True), \
             patch("cogs.lobby_admin.current_admin", AsyncMock(side_effect=ValueError)), \
             patch.object(mod, "upsert_fixed_message", AsyncMock()) as publish:
            await mod.open_setup(interaction)
            interaction.guild.fetch_channel.assert_not_awaited()
            publish.assert_not_awaited()
        proof = (1, 20, "channel-wire", "parent-wire", {"role_id": 60}, None)
        for changed in (True, False):
            with patch.object(mod, "setup_snapshot", AsyncMock(return_value=(interaction.channel,
                    (*proof[:-1], "changed") if changed else proof))), \
                 patch.object(mod, "upsert_fixed_message", AsyncMock()) as publish:
                view = mod.PublishConfirm(proof)
                await view.confirm.callback(interaction)
                if changed:
                    publish.assert_not_awaited()
                else:
                    publish.assert_awaited_once()
                    assert publish.await_args.kwargs["setting_key"] == "lobby_moderation_board:1"
                    assert publish.await_args.kwargs["content"] == mod.CONTENT
                await view.confirm.callback(interaction)
                assert publish.await_count == int(not changed)


    async def test_close_recovery_does_not_require_new_public_event_publication_permission(self):
        interaction = self.interaction()
        with patch.object(mod, "owns_events", return_value=True), \
             patch("cogs.event_manager.require_event_ready", AsyncMock()) as ready, \
             patch("cogs.event_manager.call", AsyncMock(return_value=PROOF)) as api:
            payload = {key: PROOF[key] for key in ("eventId", "startAt", "eventRevision", "occurrenceRevision", "reason")}
            assert await mod.moderator_call(interaction, "lobby-close-preview", payload) == PROOF
            ready.assert_awaited_once_with(interaction, recovery=True)
            api.assert_awaited_once_with(interaction, "lobby-close-preview", payload)


    async def test_native_admin_hub_routes_independently_to_events_and_cleanup(self):
        from cogs import lobby_admin
        interaction = self.interaction(actor_id=10)
        cog = SimpleNamespace(navigate=AsyncMock(), cleanup_picker=AsyncMock())
        interaction.client.get_cog = MagicMock(return_value=cog)
        with patch("hosts.gamerhq.event_cutover.owns_events", return_value=True), \
             patch("database.tenants.require_guild") as tenant, \
             patch.object(lobby_admin, "overview") as legacy:
            await lobby_admin.open_overview(interaction)
            legacy.assert_not_called()
            interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
            hub = interaction.edit_original_response.await_args.kwargs["view"]
            assert isinstance(hub, lobby_admin.NativeAdminHub)
            await hub.all_events.callback(interaction)
            cog.navigate.assert_awaited_once_with(interaction, "manage", ignore_channel=True, server=True)
            await hub.deleted_events.callback(interaction)
            cog.cleanup_picker.assert_awaited_once_with(interaction)
            assert interaction.guild.fetch_member.await_count == 3
            assert tenant.call_count == 3
            interaction.client.skill_runtime.call_management.assert_not_awaited()

    async def test_native_admin_hub_denies_ordinary_revoked_and_foreign_actor(self):
        from cogs import lobby_admin
        ordinary = self.interaction()
        ordinary.client.get_cog = MagicMock()
        await lobby_admin.open_native_overview(ordinary)
        ordinary.response.defer.assert_not_awaited()
        ordinary.client.get_cog.assert_not_called()

        actor = self.interaction(actor_id=40)
        actor.user.guild_permissions = discord.Permissions(administrator=True)
        revoked = MagicMock(spec=discord.Member)
        revoked.id, revoked.guild, revoked.bot = 40, actor.guild, False
        revoked.guild_permissions = discord.Permissions.none()
        actor.guild.fetch_member.return_value = revoked
        actor.client.get_cog = MagicMock()
        hub = lobby_admin.NativeAdminHub(1, 40)
        with patch("hosts.gamerhq.event_cutover.owns_events", return_value=True), \
             patch("database.tenants.require_guild"):
            await hub.all_events.callback(actor)
        actor.client.get_cog.assert_not_called()
        actor.followup.send.assert_awaited_once()
        foreign = self.interaction(actor_id=40, guild_id=2)
        foreign.user.guild_permissions = discord.Permissions(administrator=True)
        await hub.deleted_events.callback(foreign)
        foreign.response.defer.assert_not_awaited()
        foreign.guild.fetch_member.assert_not_awaited()

    async def test_native_admin_hub_requires_native_authority_and_current_identity(self):
        from cogs import lobby_admin
        interaction = self.interaction(actor_id=10)
        interaction.client.get_cog = MagicMock()
        with patch("hosts.gamerhq.event_cutover.owns_events", return_value=False), \
             patch("database.tenants.require_guild"):
            await lobby_admin.open_native_overview(interaction)
        interaction.client.get_cog.assert_not_called()
        assert interaction.edit_original_response.await_args.kwargs["view"] is None

    async def test_moderator_private_overview_only_offers_admin_hub_to_admin(self):
        from cogs import lobby_admin
        owner = self.interaction(actor_id=10)
        member = self.interaction()
        view = mod.ModeratorList(owner, [], 0, 1)
        buttons = [item for item in view.children if getattr(item, "label", "") == "Admin Event Management"]
        assert len(buttons) == 1
        assert all(getattr(item, "label", "") != "Admin Event Management"
                   for item in mod.ModeratorList(member, [], 0, 1).children)
        with patch.object(lobby_admin, "current_admin", AsyncMock(side_effect=ValueError)), \
             patch("hosts.gamerhq.event_cutover.owns_events", return_value=True), \
             patch("database.tenants.require_guild"):
            await buttons[0].callback(owner)
        assert owner.edit_original_response.await_args.kwargs["view"] is None
