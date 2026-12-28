"""Admin visibility uses one non-destructive Games channel lifecycle, offline."""
import asyncio
import copy
import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
import test_game_channels_v2 as fixtures
from database import db
from services import game_channel_service as channels
from services import game_visibility_service as visibility
from services import server_operations


class DetachedChannel(fixtures.TextChannel):
    @property
    def category_id(self):
        return self.category.id if self.category else None


class VisibilityTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.ChannelTests.setUp
    make_game = fixtures.ChannelTests.make_game
    create = fixtures.ChannelTests.create

    async def asyncSetUp(self):
        await fixtures.ChannelTests.asyncSetUp(self)
        self.kind = patch.object(fixtures.fixtures, 'FakeChannel', DetachedChannel)
        self.kind.start()
        self.addCleanup(self.kind.stop)
        self.guild.fetch_roles = AsyncMock(side_effect=lambda: list(self.guild.roles))
        self.guild.fetch_channels = AsyncMock(side_effect=lambda: list(self.guild.channels))
        self.guild.me.guild_permissions = discord.Permissions.all()
        self.guild.create_category = AsyncMock(wraps=self.guild.create_category)
        self.guild.create_role = AsyncMock(wraps=self.guild.create_role)
        self.initial_messages = sum(len(c.messages) for c in self.guild.text_channels)

    def remove_shared_category(self):
        self.guild.categories.remove(self.gaming)
        with db.connect() as conn:
            conn.execute("DELETE FROM settings WHERE key IN ('managed_category:1:gaming','managed_category:1:games')")

    async def set_visible(self, enabled, game=None, **kwargs):
        plan = await visibility.preview(self.guild, self.actor, (game or self.game)['id'], enabled)
        return await visibility.apply(self.guild, self.actor, plan, **kwargs)

    async def legacy(self, *, detached=False):
        old = self.guild.add_category('OLD GAME')
        chat = self.guild.add_channel('chat', old)
        chat.messages[4000] = SimpleNamespace(content='preserved history')
        voice = self.guild.add_channel('lfg-do-not-touch', old)
        with db.connect() as conn:
            conn.execute('UPDATE games SET category_id=?,chat_channel_id=?,lfg_channel_id=?,area_enabled=1 WHERE id=?',
                         (old.id, chat.id, voice.id, self.game['id']))
        if detached:
            self.guild.categories.remove(old)
            chat.category = None
            voice.category = None
        return old, chat, voice

    async def test_initialize_default_roles_preserves_hidden_games_and_creates_no_channels(self):
        db.seed_catalog()
        defaults = visibility.default_catalog_names()
        self.assertEqual(len(defaults), 142)
        self.assertIn('Age of Empires II', defaults)
        self.assertNotIn('Age of Empires IV', defaults)
        self.assertIn('Call of Duty: Warzone', defaults)
        self.assertNotIn('Call of Duty: Mobile', defaults)
        self.assertIsNotNone(db.get_game_by_name('Age of Empires IV'))
        self.assertIsNotNone(db.get_game_by_name('Call of Duty: Mobile'))
        inactive = [g for g in db.get_all_games() if not g['active'] and g['name'] in defaults]
        hidden = inactive[0]
        db.set_setting(channels.hidden_key(self.guild, hidden['id']), '1')
        before = db.get_all_games()
        review = await visibility.preview_default_roles(self.guild, self.actor)
        self.assertEqual(db.get_all_games(), before)
        self.assertEqual(len(review['plans']), len(inactive) - 1)
        results = await visibility.apply_default_roles(self.guild, self.actor, review)
        self.assertEqual(len(results), len(review['plans']))
        self.assertTrue(all(row['ok'] for row in results))
        self.assertFalse(db.get_game_by_id(hidden['id'])['selectable'])
        self.assertEqual(db.get_game_by_id(self.game['id'])['role_id'], self.game['role_id'])
        self.guild.create_text_channel.assert_not_awaited()
        self.guild.create_category.assert_not_awaited()
        self.assertEqual((await visibility.preview_default_roles(self.guild, self.actor))['plans'], [])
        with self.assertRaises(ValueError):
            await visibility.apply_default_roles(self.guild, self.actor, review)

    async def test_initialize_default_roles_stale_review_and_uncertain_creation(self):
        db.seed_catalog()
        review = await visibility.preview_default_roles(self.guild, self.actor)
        gid = review['plans'][0]['game']['id']
        db.set_setting(channels.hidden_key(self.guild, gid), '1')
        with self.assertRaises(ValueError):
            await visibility.apply_default_roles(self.guild, self.actor, review)
        self.guild.create_role.assert_not_awaited()
        review = await visibility.preview_default_roles(self.guild, self.actor)
        gid = review['plans'][0]['game']['id']
        with patch.object(self.guild, 'create_role', side_effect=TimeoutError):
            results = await visibility.apply_default_roles(self.guild, self.actor, review)
        self.assertFalse(results[0]['ok'])
        self.assertFalse(db.get_game_by_id(gid)['selectable'])
        fresh = await visibility.preview_default_roles(self.guild, self.actor)
        self.assertNotIn(gid, [row['game']['id'] for row in fresh['plans']])
        self.assertTrue(fresh['blocked'])

    async def test_missing_category_and_three_real_games_without_member_threshold(self):
        self.remove_shared_category()
        games = [self.game, await self.make_game('Ark'), await self.make_game('Valheim')]
        with patch('config.GAME_CHANNEL_MEMBER_THRESHOLD', 1000):
            for game in games:
                channel = await self.set_visible(True, game)
                self.assertEqual(db.get_game_by_id(game['id'])['channel_id'], channel.id)
        self.guild.create_category.assert_awaited_once()
        self.assertEqual(self.guild.create_text_channel.await_count, 3)
        parent = channels.category(self.guild)
        self.assertEqual(parent.name, '🎮 Games')
        self.assertEqual(len(parent.channels), 3)
        self.assertEqual([c.name for c in sorted(parent.channels,key=lambda c:c.position)], ['ark','terraria','valheim'])
        for game in games:
            await self.set_visible(True, game)
        self.assertEqual(self.guild.create_text_channel.await_count, 3)

    async def test_preview_and_cancel_do_not_create_anything_or_change_db(self):
        self.remove_shared_category()
        before = db.get_game_by_id(self.game['id'])
        plan = await visibility.preview(self.guild,self.actor,self.game['id'],True)
        self.assertEqual(plan['category_action'],'create')
        self.assertIn('Create the shared',visibility.description(plan))
        self.assertEqual(before,db.get_game_by_id(self.game['id']))
        self.guild.create_category.assert_not_awaited()
        self.guild.create_text_channel.assert_not_awaited()

    async def test_hide_and_reshow_preserve_identity_history_and_roles(self):
        room = await self.set_visible(True)
        room.messages[9999] = SimpleNamespace(content='keep')
        roles = list(self.guild.roles)
        role = self.guild.get_role(self.game['role_id'])
        hidden = await self.set_visible(False)
        self.assertEqual(hidden.id,room.id)
        self.assertFalse(hidden.overwrites_for(role).view_channel)
        self.assertFalse(hidden.overwrites_for(self.guild.default_role).view_channel)
        self.assertTrue(hidden.overwrites_for(self.guild.mod).view_channel)
        self.assertFalse(db.get_game_by_id(self.game['id'])['selectable'])
        self.assertEqual(room.messages[9999].content,'keep')
        self.assertEqual(self.guild.roles,roles)
        # Repair must retain the explicit hide policy, not reopen the room.
        definition=next(r for r in server_operations.definitions(self.guild) if r.get('game_id')==self.game['id'])
        self.assertEqual(server_operations.rights(self.guild,definition,room),room.overwrites)
        channels._guild_locks.clear()  # Restart: state is in the database.
        shown = await self.set_visible(True)
        self.assertEqual(shown.id,room.id)
        self.assertTrue(shown.overwrites_for(role).view_channel)
        self.assertEqual(shown.messages[9999].content,'keep')
        self.guild.create_text_channel.assert_awaited_once()

    async def test_hide_without_channel_creates_nothing(self):
        self.remove_shared_category()
        result=await self.set_visible(False)
        self.assertIsNone(result)
        self.guild.create_category.assert_not_awaited()
        self.guild.create_text_channel.assert_not_awaited()
        self.assertFalse(db.get_game_by_id(self.game['id'])['selectable'])

    async def test_detached_legacy_chat_moves_with_same_id_and_other_rooms_survive(self):
        old,chat,other=await self.legacy(detached=True)
        result=await self.set_visible(True)
        self.assertEqual(result.id,chat.id)
        self.assertEqual(chat.messages[4000].content,'preserved history')
        self.assertEqual(chat.category_id,self.gaming.id)
        self.assertIsNone(other.category_id)
        self.assertIn(other,self.guild.text_channels)
        self.assertEqual(channels.legacy_hints(db.get_game_by_id(self.game['id']))['lfg_channel_id'],other.id)
        self.guild.create_text_channel.assert_not_awaited()

    async def test_canonical_channel_at_wrong_location_is_moved_not_skipped(self):
        old,chat,other=await self.legacy()
        with db.connect() as conn:
            conn.execute('UPDATE games SET channel_id=? WHERE id=?',(chat.id,self.game['id']))
        await self.set_visible(True)
        self.assertEqual(chat.category_id,self.gaming.id)
        self.assertEqual(chat.name,'terraria')
        self.assertIn(old,self.guild.categories)
        self.assertEqual(other.category_id,old.id)
        self.guild.create_text_channel.assert_not_awaited()

    async def test_unique_unmapped_games_category_is_only_linked_after_confirmation(self):
        with db.connect() as conn:
            conn.execute("DELETE FROM settings WHERE key='managed_category:1:gaming'")
        plan=await visibility.preview(self.guild,self.actor,self.game['id'],True)
        self.assertEqual(plan['category_action'],'link')
        self.assertIsNone(db.get_setting('managed_category:1:games'))
        await visibility.apply(self.guild,self.actor,plan)
        self.assertEqual(db.get_setting('managed_category:1:games'),str(self.gaming.id))
        self.guild.create_category.assert_not_awaited()

    async def test_ambiguous_and_stale_category_mappings_block_without_duplicates(self):
        db.set_setting('managed_category:1:games',111111)
        with self.assertRaises(ValueError): await self.set_visible(True)
        self.guild.create_category.assert_not_awaited()
        self.guild.create_text_channel.assert_not_awaited()

    async def test_duplicate_clicks_and_concurrent_shows_create_once(self):
        plan=await visibility.preview(self.guild,self.actor,self.game['id'],True)
        results=await asyncio.gather(visibility.apply(self.guild,self.actor,plan),
                                    visibility.apply(self.guild,self.actor,plan),return_exceptions=True)
        self.assertTrue(any(not isinstance(x,Exception) for x in results))
        self.guild.create_text_channel.assert_awaited_once()

    async def test_stale_preview_refuses_changed_channel_without_overwriting(self):
        room=await self.set_visible(True)
        plan=await visibility.preview(self.guild,self.actor,self.game['id'],False)
        room.name='newer-name'
        with self.assertRaisesRegex(ValueError,'changed'): await visibility.apply(self.guild,self.actor,plan)
        self.assertTrue(db.get_game_by_id(self.game['id'])['selectable'])
        self.assertEqual(room.name,'newer-name')

    async def test_current_admin_revocation_and_expired_preview(self):
        plan=await visibility.preview(self.guild,self.actor,self.game['id'],True)
        plan['created']=time.time()-300
        with self.assertRaises(ValueError): await visibility.apply(self.guild,self.actor,plan)
        plan['created']=time.time()
        self.guild.get_member=lambda _:None
        with self.assertRaises(ValueError): await visibility.apply(self.guild,self.actor,plan)
        self.guild.create_text_channel.assert_not_awaited()

    async def test_bot_permissions_checked_before_creating_category(self):
        self.remove_shared_category()
        self.guild.me.guild_permissions=discord.Permissions.none()
        with self.assertRaisesRegex(ValueError,'Manage Channels'): await self.set_visible(True)
        self.guild.create_category.assert_not_awaited()

    async def test_missing_role_and_foreign_channel_are_blocked(self):
        with db.connect() as conn:
            conn.execute('UPDATE games SET role_id=555555 WHERE id=?',(self.game['id'],))
        with self.assertRaisesRegex(ValueError,'role is missing'): await self.set_visible(True)
        db.set_game_role(self.game['id'],self.game['role_id'])
        foreign=self.guild.add_channel('terraria',self.gaming)
        with self.assertRaisesRegex(ValueError,'same-named'): await self.set_visible(True)
        self.assertIn(foreign,self.guild.text_channels)
        self.guild.create_text_channel.assert_not_awaited()

    async def test_missing_role_mapping_creates_safe_role_and_channel(self):
        game=db.upsert_custom_game('New Role Game','🎮','Other')
        result=await self.set_visible(True,game)
        saved=db.get_game_by_id(game['id'])
        role=self.guild.get_role(saved['role_id'])
        self.assertEqual(role.permissions.value,0)
        self.assertTrue(result.overwrites_for(role).view_channel)
        self.assertTrue(saved['selectable'])

    async def test_member_overwrite_is_not_destroyed_and_unexpected_allow_blocks(self):
        room=await self.set_visible(True)
        room.overwrites[self.guild.custom]=discord.PermissionOverwrite(attach_files=False,view_channel=False)
        await self.set_visible(False)
        self.assertFalse(room.overwrites[self.guild.custom].attach_files)
        await self.set_visible(True)
        self.assertFalse(room.overwrites[self.guild.custom].attach_files)
        room.overwrites[self.guild.custom].view_channel=True
        with self.assertRaisesRegex(ValueError,'additional access'): await self.set_visible(False)
        self.assertTrue(room.overwrites[self.guild.custom].view_channel)

    async def test_partial_hide_failure_is_pending_and_repair_cannot_reopen(self):
        room=await self.set_visible(True)
        original=room.edit
        room.edit=AsyncMock(side_effect=discord.Forbidden(SimpleNamespace(status=403,reason='Forbidden'),'denied'))
        with self.assertRaises(discord.Forbidden): await self.set_visible(False)
        status=json.loads(db.get_setting(visibility.operation_key(self.guild,self.game['id'])))
        self.assertEqual(status['state'],'PENDING')
        role=self.guild.get_role(self.game['role_id'])
        self.assertFalse(channels.overwrites(self.guild,role,room)[role].view_channel)
        room.edit=original
        await self.set_visible(False)
        self.assertFalse(room.overwrites_for(role).view_channel)

    async def test_unknown_creation_result_never_duplicates_after_restart(self):
        self.guild.create_text_channel.side_effect=discord.HTTPException(SimpleNamespace(status=502,reason='Bad Gateway'),'unknown')
        with self.assertRaises(discord.HTTPException): await self.set_visible(True)
        channels._guild_locks.clear()
        with self.assertRaisesRegex(ValueError,'previous channel creation'): await self.set_visible(True)
        self.guild.create_text_channel.assert_awaited_once()

    async def test_definite_rejection_can_be_retried(self):
        create=self.guild.create_text_channel.side_effect
        self.guild.create_text_channel.side_effect=discord.Forbidden(SimpleNamespace(status=403,reason='Forbidden'),'denied')
        with self.assertRaises(discord.Forbidden): await self.set_visible(True)
        self.guild.create_text_channel.side_effect=create
        room=await self.set_visible(True)
        self.assertIsNotNone(room)
        self.assertEqual(self.guild.create_text_channel.await_count,2)

    async def test_intentional_deletion_is_not_recreated(self):
        db.set_setting(f'game_channel_removed:1:{self.game["id"]}', '1')
        with self.assertRaisesRegex(ValueError,'deliberately removed'): await self.set_visible(True)
        self.guild.create_text_channel.assert_not_awaited()

    async def test_fresh_rest_result_not_cache_controls_confirmation(self):
        room=await self.set_visible(True)
        plan=await visibility.preview(self.guild,self.actor,self.game['id'],False)
        fresh=copy.copy(room)
        fresh.name='changed-remotely'
        self.guild.fetch_channels.side_effect=lambda:[fresh if c.id==room.id else c for c in self.guild.channels]
        with self.assertRaisesRegex(ValueError,'changed'): await visibility.apply(self.guild,self.actor,plan)
        self.assertTrue(db.get_game_by_id(self.game['id'])['selectable'])

    async def test_three_candidate_setup_skips_hidden_inactive_and_already_correct(self):
        await self.set_visible(True)
        other=await self.make_game('Hidden')
        db.set_game_selectable(other['id'],False)
        inactive=await self.make_game('Inactive')
        with db.connect() as conn:
            conn.execute('UPDATE games SET active=0 WHERE id=?',(inactive['id'],))
        for name in ('A','B','C','D'): await self.make_game(name)
        summary=await visibility.sync_preview(self.guild,self.actor)
        self.assertEqual(summary['ready'],1)
        self.assertEqual([p['game']['name'] for p in summary['plans']],['A','B','C'])
        self.guild.create_text_channel.assert_awaited_once()

    async def test_sort_reuses_game_slots_and_never_resets_global_order(self):
        room=await self.set_visible(True)
        room.position=80
        unrelated=self.guild.add_channel('unrelated',self.staff)
        unrelated.position=5
        second=await self.make_game('Ark')
        original=self.guild.create_text_channel.side_effect
        async def create(*args,**kwargs):
            result=await original(*args,**kwargs)
            result.position=100
            return result
        self.guild.create_text_channel.side_effect=create
        await self.set_visible(True,second)
        payload=self.guild.position_updates[-1]
        self.assertEqual({p['position'] for p in payload},{80,100})
        self.assertNotIn(unrelated.id,{p['id'] for p in payload})
        self.assertEqual(unrelated.position,5)

    async def test_capacity_and_soft_limit_are_not_silently_bypassed(self):
        with patch.object(visibility,'CATEGORY_LIMIT',0):
            with self.assertRaisesRegex(ValueError,'50 channels'): await self.set_visible(True)
        with patch('config.GAME_CHANNEL_SOFT_LIMIT',0):
            plan=await visibility.preview(self.guild,self.actor,self.game['id'],True)
            self.assertTrue(plan['override'])
            with self.assertRaisesRegex(ValueError,'soft limit'): await visibility.apply(self.guild,self.actor,plan)
            await visibility.apply(self.guild,self.actor,plan,override=True)

    async def test_slash_and_library_use_same_review_without_direct_mutation(self):
        from cogs.games import Games
        from cogs.game_channels import LibraryGame
        request=SimpleNamespace(guild=self.guild,user=self.actor,
            response=SimpleNamespace(defer=AsyncMock(),send_message=AsyncMock()),edit_original_response=AsyncMock())
        with patch('cogs.game_channels.open_visibility',AsyncMock()) as open_review:
            await Games.set_visible.callback(SimpleNamespace(),request,self.game['name'],True)
            open_review.assert_awaited_once_with(request,self.game['id'],True)
            view=LibraryGame(self.guild,self.actor.id,self.game['id'])
            with patch.object(view,'interaction_check',AsyncMock(return_value=True)):
                await view.children[1].callback(request)
            self.assertEqual(open_review.call_args.args,(request,self.game['id'],False))
        self.guild.create_text_channel.assert_not_awaited()


    async def test_category_and_chat_returned_before_cache_updates_are_persisted(self):
        self.remove_shared_category()
        rest_only = []
        async def create_category(name, **kwargs):
            parent = fixtures.fixtures.FakeCategory(self.guild, name, 70001)
            parent.overwrites = kwargs['overwrites']
            rest_only.append(parent)
            return parent
        async def create_channel(name, **kwargs):
            room = DetachedChannel(self.guild, name, kwargs['category'], 70002)
            room.overwrites = kwargs['overwrites']
            rest_only.append(room)
            return room
        self.guild.create_category.side_effect = create_category
        self.guild.create_text_channel.side_effect = create_channel
        self.guild.fetch_channels.side_effect = lambda: list(self.guild.channels) + rest_only
        self.guild.fetch_channel.side_effect = lambda cid: next((r for r in self.guild.channels + rest_only if r.id == cid), None)
        room = await self.set_visible(True)
        self.assertEqual(room.id, 70002)
        self.assertIsNone(self.guild.get_channel(room.id))
        self.assertEqual(db.get_game_by_id(self.game['id'])['channel_id'], 70002)
        self.assertEqual(db.get_setting('managed_category:1:games'), '70001')
        again = await self.set_visible(True)
        self.assertEqual(again.id, room.id)
        self.guild.create_category.assert_awaited_once()
        self.guild.create_text_channel.assert_awaited_once()

    async def test_failed_verification_is_pending_not_success(self):
        room = await self.set_visible(True)
        old = copy.copy(room)
        old.overwrites = dict(room.overwrites)
        self.guild.fetch_channel.return_value = old
        self.guild.fetch_channel.side_effect = None
        with self.assertRaisesRegex(ValueError, 'did not verify'):
            await self.set_visible(False)
        state = json.loads(db.get_setting(visibility.operation_key(self.guild, self.game['id'])))
        self.assertEqual(state['state'], 'PENDING')

    async def test_repair_still_removes_unexpected_positive_access(self):
        room = await self.set_visible(True)
        room.overwrites[self.guild.custom] = discord.PermissionOverwrite(view_channel=True, attach_files=False)
        role = self.guild.get_role(self.game['role_id'])
        desired = channels.overwrites(self.guild, role, room)
        self.assertFalse(desired[self.guild.custom].view_channel)
        self.assertFalse(desired[self.guild.custom].attach_files)
        self.assertTrue(room.overwrites[self.guild.custom].view_channel)

    async def test_cancelled_and_repeated_confirmations_are_safe(self):
        from cogs.game_channels import VisibilityConfirmation
        plan = await visibility.preview(self.guild, self.actor, self.game['id'], True)
        request = SimpleNamespace(guild=self.guild, user=self.actor,
            response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock(), edit_message=AsyncMock()),
            edit_original_response=AsyncMock())
        view = VisibilityConfirmation(self.guild, self.actor.id, plan)
        with patch.object(view, 'interaction_check', AsyncMock(return_value=True)):
            await view.cancel(request)
            await view.confirm(request)
        self.guild.create_text_channel.assert_not_awaited()
        view = VisibilityConfirmation(self.guild, self.actor.id, plan)
        with patch.object(view, 'interaction_check', AsyncMock(return_value=True)):
            await view.confirm(request)
            await view.confirm(request)
        self.guild.create_text_channel.assert_awaited_once()

    async def test_role_hierarchy_blocks_before_category_creation(self):
        self.remove_shared_category()
        role = self.guild.get_role(self.game['role_id'])
        role.__lt__.return_value = False
        with self.assertRaisesRegex(ValueError, 'above the bot'):
            await self.set_visible(True)
        self.guild.create_category.assert_not_awaited()


    async def test_sync_does_not_silently_drop_visible_games_with_missing_roles(self):
        game = db.upsert_custom_game('No mapping yet', '🎮', 'Other')
        db.set_game_selectable(game['id'], True)
        broken = await self.make_game('Broken role')
        with db.connect() as conn:
            conn.execute('UPDATE games SET role_id=987654321 WHERE id=?', (broken['id'],))
        summary = await visibility.sync_preview(self.guild, self.actor)
        self.assertTrue(any(p['game']['id'] == game['id'] and p['role_action'] == 'create' for p in summary['plans']))
        self.assertTrue(any('Broken role' in item and 'role is missing' in item for item in summary['blocked']))

    async def test_full_games_category_blocks_new_chats_without_overflow(self):
        first = await self.set_visible(True)
        first.messages[8123] = SimpleNamespace(content='history')
        second = await self.make_game('Ark')
        third = await self.make_game('Valheim')
        while len(self.gaming.channels) < visibility.CATEGORY_LIMIT:
            self.guild.add_channel('unrelated-' + str(len(self.gaming.channels)), self.gaming)
        draft = await visibility.preview_missing_chats(self.guild, self.actor)
        self.assertEqual(draft['plans'], [])
        self.assertEqual({row['game_id'] for row in draft['blocked']}, {second['id'], third['id']})
        self.guild.create_category.assert_not_awaited()
        self.assertEqual(first.category_id, self.gaming.id)
        self.assertIn(8123, first.messages)
        self.assertEqual(channels.overflow_categories(self.guild), [])

    async def test_existing_overflow_is_preserved_but_not_new_destination(self):
        first = await self.set_visible(True)
        first.messages[8123] = SimpleNamespace(content='history')
        overflow = self.guild.add_category('🎮 Games 2')
        first.category = overflow
        db.set_setting(channels.overflow_key(self.guild, 2), str(overflow.id))
        plan = await visibility.preview(self.guild, self.actor, self.game['id'], True)
        self.assertEqual(plan['parent_id'], overflow.id)
        self.assertEqual(plan['category_action'], 'keep')
        second = await self.make_game('Ark')
        self.assertEqual(channels.category_for_game(self.guild, second).id, self.gaming.id)
        next_plan = await visibility.preview(self.guild, self.actor, second['id'], True)
        self.assertEqual(next_plan['parent_id'], self.gaming.id)
        self.assertIn(8123, first.messages)
        self.guild.create_category.assert_not_awaited()

    async def test_selection_limit_blocks_new_selection_not_existing_or_hide(self):
        first = await self.set_visible(True)
        second = await self.make_game('Ark')
        db.set_game_selectable(second['id'], False)
        with patch.object(visibility.config, 'GAME_SELECTABLE_LIMIT', 1):
            with self.assertRaisesRegex(ValueError, 'selectable game limit'):
                await visibility.preview(self.guild, self.actor, second['id'], True)
            self.assertEqual((await visibility.preview(self.guild, self.actor, self.game['id'], True))['channel_id'], first.id)
            await self.set_visible(False)
            plan = await visibility.preview(self.guild, self.actor, second['id'], True)
            self.assertTrue(plan['visible'])

    async def test_selection_batch_projects_capacity_before_confirmation(self):
        second = await self.make_game('Ark')
        third = await self.make_game('Valheim')
        for game in (second, third):
            db.set_game_selectable(game['id'], False)
        with patch.object(visibility.config, 'GAME_SELECTABLE_LIMIT', 2):
            draft = await visibility.preview_batch(self.guild, self.actor, {second['id']: True, third['id']: True})
            self.assertEqual([p['game']['id'] for p in draft['plans']], [second['id']])
            self.assertEqual([p['game_id'] for p in draft['blocked']], [third['id']])

    async def test_missing_chats_preserves_hidden_and_existing_chat(self):
        await self.set_visible(True)
        hidden = await self.make_game('Ark')
        db.set_setting(channels.hidden_key(self.guild, hidden['id']), '1')
        reviewed = await self.make_game('Valheim')
        draft = await visibility.preview_missing_chats(self.guild, self.actor)
        self.assertEqual([p['game']['id'] for p in draft['plans']], [reviewed['id']])
        db.set_setting(channels.hidden_key(self.guild, reviewed['id']), '1')
        results = await visibility.apply_missing_chats(self.guild, self.actor, draft)
        self.assertFalse(results[0]['ok'])
        self.assertIsNone(db.get_game_by_id(reviewed['id'])['channel_id'])
        self.assertIsNone(db.get_game_by_id(hidden['id'])['channel_id'])


    async def compact_fixture(self):
        hidden_room = await self.set_visible(True)
        hidden_room.messages[8123] = SimpleNamespace(content='retained history')
        await self.set_visible(False)
        other = await self.make_game('Ark')
        other_room = await self.set_visible(True, other)
        overflow = self.guild.add_category('🎮 Games 2')
        other_room.category = overflow
        db.set_setting(channels.overflow_key(self.guild, 2), str(overflow.id))
        return hidden_room, other, other_room, overflow

    async def test_compact_layout_preserves_ids_and_access_and_retires_overflow(self):
        hidden, other, active, overflow = await self.compact_fixture()
        before = db.get_all_games()
        draft = await visibility.preview_compact_layout(self.guild, self.actor)
        self.assertEqual([r['channel_id'] for r in draft['moves']], [hidden.id, active.id])
        self.assertEqual(db.get_all_games(), before)
        self.assertEqual(await visibility.apply_compact_layout(self.guild, self.actor, draft), 2)
        self.assertEqual(db.get_all_games(), before)
        self.assertEqual(hidden.category_id, overflow.id)
        self.assertEqual(active.category_id, self.gaming.id)
        self.assertEqual(overflow.name, visibility.ARCHIVE_NAME)
        self.assertFalse(overflow.overwrites_for(self.guild.default_role).view_channel)
        self.assertFalse(hidden.overwrites_for(self.guild.get_role(self.game['role_id'])).view_channel)
        self.assertTrue(active.overwrites_for(self.guild.get_role(other['role_id'])).view_channel)
        self.assertIn(8123, hidden.messages)
        self.assertEqual(channels.overflow_categories(self.guild), [])
        self.assertEqual(channels.archive_category(self.guild).id, overflow.id)
        self.assertEqual(channels.category_for_game(self.guild, db.get_game_by_id(self.game['id'])).id, overflow.id)
        self.assertEqual((await visibility.preview_compact_layout(self.guild, self.actor))['moves'], [])
        self.guild.create_category.assert_not_awaited()
        self.assertEqual((await visibility.preview(self.guild, self.actor, self.game['id'], True))['parent_id'], self.gaming.id)

    async def test_compact_layout_rejects_unrelated_or_changed_rooms(self):
        hidden, other, active, overflow = await self.compact_fixture()
        draft = await visibility.preview_compact_layout(self.guild, self.actor)
        self.guild.add_channel('unrelated', overflow)
        with self.assertRaisesRegex(ValueError, 'unrelated channel'):
            await visibility.apply_compact_layout(self.guild, self.actor, draft)
        self.assertEqual(hidden.category_id, self.gaming.id)
        self.assertEqual(active.category_id, overflow.id)
        self.assertEqual(overflow.name, '🎮 Games 2')
        self.assertIn(8123, hidden.messages)

    async def test_compact_layout_rejects_over_cap_without_any_move(self):
        hidden, other, active, overflow = await self.compact_fixture()
        with patch.object(visibility.config, 'GAME_SELECTABLE_LIMIT', 0):
            with self.assertRaisesRegex(ValueError, 'Hide the games'):
                await visibility.preview_compact_layout(self.guild, self.actor)
        self.assertEqual(active.category_id, overflow.id)
        self.assertEqual(hidden.category_id, self.gaming.id)


    async def test_compact_reserve_review_preserves_custom_games_and_full_library(self):
        db.seed_catalog()
        reserves = [g for g in db.get_all_games() if g['name'] in visibility.COMPACT_RESERVE_NAMES]
        self.assertEqual(len(reserves), 15)
        for game in reserves:
            db.set_game_selectable(game['id'], True)
        custom = await self.make_game('Custom Community Game')
        before = db.get_all_games()
        requests = visibility.compact_selection_requests(self.guild, before)
        self.assertEqual(requests, {g['id']: False for g in reserves})
        self.assertNotIn(custom['id'], requests)
        self.assertEqual(db.get_all_games(), before)

    async def test_compact_review_shows_archived_patchbot_games_again(self):
        db.seed_catalog()
        await self.set_visible(True)
        elden = db.get_game_by_name('Elden Ring')
        room = await self.set_visible(True, elden)
        room.messages[8200] = SimpleNamespace(content='old history')
        await self.set_visible(False, elden)
        await visibility.apply_split_layout(self.guild, self.actor,
            await visibility.preview_split_layout(self.guild, self.actor))
        self.assertEqual(room.category_id, channels.archive_category(self.guild).id)
        # Cleanup Roles removed the role of the hidden game.
        with db.connect() as conn:
            conn.execute('UPDATE games SET role_id=NULL WHERE id=?', (elden['id'],))
        # The former catalog hid Fall Guys without ever creating a chat.
        fall_guys = db.get_game_by_name('Fall Guys')
        db.set_setting(channels.hidden_key(self.guild, fall_guys['id']), '1')
        reserve = db.get_game_by_name('Party Animals')
        db.set_game_selectable(reserve['id'], True)
        custom = await self.make_game('Custom Community Game')
        await self.set_visible(False, custom)
        requests = visibility.compact_selection_requests(self.guild, db.get_all_games())
        self.assertEqual(requests, {reserve['id']: False, elden['id']: True, fall_guys['id']: True})
        self.assertEqual(next(iter(requests)), reserve['id'])
        draft = await visibility.preview_batch(self.guild, self.actor, requests)
        self.assertEqual(draft['blocked'], [])
        results = await visibility.apply_batch(self.guild, self.actor, draft, override=True)
        self.assertTrue(all(row['ok'] for row in results), results)
        self.assertEqual(db.get_game_by_id(elden['id'])['channel_id'], room.id)
        self.assertEqual(room.category_id, dict(channels.split_categories(self.guild))['e-l'].id)
        self.assertIn(8200, room.messages)
        self.assertEqual(visibility.compact_selection_requests(self.guild, db.get_all_games()), {})

    async def test_long_confirmed_batch_does_not_expire_halfway(self):
        games = [await self.make_game('Ark'), await self.make_game('Valheim')]
        draft = await visibility.preview_batch(self.guild, self.actor, {g['id']: True for g in games})
        started, clock = time.time(), [time.time()]
        original = visibility.apply

        async def slow(*args, **kwargs):
            result = await original(*args, **kwargs)
            clock[0] = started + 300
            return result
        with (patch.object(visibility, 'apply', slow),
              patch.object(visibility.time, 'time', lambda: clock[0])):
            results = await visibility.apply_batch(self.guild, self.actor, draft, override=True)
        self.assertEqual([row['ok'] for row in results], [True, True], results)

    async def test_missing_chats_show_progress_while_running(self):
        from cogs.game_channels import MissingChatsConfirm
        draft = dict(plans=[dict(game={'name': f'Game {i}'}, parent_name='Games', category_action='keep')
                            for i in range(7)], used=False, override=True, ready=0, blocked=[])
        view = MissingChatsConfirm(self.guild, self.actor.id, draft)
        view.interaction_check = AsyncMock(return_value=True)
        interaction = SimpleNamespace(user=self.actor, response=SimpleNamespace(defer=AsyncMock()),
                                      edit_original_response=AsyncMock())

        async def run(guild, actor, given, *, progress):
            for index in range(7):
                await progress(index + 1, 7)
            return [dict(ok=True)] * 7
        with patch.object(visibility, 'apply_missing_chats', run):
            await view.confirm(interaction)
        texts = [call.kwargs['content'] for call in interaction.edit_original_response.await_args_list]
        self.assertIn('0/7', texts[0])
        self.assertIn('5/7', texts[1])
        self.assertTrue(texts[2].startswith('Verified 7/7'))
        self.assertEqual(len(texts), 3)

    async def test_compact_archive_rejects_unexpected_grants(self):
        hidden, other, active, overflow = await self.compact_fixture()
        draft = await visibility.preview_compact_layout(self.guild, self.actor)
        await visibility.apply_compact_layout(self.guild, self.actor, draft)
        overflow.overwrites[self.guild.custom] = discord.PermissionOverwrite(view_channel=True)
        with self.assertRaisesRegex(ValueError, 'not private'):
            channels.archive_category(self.guild)


    async def franchise_fixture(self, source='Age of Empires II'):
        mapping = next(row for row in db.GAME_FRANCHISES if row[0] == source)
        primary = await self.make_game(source)
        variants = [await self.make_game(name) for name in db.franchise_variants(mapping[2])]
        secondary = variants[0]
        room = await self.set_visible(True, primary)
        old_room = await self.set_visible(True, secondary)
        room.messages[8123] = SimpleNamespace(content='canonical history')
        old_room.messages[8124] = SimpleNamespace(content='variant history')
        for variant in variants:
            if variant is not secondary:
                await self.set_visible(True, variant)
            await self.set_visible(False, variant)
        return mapping, db.get_game_by_id(primary['id']), db.get_game_by_id(secondary['id']), room, old_room

    async def test_franchise_group_preserves_ids_aliases_and_history_after_seed(self):
        from services.game_service import search_games
        for source, name, secondaries, _ in db.GAME_FRANCHISES:
            secondary = db.franchise_variants(secondaries)[0]
            mapping, primary, variant, room, old_room = await self.franchise_fixture(source)
            draft = await visibility.preview_franchise(self.guild, self.actor, source)
            self.assertFalse(draft['complete'])
            self.assertEqual(await visibility.apply_franchise(self.guild, self.actor, draft), primary['id'])
            grouped = db.get_game_by_id(primary['id'])
            self.assertEqual(grouped['name'], name)
            self.assertEqual(grouped['role_id'], primary['role_id'])
            self.assertEqual(grouped['channel_id'], room.id)
            self.assertIn(secondary, json.loads(grouped['aliases_json']))
            self.assertEqual(db.get_game_by_id(variant['id']), variant)
            self.assertEqual(room.name, channels.slug(name))
            self.assertIn(8123, room.messages)
            self.assertIn(8124, old_room.messages)
            self.assertEqual(self.guild.get_role(primary['role_id']).name, '🎮 '+name)
            self.assertFalse(old_room.overwrites_for(self.guild.get_role(variant['role_id'])).view_channel)
            self.assertEqual(search_games(secondary)[0]['id'], primary['id'])
            self.assertTrue((await visibility.preview_franchise(self.guild, self.actor, source))['complete'])
            db.seed_catalog()
            self.assertIsNone(db.get_game_by_name(source))
            self.assertEqual(db.get_game_by_name(name)['id'], primary['id'])
            with self.assertRaisesRegex(ValueError, 'grouped into a franchise'):
                db.upsert_custom_game(source, '🎮', 'Other')
            with self.assertRaisesRegex(ValueError, 'grouped franchise'):
                await visibility.preview(self.guild, self.actor, variant['id'], True)

    async def test_franchise_group_requires_hidden_secondary(self):
        mapping, primary, variant, room, old_room = await self.franchise_fixture()
        await self.set_visible(True, variant)
        with self.assertRaisesRegex(ValueError, 'Hide the secondary'):
            await visibility.preview_franchise(self.guild, self.actor, mapping[0])
        self.assertEqual(db.get_game_by_id(primary['id'])['name'], mapping[0])

    async def test_franchise_group_resumes_after_uncertain_role_rename(self):
        mapping, primary, variant, room, old_room = await self.franchise_fixture()
        draft = await visibility.preview_franchise(self.guild, self.actor, mapping[0])
        role = self.guild.get_role(primary['role_id'])
        original = role.edit.side_effect
        role.edit.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            await visibility.apply_franchise(self.guild, self.actor, draft)
        self.assertEqual(db.get_game_by_id(primary['id'])['name'], mapping[1])
        self.assertEqual(room.name, channels.slug(mapping[0]))
        role.edit.side_effect = original
        fresh = await visibility.preview_franchise(self.guild, self.actor, mapping[0])
        self.assertEqual(await visibility.apply_franchise(self.guild, self.actor, fresh), primary['id'])
        self.assertIn(8123, room.messages)
        self.assertEqual(room.name, channels.slug(mapping[1]))


class SplitLayoutTests(VisibilityTests):
    """Games split by letter: A–D, E–L, M–R, S–Z (owner wish 2026-12-20)."""

    def split(self, slot):
        return channels.split_category(self.guild, slot)

    async def test_split_places_ranges_directly_below_the_first_category(self):
        await self.set_visible(True)
        self.gaming.position = 5
        deals, support = self.guild.add_category('DEALS'), self.guild.add_category('SUPPORT')
        deals.position, support.position = 6, 7

        def names():
            wanted = {self.gaming.id, deals.id, support.id, *(p.id for _, p in channels.split_categories(self.guild))}
            return [c.name for c in sorted(self.guild.categories, key=lambda c: (c.position, c.id)) if c.id in wanted]
        await visibility.apply_split_layout(self.guild, self.actor,
            await visibility.preview_split_layout(self.guild, self.actor))
        expected = ['🎮 Games A–D', '🎮 Games E–L', '🎮 Games M–R', '🎮 Games S–Z', 'DEALS', 'SUPPORT']
        self.assertEqual(names(), expected)
        # A split made before this fix is offered again, for the order only.
        deals.position, self.split('e-l').position = self.split('e-l').position, deals.position
        draft = await visibility.preview_split_layout(self.guild, self.actor)
        self.assertTrue(visibility.split_layout_pending(draft))
        self.assertIn('directly below', visibility.split_layout_description(draft))
        self.assertEqual(await visibility.apply_split_layout(self.guild, self.actor, draft), 0)
        self.assertEqual(names(), expected)
        self.assertFalse(visibility.split_layout_pending(
            await visibility.preview_split_layout(self.guild, self.actor)))

    async def test_split_moves_chats_and_routes_new_chats(self):
        first = await self.set_visible(True)  # Terraria -> S–Z
        first.messages[9001] = SimpleNamespace(content='kept history')
        ark = await self.make_game('Ark')
        ark_room = await self.set_visible(True, ark)
        mine = await self.make_game('Minecraft')
        mine_room = await self.set_visible(True, mine)
        utility = self.guild.add_channel('looking-for-group', self.gaming)
        before = db.get_all_games()
        draft = await visibility.preview_split_layout(self.guild, self.actor)
        self.assertEqual(sorted(r['channel_id'] for r in draft['moves']), sorted([first.id, mine_room.id]))
        self.assertEqual(draft['missing'], list(channels.SPLIT_SLOTS))
        self.assertIn('Games M–R', visibility.split_layout_description(draft))
        self.assertEqual(await visibility.apply_split_layout(self.guild, self.actor, draft), 2)
        self.assertEqual(db.get_all_games(), before)
        self.assertEqual([p.name for _, p in channels.split_categories(self.guild)],
                         ['🎮 Games E–L', '🎮 Games M–R', '🎮 Games S–Z'])
        self.assertEqual(self.gaming.name, '🎮 Games A–D')
        self.assertEqual(first.category_id, self.split('s-z').id)
        self.assertEqual(mine_room.category_id, self.split('m-r').id)
        self.assertEqual(ark_room.category_id, self.gaming.id)
        self.assertEqual(utility.category_id, self.gaming.id)
        self.assertIn(9001, first.messages)
        self.assertTrue(first.overwrites_for(self.guild.get_role(self.game['role_id'])).view_channel)
        self.assertTrue(channels.split_active(self.guild))
        self.assertFalse(visibility.split_layout_pending(await visibility.preview_split_layout(self.guild, self.actor)))
        valheim = await self.make_game('Valheim')
        plan = await visibility.preview(self.guild, self.actor, valheim['id'], True)
        self.assertEqual(plan['parent_id'], self.split('s-z').id)
        room = await visibility.apply(self.guild, self.actor, plan)
        self.assertEqual(room.category_id, self.split('s-z').id)
        elden = await self.make_game('Elden Ring')
        self.assertEqual((await visibility.preview(self.guild, self.actor, elden['id'], True))['parent_id'],
                         self.split('e-l').id)
        dune = await self.make_game('Dune')
        self.assertEqual((await visibility.preview(self.guild, self.actor, dune['id'], True))['parent_id'], self.gaming.id)
        self.assertEqual(self.gaming.name, '🎮 Games A–D')
        self.assertEqual(channels.category_for_game(self.guild, db.get_game_by_id(valheim['id'])).id, self.split('s-z').id)
        with self.assertRaisesRegex(ValueError, 'split by letter'):
            await visibility.preview_compact_layout(self.guild, self.actor)

    async def test_split_rejects_stale_review_and_non_owner(self):
        await self.set_visible(True)
        draft = await visibility.preview_split_layout(self.guild, self.actor)
        other = await self.make_game('Zomboid')
        await self.set_visible(True, other)
        with self.assertRaisesRegex(ValueError, 'changed'):
            await visibility.apply_split_layout(self.guild, self.actor, draft)
        self.assertEqual(channels.split_categories(self.guild), [])
        self.assertFalse(channels.split_active(self.guild))
        self.guild.create_category.assert_not_awaited()
        self.guild.owner_id = self.actor.id + 1
        with self.assertRaisesRegex(ValueError, 'owner'):
            await visibility.preview_split_layout(self.guild, self.actor)

    def test_split_slot_by_channel_name(self):
        self.assertIsNone(channels.split_slot('7 Days to Die'))
        self.assertIsNone(channels.split_slot('Dota 2'))
        self.assertEqual(channels.split_slot('Elden Ring'), 'e-l')
        self.assertEqual(channels.split_slot('Lost Ark'), 'e-l')
        self.assertEqual(channels.split_slot('Minecraft'), 'm-r')
        self.assertEqual(channels.split_slot('R.E.P.O.'), 'm-r')
        self.assertEqual(channels.split_slot('Zenless Zone Zero'), 's-z')

    def test_defaults_fit_the_four_categories_and_reserves_are_non_patchbot(self):
        db.seed_catalog()
        defaults = visibility.default_catalog_names()
        self.assertEqual(len(defaults), 142)
        self.assertLessEqual(len(defaults), visibility.config.GAME_SELECTABLE_LIMIT)
        for slot in (None, *channels.SPLIT_SLOTS):
            self.assertLessEqual(sum(channels.split_slot(n) == slot for n in defaults), 48)
        self.assertFalse(defaults & visibility.COMPACT_RESERVE_NAMES)
        self.assertIn('Street Fighter 6', visibility.COMPACT_RESERVE_NAMES)

    async def test_default_roles_preview_reports_role_limit(self):
        db.seed_catalog()
        with patch.object(visibility, 'ROLE_LIMIT', len(self.guild.roles) + 2):
            review = await visibility.preview_default_roles(self.guild, self.actor)
            text = visibility.default_roles_description(review)
        self.assertEqual(review['roles_after'], review['roles_now'] + 2)
        self.assertIn('Role limit reached', text)
        self.assertIn(f"{review['roles_now']} now", text)

    async def test_split_archives_hidden_chats_and_restores_them(self):
        hidden_room = await self.set_visible(True)  # Terraria
        hidden_room.messages[7001] = SimpleNamespace(content='kept history')
        await self.set_visible(False)
        brawl = await self.make_game('Brawl Stars')
        await self.set_visible(True, brawl)
        draft = await visibility.preview_split_layout(self.guild, self.actor)
        self.assertTrue(draft['create_archive'])
        self.assertIn('Game Archive', visibility.split_layout_description(draft))
        await visibility.apply_split_layout(self.guild, self.actor, draft)
        archive = channels.archive_category(self.guild)
        self.assertEqual(archive.name, visibility.ARCHIVE_NAME)
        self.assertFalse(archive.overwrites_for(self.guild.default_role).view_channel)
        self.assertEqual(hidden_room.category_id, archive.id)
        self.assertIn(7001, hidden_room.messages)
        self.assertFalse(hidden_room.overwrites_for(self.guild.get_role(self.game['role_id'])).view_channel)
        self.assertFalse(visibility.split_layout_pending(await visibility.preview_split_layout(self.guild, self.actor)))
        # Showing the game again brings the chat back to its letter range.
        plan = await visibility.preview(self.guild, self.actor, self.game['id'], True)
        self.assertEqual(plan['parent_id'], self.split('s-z').id)
        room = await visibility.apply(self.guild, self.actor, plan)
        self.assertEqual(room.id, hidden_room.id)
        self.assertEqual(room.category_id, self.split('s-z').id)

    async def test_warhammer_franchise_needs_every_variant_hidden(self):
        source = 'Warhammer 40,000: Dawn of War IV'
        mapping, primary, variant, room, old_room = await self.franchise_fixture(source)
        marine = db.get_game_by_name('Warhammer 40,000: Space Marine 2')
        await self.set_visible(True, marine)
        with self.assertRaisesRegex(ValueError, 'Hide the secondary'):
            await visibility.preview_franchise(self.guild, self.actor, source)
        await self.set_visible(False, marine)
        draft = await visibility.preview_franchise(self.guild, self.actor, source)
        self.assertEqual(len(draft['variants']), 2)
        await visibility.apply_franchise(self.guild, self.actor, draft)
        grouped = db.get_game_by_id(primary['id'])
        self.assertEqual(grouped['name'], 'Warhammer 40,000')
        self.assertEqual(room.name, 'warhammer-40-000')
        aliases = json.loads(grouped['aliases_json'])
        self.assertIn('Warhammer 40,000: Space Marine 2', aliases)
        self.assertIn('Warhammer 40k', aliases)
        with self.assertRaisesRegex(ValueError, 'grouped franchise'):
            await visibility.preview(self.guild, self.actor, marine['id'], True)
