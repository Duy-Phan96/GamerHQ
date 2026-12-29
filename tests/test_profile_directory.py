"""Profile V2 acceptance: real temporary SQLite plus exact Discord message fakes."""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

import test_onboarding as fixtures
from cogs import profile_editor as editor
from cogs.profile_editor import AboutModal
from database import db, member_profiles as store, tenants
from services import member_profile_service as projection
from services import onboarding_service as onboarding
from services import profile_directory_service as directory
from services import profile_directory_policy as policy
from services.tenant_routing import event_guild
from services.server_service import ServerMessageError


def not_found(code):
    return discord.NotFound(SimpleNamespace(status=404, reason="Not Found"),
                            {"code": code, "message": "unknown"})


def unavailable():
    return discord.HTTPException(SimpleNamespace(status=503, reason="Unavailable"), "lost response")


class Card(fixtures.FakeMessage):
    components = ()

    async def edit(self, *, embed, view, allowed_mentions):
        self.edits += 1
        self.components = [SimpleNamespace(children=view.children)] if view else ()
        self.embeds = [embed]
        assert allowed_mentions.to_dict() == {"parse": []}
        return self


class DirectoryChannel(fixtures.FakeChannel):
    __class__ = discord.TextChannel

    def permissions_for(self, target):
        if target == self.guild.me:
            rights = discord.Permissions(view_channel=True, read_message_history=True,
                                         send_messages=True, embed_links=True)
        else:
            rights = discord.Permissions(view_channel=True, read_message_history=True)
        for principal in (self.guild.default_role, target):
            overwrite = self.overwrites_for(principal)
            allow, deny = overwrite.pair()
            rights.handle_overwrite(allow.value, deny.value)
        return rights

    async def send(self, *, embed, view, allowed_mentions):
        assert allowed_mentions.to_dict() == {"parse": []}
        self.sends += 1
        self.guild.sequence += 1
        message = Card(self, self.guild.sequence, embeds=[embed], author=self.guild.me.id)
        message.components = [SimpleNamespace(children=view.children)] if view else ()
        self.messages[message.id] = message
        return message

    async def fetch_message(self, mid):
        if mid not in self.messages:
            raise not_found(10008)
        return self.messages[mid]


class DirectoryTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp

    async def asyncSetUp(self):
        old = self.intro
        self.guild.text_channels.remove(old)
        self.intro = DirectoryChannel(self.guild, "🪪・membercards", self.community, old.id)
        self.guild.text_channels.append(self.intro)
        self.guild.me.guild = self.guild
        self.guild.me.bot = True
        self.intro.overwrites = policy.directory_overwrites(self.intro)
        db.set_setting(f"managed_channel:{self.guild.id}:membercards", self.intro.id)
        db.set_setting(f"managed_category:{self.guild.id}:community", self.community.id)
        self.member = self.make_member(42)
        self.other = self.make_member(43)
        self.guild.members = [self.member, self.other]
        self.interaction = self.make_interaction(self.member)

    def make_member(self, ident):
        member = MagicMock(spec=discord.Member)
        member.id, member.guild, member.bot = ident, self.guild, False
        member.display_name = "Player @everyone"
        member.joined_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        member.display_avatar = SimpleNamespace(url="https://example.invalid/avatar.png")
        member.roles = [self.guild.default_role, self.guild.custom]
        return member

    def make_interaction(self, member):
        return SimpleNamespace(
            guild=self.guild, user=member,
            client=SimpleNamespace(guild_routes=None, legacy_guild_id=self.guild.id),
            response=SimpleNamespace(is_done=lambda: False, send_message=AsyncMock()),
        )

    async def draft(self, text="Hello!"):
        record = await directory.open_draft(self.interaction)
        return await directory.save_text(self.interaction, record,
                                         {"about": text, "interests": "Games", "looking_for": ""})

    async def publish(self, record):
        embed, cid, confirmation = await directory.preview(self.interaction, record)
        await directory.publish(self.interaction, record, cid, confirmation)
        return store.get(self.guild.id, self.member.id), embed

    async def test_preview_private_edit_same_card_withdraw_and_delete_draft(self):
        record = await self.draft("Hi @everyone <@123> **bold**")
        embed, cid, approval = await directory.preview(self.interaction, record)
        self.assertEqual(self.intro.sends, 0)
        self.assertEqual(store.get(self.guild.id, self.member.id), record)
        self.assertNotIn("@everyone", str(embed.to_dict()))
        self.assertNotIn("<@123>", str(embed.to_dict()))
        self.assertEqual([f.name for f in embed.fields], ["About Me", "Interests", "Member Since"])
        await directory.publish(self.interaction, record, cid, approval)
        record = store.get(self.guild.id, self.member.id)
        card = self.intro.messages[record["message_id"]]
        self.assertEqual(directory.digest(card.embeds[0]), approval)
        self.assertEqual(record["consent_digest"], approval)
        previous = card.embeds[0].to_dict()
        record = await directory.save_text(self.interaction, record, {
            "about": "new private information", "interests": "", "looking_for": "",
        })
        self.assertEqual(card.embeds[0].to_dict(), previous)
        updated, _ = await self.publish(record)
        self.assertEqual(updated["message_id"], card.id)
        self.assertEqual((self.intro.sends, card.edits), (1, 1))
        await directory.withdraw(self.interaction, updated)
        record = store.get(self.guild.id, self.member.id)
        self.assertEqual(record["state"], "draft")
        self.assertEqual(record["about"], "new private information")
        self.assertNotIn(card.id, self.intro.messages)
        record = await directory.delete_draft(self.interaction, record)
        self.assertEqual(record["about"], "")
        self.assertEqual(record["public_fields"], "")

    async def test_card_shows_gaming_fields_and_stale_native_consent(self):
        with patch.object(projection, "_member_games", return_value=("A", "B")), \
                patch.object(projection, "_managed_profile_values", return_value=("PC",)):
            record = await self.draft()
            embed, cid, approval = await directory.preview(self.interaction, record)
            self.assertIn("A, B", str(embed.to_dict()))
            self.assertIn("PC", str(embed.to_dict()))
            self.assertIn("Member Since", str(embed.to_dict()))
            # A native change after the preview invalidates the consent.
            with patch.object(projection, "_member_games", return_value=("C",)):
                with self.assertRaises(directory.DirectoryError):
                    await directory.publish(self.interaction, record, cid, approval)
            self.assertEqual(self.intro.sends, 0)

    async def test_stale_foreign_actor_and_concurrent_confirmation(self):
        record = await self.draft()
        _, cid, approval = await directory.preview(self.interaction, record)
        with self.assertRaises(store.ProfileConflict):
            await directory.publish(self.make_interaction(self.other), record, cid, approval)
        results = await asyncio.gather(
            directory.publish(self.interaction, record, cid, approval),
            directory.publish(self.interaction, record, cid, approval), return_exceptions=True)
        self.assertEqual(sum(result is None for result in results), 1)
        self.assertEqual(sum(isinstance(result, store.ProfileConflict) for result in results), 1)
        self.assertEqual(self.intro.sends, 1)

    async def test_lost_create_never_retried_and_departure_scrubs(self):
        record = await self.draft()
        _, cid, approval = await directory.preview(self.interaction, record)
        actual_send = self.intro.send

        async def lost(**kwargs):
            await actual_send(**kwargs)
            raise unavailable()

        with patch.object(self.intro, "send", side_effect=lost):
            with self.assertRaises(directory.DirectoryError):
                await directory.publish(self.interaction, record, cid, approval)
            record = store.get(self.guild.id, self.member.id)
            self.assertEqual(record["state"], "review")
            self.assertIsNone(record["message_id"])
            with self.assertRaises(directory.DirectoryError):
                await directory.preview(self.interaction, record)
            with self.assertRaises(directory.DirectoryError):
                await directory.withdraw(self.interaction, record)
        await directory.departure(self.guild, self.member.id)
        record = store.get(self.guild.id, self.member.id)
        self.assertEqual(record["about"], "")
        self.assertEqual(record["state"], "review")
        self.assertEqual(self.intro.sends, 1)

    async def test_lost_edit_or_delete_reconciles_only_exact_known_message(self):
        record, _ = await self.publish(await self.draft())
        card = self.intro.messages[record["message_id"]]
        _, cid, approval = await directory.preview(self.interaction, record)
        with patch.object(card, "edit", side_effect=unavailable()):
            with self.assertRaises(directory.DirectoryError):
                await directory.publish(self.interaction, record, cid, approval)
        record = store.get(self.guild.id, self.member.id)
        self.assertEqual(record["state"], "review")
        self.assertEqual(record["message_id"], card.id)
        real_delete = card.delete

        async def lost_delete():
            await real_delete()
            raise unavailable()

        with patch.object(card, "delete", side_effect=lost_delete):
            with self.assertRaises(directory.DirectoryError):
                await directory.withdraw(self.interaction, record)
        record = store.get(self.guild.id, self.member.id)
        self.assertEqual(record["state"], "review")
        await directory.withdraw(self.interaction, record)
        self.assertEqual(store.get(self.guild.id, self.member.id)["state"], "draft")
        self.assertEqual(self.intro.sends, 1)

    async def test_external_delete_recreate_and_lost_replacement_no_old_binding(self):
        record, _ = await self.publish(await self.draft())
        await self.intro.messages[record["message_id"]].delete()
        second, _ = await self.publish(record)
        self.assertNotEqual(second["message_id"], record["message_id"])
        await self.intro.messages[second["message_id"]].delete()
        _, cid, approval = await directory.preview(self.interaction, second)
        with patch.object(self.intro, "send", side_effect=unavailable()):
            with self.assertRaises(directory.DirectoryError):
                await directory.publish(self.interaction, second, cid, approval)
        self.assertIsNone(store.get(self.guild.id, self.member.id)["message_id"])

    async def test_wrong_message_or_remapped_directory_never_mutated(self):
        record, _ = await self.publish(await self.draft())
        card = self.intro.messages[record["message_id"]]
        card.author.id = 123
        with self.assertRaises(directory.DirectoryError):
            await directory.withdraw(self.interaction, record)
        self.assertFalse(card.deleted)
        card.author.id = self.guild.me.id
        db.set_setting(f"managed_channel:{self.guild.id}:membercards", self.intro.id + 100)
        with self.assertRaises(directory.DirectoryError):
            await directory.withdraw(self.interaction, record)
        self.assertFalse(card.deleted)

    async def test_member_departure_scrubs_and_rejoin_never_republishes(self):
        record, _ = await self.publish(await self.draft())
        await directory.departure(self.guild, self.member.id,
                                  expected_epoch=record["membership_epoch"])
        self.assertEqual(self.intro.messages, {})
        record = store.get(self.guild.id, self.member.id)
        self.assertIsNone(record["membership_epoch"])
        self.assertEqual((record["about"], record["interests"], record["public_fields"]), ("", "", ""))
        self.member.joined_at = datetime(2026, 12, 2, tzinfo=timezone.utc)
        reopened = await directory.open_draft(self.interaction)
        self.assertEqual(reopened["state"], "draft")
        self.assertEqual(self.intro.sends, 1)
        self.assertEqual(event_guild("on_raw_member_remove", [SimpleNamespace(guild_id=1)]), 1)

    async def test_private_or_writable_directory_refuses_publication(self):
        record = await self.draft()
        self.intro.overwrites[self.guild.custom] = discord.PermissionOverwrite(send_messages=True)
        with self.assertRaises(ServerMessageError) as writable:
            await directory.preview(self.interaction, record)
        self.assertIn("ordinary", str(writable.exception))
        self.intro.overwrites[self.guild.custom].send_messages = False
        self.community.overwrites[self.guild.default_role] = discord.PermissionOverwrite(view_channel=False)
        with self.assertRaises(ServerMessageError) as private:
            await directory.preview(self.interaction, record)
        self.assertIn("Private directory", str(private.exception))
        self.assertEqual(self.intro.sends, 0)

    async def test_definitive_forbidden_does_not_leave_ambiguous_create(self):
        record = await self.draft()
        _, cid, approval = await directory.preview(self.interaction, record)
        denied = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "denied")
        with patch.object(self.intro, "send", side_effect=denied):
            with self.assertRaises(directory.DirectoryError):
                await directory.publish(self.interaction, record, cid, approval)
        record = store.get(self.guild.id, self.member.id)
        self.assertEqual((record["state"], record["channel_id"], record["message_id"]), ("draft", None, None))
        await self.publish(record)
        self.assertEqual(self.intro.sends, 1)

    async def test_restart_pending_known_edit_can_explicitly_withdraw_exact_card(self):
        record, _ = await self.publish(await self.draft())
        _, cid, approval = await directory.preview(self.interaction, record)
        store.start_publish(record, cid, approval)
        current = await directory.open_draft(self.interaction)
        with self.assertRaises(directory.DirectoryError):
            await directory.preview(self.interaction, current)
        await directory.withdraw(self.interaction, current)
        self.assertEqual(store.get(self.guild.id, self.member.id)["state"], "draft")
        self.assertEqual(self.intro.messages, {})

    async def test_directory_policy_preserves_custom_restrictions_and_staff(self):
        staff = self.guild.mod
        self.intro.overwrites[staff] = discord.PermissionOverwrite(manage_messages=True, send_messages=True)
        self.intro.overwrites[self.guild.custom] = discord.PermissionOverwrite(
            view_channel=False, send_messages=True, create_private_threads=True, attach_files=False
        )
        expected = policy.directory_overwrites(self.intro)
        self.assertEqual(expected[staff], self.intro.overwrites[staff])
        self.assertFalse(expected[self.guild.custom].view_channel)
        self.assertFalse(expected[self.guild.custom].attach_files)
        self.assertFalse(expected[self.guild.custom].send_messages)
        self.assertFalse(expected[self.guild.custom].create_private_threads)
        self.assertTrue(expected[self.guild.me].embed_links)

    async def test_restore_policy_and_conflicting_mapping_fail_closed(self):
        from services.channel_change_service import safe_rights
        blank = SimpleNamespace(guild=self.guild, id=0, name="adopted-directory",
                                category=self.community, overwrites={},
                                overwrites_for=lambda _: discord.PermissionOverwrite())
        rights = safe_rights(blank, "membercards")
        self.assertFalse(rights[self.guild.default_role].send_messages_in_threads)
        self.assertTrue(rights[self.guild.me].embed_links)
        record = await self.draft()
        db.set_setting(f"managed_channel:{self.guild.id}:other", self.intro.id)
        with self.assertRaises(ServerMessageError):
            await directory.preview(self.interaction, record)
        self.assertEqual(self.intro.sends, 0)

    async def test_private_ui_owner_bound_and_marker_excludes_legacy_cleanup(self):
        record = await self.draft("introduce yourself gamerhq")
        modal = AboutModal(record)
        self.assertFalse(await modal.interaction_check(self.make_interaction(self.other)))
        record, _ = await self.publish(record)
        card = self.intro.messages[record["message_id"]]
        card.pinned = True
        # Even adversarial native display titles cannot trigger legacy cleanup.
        card.embeds[0].title = "introduce yourself gamerhq"
        self.assertEqual(await onboarding.remove_obsolete_pins(self.intro), [])
        self.assertFalse(card.deleted)

    async def test_pending_restart_and_separate_draft_deletion(self):
        record = await self.draft()
        _, cid, approval = await directory.preview(self.interaction, record)
        store.start_publish(record, cid, approval)
        current = await directory.open_draft(self.interaction)
        self.assertEqual(current["state"], "publishing")
        with self.assertRaises(directory.DirectoryError):
            await directory.preview(self.interaction, current)
        current = await directory.delete_draft(self.interaction, current)
        self.assertEqual((current["state"], current["about"]), ("review", ""))
        self.assertEqual(self.intro.sends, 0)


    def ui_interaction(self, member=None):
        interaction = self.make_interaction(member or self.member)
        state = {"done": False}

        async def respond(*args, **kwargs):
            state["done"] = True

        interaction.response = SimpleNamespace(
            is_done=lambda: state["done"], send_message=AsyncMock(side_effect=respond),
            send_modal=AsyncMock(side_effect=respond), defer=AsyncMock(side_effect=respond),
            edit_message=AsyncMock(side_effect=respond))
        interaction.followup = SimpleNamespace(send=AsyncMock())
        return interaction

    async def test_update_profile_opens_about_me_directly(self):
        interaction = self.ui_interaction()
        await editor.open_editor(interaction)
        modal = interaction.response.send_modal.call_args.args[0]
        self.assertIsInstance(modal, AboutModal)
        interaction.followup.send.assert_not_called()

    async def test_update_profile_saves_and_refreshes_card_without_confirm(self):
        record = await directory.open_draft(self.interaction)
        modal = AboutModal(record)
        for key, value in (("about", "Hello cards"), ("interests", "RPGs"), ("looking_for", "")):
            modal.inputs[key]._value = value
        interaction = self.ui_interaction()
        await modal.on_submit(interaction)
        self.assertIn("Saved", interaction.followup.send.call_args.args[0])
        self.assertEqual(self.intro.sends, 1)
        record = store.get(self.guild.id, self.member.id)
        card = self.intro.messages[record["message_id"]]
        self.assertIn("Hello cards", str(card.embeds[0].to_dict()))
        # Saving again edits the same card; nothing new is posted.
        modal = AboutModal(record)
        for key, value in (("about", "Changed"), ("interests", ""), ("looking_for", "")):
            modal.inputs[key]._value = value
        await modal.on_submit(self.ui_interaction())
        self.assertEqual((self.intro.sends, card.edits), (1, 1))

    async def test_automatic_card_for_member_without_text_and_unchanged_is_noop(self):
        self.assertEqual(await directory.sync_card(self.guild, self.member.id), "created")
        self.assertEqual(self.intro.sends, 1)
        self.assertEqual(await directory.sync_card(self.guild, self.member.id), "unchanged")
        record = store.get(self.guild.id, self.member.id)
        card = self.intro.messages[record["message_id"]]
        self.assertEqual((self.intro.sends, card.edits), (1, 0))
        self.assertIn("Member Since", str(card.embeds[0].to_dict()))
        self.assertTrue(card.embeds[0].description.startswith(f"<@{self.member.id}>"))
        # The mention is the name; no second plain-text title (owner feedback 2026-12-17).
        self.assertIsNone(card.embeds[0].title)
        # No technical footer (owner wish 2026-12-17); the card stays protected.
        self.assertIsNone(card.embeds[0].footer.text)
        from services.profile_directory_policy import MARKER_PREFIX, protected_profile_message
        self.assertTrue(protected_profile_message(card))
        self.assertTrue(directory.is_card(card.embeds[0], record))
        # A legacy card with the old marker footer is still recognised and updated.
        legacy = card.embeds[0].copy()
        legacy.set_footer(text=MARKER_PREFIX + record["marker"])
        self.assertTrue(directory.is_card(legacy, record))
        legacy.set_footer(text=MARKER_PREFIX + "other")
        self.assertFalse(directory.is_card(legacy, record))
        # A deleted card is recreated once on the next sync.
        del self.intro.messages[card.id]
        self.assertEqual(await directory.sync_card(self.guild, self.member.id), "created")
        self.assertEqual(self.intro.sends, 2)

    async def test_buttons_are_kept_current_on_existing_cards(self):
        from services import progression_appreciation as bridge
        contact = ["https://discord.com/users/42", "gamerhq:say-hi:42"]

        def buttons():
            return [item.custom_id or item.url for row in card.components for item in row.children]
        self.assertEqual(await directory.sync_card(self.guild, self.member.id), "created")
        card = self.intro.messages[store.get(self.guild.id, self.member.id)["message_id"]]
        self.assertEqual(buttons(), contact)
        self.assertEqual(await directory.sync_card(self.guild, self.member.id), "unchanged")
        card.components = []  # a card from before these buttons
        self.assertEqual(await directory.sync_card(self.guild, self.member.id), "updated")
        self.assertEqual(buttons(), contact)
        db.set_setting(bridge.activation_key(self.guild.id), "1760000000")
        self.assertEqual(await directory.sync_card(self.guild, self.member.id), "updated")
        self.assertEqual(buttons(), [*contact, "gamerhq:profile-thanks:42"])
        self.assertEqual(await directory.sync_card(self.guild, self.member.id), "unchanged")
        db.set_setting(bridge.activation_key(self.guild.id), "")
        self.assertEqual(await directory.sync_card(self.guild, self.member.id), "updated")
        self.assertEqual(buttons(), contact)
        self.assertEqual(self.intro.sends, 1)

    async def test_preview_member_card_is_private_and_links_live_card(self):
        interaction = self.ui_interaction()
        await editor.open_membercard(interaction)
        args, kwargs = interaction.followup.send.call_args
        self.assertTrue(kwargs["ephemeral"])
        self.assertIn("open in #membercards", args[0])
        self.assertIn("Update Profile", args[0])
        self.assertIn("GamerHQ Member Profile", str(kwargs["embed"].to_dict()))

    async def test_setup_problem_is_reported_as_staff_action_not_generic_failure(self):
        await self.draft()
        self.intro.overwrites[self.guild.default_role] = discord.PermissionOverwrite(send_messages=True)
        interaction = self.ui_interaction()
        await editor.open_membercard(interaction)
        text = interaction.followup.send.call_args.args[0]
        self.assertIn("server setup or repair", text)
        self.assertNotIn("unavailable", text)


class StorageTests(unittest.TestCase):
    def test_additive_schema_and_isolated_guild_rows(self):
        from pathlib import Path
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            primary = root / "primary.sqlite"
            with patch.object(db, "DB_PATH", primary):
                db.init_db()
                db.set_setting("existing", "retained")
                with db.connect() as conn:
                    conn.execute("DROP TABLE member_profile_cards")
                db.init_db()
                db.verify_pilot_schema()
                self.assertEqual(db.get_setting("existing"), "retained")
                # A pilot store provisioned before Profile V2: startup must not
                # refuse it, and first use adds the table without losing data.
                with db.connect() as conn:
                    conn.execute("DROP TABLE member_profile_cards")
                db.verify_pilot_schema()
                self.assertEqual(store.ensure(1, 7, "epoch")["member_id"], 7)
                self.assertEqual(db.get_setting("existing"), "retained")
            routes = tenants.GuildTenantStore(primary_guild=1, primary_database=primary,
                                              tenant_directory=root / "tenants", additional_guilds=(2,))
            routes.provision(2)
            with routes.scope(1):
                row = store.ensure(1, 42, "epoch")
                store.save_text(row, about="Guild one", interests="", looking_for="")
                with self.assertRaises(PermissionError):
                    store.get(2, 42)
            with routes.scope(2):
                row = store.ensure(2, 42, "epoch")
                self.assertEqual(row["about"], "")
                with self.assertRaises(ValueError):
                    store.save_text(row, about="😀" * 201, interests="", looking_for="")
            with routes.scope(1):
                self.assertEqual(store.get(1, 42)["about"], "Guild one")


class IntroductionsRightsTests(unittest.TestCase):
    def test_template_reopens_introductions_but_keeps_custom_and_staff_rights(self):
        from services.server_operations import introductions_rights
        class Target:
            def __init__(self, ident):
                self.id = ident
        everyone, custom, staff = Target(1), Target(2), Target(3)
        guild = SimpleNamespace(default_role=everyone)
        resource = SimpleNamespace(overwrites={
            everyone: discord.PermissionOverwrite(view_channel=True, send_messages=False, add_reactions=False,
                                                  create_public_threads=False, attach_files=False),
            custom: discord.PermissionOverwrite(view_channel=False),
            staff: discord.PermissionOverwrite(manage_messages=True),
        })
        result = introductions_rights(guild, resource)
        self.assertTrue(result[everyone].send_messages)
        self.assertIsNone(result[everyone].add_reactions)
        self.assertIsNone(result[everyone].create_public_threads)
        self.assertFalse(result[everyone].attach_files)
        self.assertTrue(result[everyone].view_channel)
        self.assertFalse(result[custom].view_channel)
        self.assertTrue(result[staff].manage_messages)


class AutomaticCardListenerTests(unittest.IsolatedAsyncioTestCase):
    async def test_join_and_role_change_sync_humans_only(self):
        from cogs.profile import Profile
        cog = Profile(SimpleNamespace())
        guild = SimpleNamespace(id=1)
        human = SimpleNamespace(id=5, bot=False, guild=guild, roles=[1], display_name="A", display_avatar="x")
        bot = SimpleNamespace(id=6, bot=True, guild=guild, roles=[1], display_name="B", display_avatar="x")
        with patch.object(directory, "sync_card", AsyncMock(return_value="created")) as sync:
            await cog.on_member_join(human)
            await cog.on_member_join(bot)
            changed = SimpleNamespace(**{**vars(human), "roles": [1, 2]})
            await cog.on_member_update(human, changed)
            await cog.on_member_update(human, human)
        self.assertEqual([c.args for c in sync.await_args_list], [(guild, 5), (guild, 5)])
