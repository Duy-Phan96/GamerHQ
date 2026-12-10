"""Offline regression coverage for native Community forum defaults."""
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


@pytest.mark.asyncio
async def test_tag_flag_update_preserves_tags_and_skips_repeat():
    channel = SimpleNamespace(flags=SimpleNamespace(require_tag=False),
                              available_tags=[SimpleNamespace(moderated=False)],
                              edit=AsyncMock())
    await forums.require_tag(channel)
    channel.edit.assert_awaited_once_with(require_tag=True, reason="Confirmed GamerHQ forum setup")
    channel.flags.require_tag = True
    assert await forums.require_tag(channel) is channel
    assert channel.edit.await_count == 1


@pytest.mark.asyncio
async def test_tag_requirement_fails_closed_without_member_selectable_tag():
    channel = SimpleNamespace(flags=SimpleNamespace(require_tag=False),
                              available_tags=[SimpleNamespace(moderated=True)],
                              edit=AsyncMock())
    with pytest.raises(ServerMessageError):
        await forums.require_tag(channel)
    channel.edit.assert_not_awaited()


def test_community_prerequisite():
    assert forums.creation_issue(SimpleNamespace(features=[]))
    assert forums.creation_issue(SimpleNamespace(features=["COMMUNITY"])) is None
