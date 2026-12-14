"""Regression for a forum created successfully before tag setup fails."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from database import db
from services import server_operations as ops
from tests import test_community_forums as fixtures


class ForumRecoveryTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.ForumOperationTests.setUp
    owner = fixtures.ForumOperationTests.owner

    async def forum_plan(self, actor, mode):
        plan = await ops.preview(
            self.guild, actor, mode, self.bot, scope="channels"
        )
        plan["rows"] = [
            row for row in plan["rows"]
            if row["kind"] == "forum" and row["name"] == "discussions"
        ]
        self.assertEqual(len(plan["rows"]), 1)
        return plan

    async def test_failed_tag_edit_recovers_existing_forum_without_recreation(self):
        actor = self.owner()
        db.set_setting("managed_category:1:community", self.community.id)
        plan = await self.forum_plan(actor, "setup")
        row = plan["rows"][0]
        self.assertEqual(row["status"], "MISSING")
        create_forum = self.guild.create_forum

        async def create_with_rejected_tag_edit(*args, **kwargs):
            room = await create_forum(*args, **kwargs)
            room.edit = AsyncMock(side_effect=discord.HTTPException(
                SimpleNamespace(status=400, reason="Bad Request"),
                "Synthetic tag configuration rejection",
            ))
            return room

        with patch.object(
            self.guild, "create_forum", side_effect=create_with_rejected_tag_edit
        ) as create:
            with self.assertRaises(discord.HTTPException):
                await ops.apply(self.guild, actor, plan, self.bot, confirmed=True)
            create.assert_awaited_once()

        self.assertEqual(len(self.guild.forum_channels), 1)
        room = self.guild.forum_channels[0]
        self.assertFalse(room.flags.require_tag)
        self.assertEqual(str(db.get_setting(row["key"])), str(room.id))
        room.edit.assert_awaited_once()
        self.assertTrue(room.edit.await_args.kwargs["require_tag"])

        # Keep the existing forum and its content; only the rejected edit
        # becomes available again.
        del room.edit
        identity = room.id
        tags = tuple(tag.id for tag in room.available_tags)
        thread = object()
        room.threads.append(thread)

        with patch.object(
            self.guild, "create_forum", wraps=create_forum
        ) as create:
            again = await self.forum_plan(actor, "setup")
            self.assertEqual(again["rows"][0]["status"], "EXACT_MATCH")
            self.assertEqual(
                await ops.apply(self.guild, actor, again, self.bot, confirmed=True),
                ([], []),
            )
            repair = await self.forum_plan(actor, "repair")
            self.assertTrue(ops.needs_repair(self.guild, repair["rows"][0]))
            done, skipped = await ops.apply(
                self.guild, actor, repair, self.bot, confirmed=True
            )
            self.assertEqual(len(done), 1, skipped)
            self.assertTrue(room.flags.require_tag)
            repeat = await self.forum_plan(actor, "repair")
            self.assertEqual(
                await ops.apply(self.guild, actor, repeat, self.bot, confirmed=True),
                ([], []),
            )
            create.assert_not_awaited()

        self.assertEqual(len(self.guild.forum_channels), 1)
        self.assertIs(self.guild.forum_channels[0], room)
        self.assertEqual(room.id, identity)
        self.assertEqual(str(db.get_setting(row["key"])), str(identity))
        self.assertEqual(tuple(tag.id for tag in room.available_tags), tags)
        self.assertEqual(room.threads, [thread])
