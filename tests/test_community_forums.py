"""Offline regression coverage for native Community forum defaults."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from services import community_forums as forums, server_setup_service as setup
from services.server_service import ServerMessageError


def test_template_places_only_two_native_forums_under_community():
    rows = [(setup.normalize_name(category.name), setup.normalize_name(channel.name))
            for category in setup.SERVER_BLUEPRINT for channel in category.channels if channel.kind == "forum"]
    assert rows == [("community", "discussions"), ("community", "hobbies")]


@pytest.mark.parametrize("name", tuple(forums.TAGS))
def test_forum_creation_defaults(name):
    opts = forums.creation_options(name)
    assert opts["default_layout"] == discord.ForumLayoutType.list_view
    assert opts["default_auto_archive_duration"] == 10080
    tags = opts["available_tags"]
    assert 0 < len(tags) <= 20
    assert len({tag.name.casefold() for tag in tags}) == len(tags)
    assert all(len(tag.name) <= 20 and not tag.moderated for tag in tags)
    assert opts["topic"]


def test_tag_flag_update_preserves_tags_and_skips_repeat():
    channel = SimpleNamespace(flags=SimpleNamespace(require_tag=False),
                              available_tags=[SimpleNamespace(moderated=False)],
                              edit=AsyncMock())
    asyncio.run(forums.require_tag(channel))
    channel.edit.assert_awaited_once_with(require_tag=True, reason="Confirmed GamerHQ forum setup")
    channel.flags.require_tag = True
    assert asyncio.run(forums.require_tag(channel)) is channel
    assert channel.edit.await_count == 1


def test_tag_requirement_fails_closed_without_member_selectable_tag():
    channel = SimpleNamespace(flags=SimpleNamespace(require_tag=False),
                              available_tags=[SimpleNamespace(moderated=True)],
                              edit=AsyncMock())
    with pytest.raises(ServerMessageError):
        asyncio.run(forums.require_tag(channel))
    channel.edit.assert_not_awaited()


def test_community_prerequisite():
    assert forums.creation_issue(SimpleNamespace(features=[]))
    assert forums.creation_issue(SimpleNamespace(features=["COMMUNITY"])) is None

class ForumOperationTests(unittest.IsolatedAsyncioTestCase):
    from tests import test_onboarding as fixtures
    setUp = fixtures.OnboardingTests.setUp

    def owner(self):
        self.guild.owner_id = 42
        actor = SimpleNamespace(id=42, guild_permissions=discord.Permissions(administrator=True))
        self.guild.members = [actor]
        return actor

    async def test_wrong_type_and_disabled_community_never_offer_creation(self):
        from services import server_operations as ops
        from database import db
        actor = self.owner()
        db.set_setting('managed_category:1:community', self.community.id)
        self.guild.add_channel('discussions', self.community)
        self.guild.features = []
        preview = await ops.preview(self.guild, actor, 'setup', self.bot, scope='channels')
        rows = {r['name']: r for r in preview['rows'] if r['kind'] == 'forum'}
        self.assertEqual(rows['discussions']['status'], 'AMBIGUOUS')
        self.assertEqual(rows['hobbies']['status'], 'AMBIGUOUS')
        preview['rows'] = list(rows.values())
        self.assertEqual(await ops.apply(self.guild, actor, preview, self.bot, confirmed=True), ([], []))
        self.assertFalse(self.guild.forum_channels)

    async def test_create_then_reconcile_preserves_existing_thread_and_tag_ids(self):
        from services import server_operations as ops
        from database import db
        actor = self.owner()
        db.set_setting('managed_category:1:community', self.community.id)
        preview = await ops.preview(self.guild, actor, 'setup', self.bot, scope='channels')
        preview['rows'] = [r for r in preview['rows'] if r['kind'] == 'forum']
        done, skipped = await ops.apply(self.guild, actor, preview, self.bot, confirmed=True)
        self.assertEqual(len(done), 2, skipped)
        room = self.guild.forum_channels[0]
        self.assertTrue(room.flags.require_tag)
        tags = tuple(tag.id for tag in room.available_tags)
        room.threads.append(object())
        before = list(room.threads)
        again = await ops.preview(self.guild, actor, 'setup', self.bot, scope='channels')
        again['rows'] = [r for r in again['rows'] if r['kind'] == 'forum']
        self.assertEqual(await ops.apply(self.guild, actor, again, self.bot, confirmed=True), ([], []))
        self.assertEqual(len(self.guild.forum_channels), 2)
        self.assertEqual(tuple(tag.id for tag in room.available_tags), tags)
        self.assertEqual(room.threads, before)
