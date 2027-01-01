"""Searches for players from the website appear in the game's channel, with few pings and without flooding."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

import test_role_settings as fixtures
from database import db
from services import looking_now, looking_posts as posts, member_erasure, selftest_journeys as journeys

HOUR = 3600


def missing():
    return discord.NotFound(MagicMock(status=404), "")


class Channel(discord.TextChannel):
    __slots__ = ("sent", "edits", "deleted", "rights", "pings")

    def __init__(self, ident, name="example-game"):
        self.id, self.name = ident, name
        self.sent, self.edits, self.deleted, self.pings = {}, [], [], []
        self.rights = SimpleNamespace(view_channel=True, send_messages=True, embed_links=True, mention_everyone=False)

    @property
    def mention(self):
        return f"<#{self.id}>"

    def permissions_for(self, _who):
        return self.rights

    async def send(self, *, content, embed, view, silent, allowed_mentions):
        allowed = allowed_mentions.to_dict()
        assert not allowed["parse"] and bool(content) != silent and bool(allowed.get("roles")) == bool(content)
        self.pings.append(content)
        message = SimpleNamespace(id=9000 + len(self.sent) + len(self.deleted), embeds=[embed], mentions=[], content=content,
                                  role_mentions=[], view=view)
        self.sent[message.id] = message
        return message

    def get_partial_message(self, ident):
        async def delete():
            if self.sent.pop(ident, None) is None:
                raise missing()
            self.deleted.append(ident)

        async def edit(*, embed):
            if ident not in self.sent:
                raise missing()
            self.sent[ident].embeds = [embed]
            self.edits.append(ident)
        return SimpleNamespace(delete=delete, edit=edit)

    async def fetch_message(self, ident):
        if ident not in self.sent:
            raise missing()
        return self.sent[ident]

    @property
    def text(self):
        return "\n".join(message.embeds[0].description for message in self.sent.values())


class Tests(fixtures.RoleSettingsTests):
    """Fixture only: the inherited tests run in their own file."""


for name in [name for name in dir(Tests) if name.startswith("test_")]:
    setattr(Tests, name, None)


@pytest.fixture
def world():
    case = Tests()
    case.setUp()
    loop = asyncio.new_event_loop()
    loop.run_until_complete(case.asyncSetUp())
    posts._caused.clear()
    posts._locks.clear()
    channel = Channel(4001)
    with db.connect() as conn:
        conn.execute("UPDATE games SET channel_id=? WHERE id=?", (channel.id, case.game["id"]))
    channels, people = {channel.id: channel}, {}
    clock = SimpleNamespace(now=1_800_000_000)
    guild = SimpleNamespace(id=case.guild.id, me=object(), unavailable=False, get_channel=channels.get,
                            get_member=people.get)
    role = SimpleNamespace(id=int(case.game["role_id"]), mentionable=True, mention=f"<@&{case.game['role_id']}>")
    guild.get_role = {role.id: role}.get
    channel.guild = guild

    def member(ident):
        people[ident] = SimpleNamespace(
            id=ident, guild=guild, roles=[role], joined_at=SimpleNamespace(timestamp=lambda: 1),
            is_timed_out=lambda: False)
        return people[ident]

    async def sync(minutes=0):
        clock.now += minutes * 60
        await posts.sync(guild)
    with patch.object(posts.time, "time", lambda: clock.now):
        yield SimpleNamespace(guild=guild, channel=channel, channels=channels, people=people, member=member,
                              clock=clock, role=role, game=case.game["id"], sync=lambda minutes=0: loop.run_until_complete(sync(minutes)),
                              loop=loop)
    case.doCleanups()
    loop.close()


def look(world, member, hours=1, discord=True):
    looking_now.start(member, world.game, hours, discord=discord)


def test_post_appears_once_and_disappears_when_the_time_is_over(world):
    look(world, world.member(71))
    for _ in range(3):
        world.sync()
    assert posts.shows(world.guild, world.game, 71) and not posts.shows(world.guild, world.game, 72)
    message, = world.channel.sent.values()
    assert f"<@71> until <t:{world.clock.now + HOUR}:t>" in world.channel.text and world.channel.edits == []
    assert message.view.children[0].url.endswith("/me/members")
    world.sync(59)
    assert world.channel.sent
    world.sync(1)
    assert not world.channel.sent and posts.load(world.guild.id) == {}


def test_only_searches_the_website_announced_for_discord(world):
    look(world, world.member(71), discord=False)
    world.sync()
    assert not world.channel.sent
    assert 71 in looking_now.current(world.guild)


def test_everyone_shares_one_post_that_moves_down_at_most_every_15_minutes(world):
    look(world, world.member(71), 4)
    world.sync()
    first, = world.channel.sent
    look(world, world.member(72), 4)
    world.sync(1)
    assert list(world.channel.sent) == [first] and "<@72>" in world.channel.text
    look(world, world.member(73), 4)
    world.sync(15)
    assert world.channel.deleted == [first] and len(world.channel.sent) == 1
    assert all(f"<@{ident}>" in world.channel.text for ident in (71, 72, 73))
    looking_now.stop(world.guild.id, 72)
    world.sync(20)
    assert "<@72>" not in world.channel.text and world.channel.deleted == [first]


def test_game_role_is_pinged_at_most_once_an_hour(world):
    for minutes, ident in ((0, 71), (20, 72), (20, 73)):
        look(world, world.member(ident), 4)
        world.sync(minutes)
    assert world.channel.pings == [f"{world.role.mention} Who wants to play?", None, None]
    for ident in (71, 72, 73):
        looking_now.stop(world.guild.id, ident)
    world.sync(16)
    look(world, world.member(74), 4)
    world.sync()  # 56 minutes after the ping, although the channel was empty in between
    assert world.channel.pings[3:] == [None]
    look(world, world.member(75), 4)
    world.sync(15)
    assert world.channel.pings[-1]


def test_role_closed_for_mentions_gives_a_silent_card_and_a_hint(world):
    assert posts.unpingable(world.guild) == []
    world.role.mentionable = False
    look(world, world.member(71))
    world.sync()
    assert world.channel.pings == [None] and len(posts.unpingable(world.guild)) == 1
    world.channel.rights.mention_everyone = True
    assert posts.unpingable(world.guild) == []


def test_switching_on_and_off_does_not_flood_the_channel(world):
    member = world.member(71)
    for _ in range(10):
        look(world, member)
        world.sync(1)
        looking_now.stop(world.guild.id, 71)
        world.sync()
    assert len(world.channel.deleted) == 1
    look(world, member)
    world.sync(6)
    assert "<@71>" in world.channel.text


def test_one_member_causes_at_most_three_new_posts_an_hour(world):
    member = world.member(71)
    for _ in range(4):
        look(world, member)
        world.sync()
        looking_now.stop(world.guild.id, 71)
        world.sync(15)
    assert len(world.channel.deleted) == 3
    look(world, member)
    world.sync()  # an hour after the first one
    assert "<@71>" in world.channel.text


def test_leaving_losing_the_game_or_a_timeout_ends_the_post(world):
    for change in (lambda member: world.people.pop(member.id), lambda member: member.roles.clear(),
                   lambda member: setattr(member, "is_timed_out", lambda: True)):
        member = world.member(71)
        look(world, member)
        posts._caused.clear()
        world.sync(20)
        assert world.channel.sent
        change(member)
        world.sync()
        assert not world.channel.sent


def test_a_post_removed_by_staff_returns_only_with_somebody_new(world):
    look(world, world.member(71), 4)
    world.sync()
    world.channel.sent.clear()
    look(world, world.people[71], 2)
    world.sync(20)
    world.sync(20)
    assert not world.channel.sent
    look(world, world.member(72))
    world.sync()
    assert "<@72>" in world.channel.text


def test_failed_changes_are_tried_again_without_duplicates(world):
    look(world, world.member(71), 4)
    refused = discord.Forbidden(MagicMock(status=403), "")
    with patch.object(Channel, "send", AsyncMock(side_effect=refused)) as send:
        world.sync()
        world.sync(1)
        assert send.await_count == 1
    world.sync(15)
    message, = world.channel.sent
    looking_now.stop(world.guild.id, 71)
    broken = SimpleNamespace(delete=AsyncMock(side_effect=refused))
    with patch.object(Channel, "get_partial_message", return_value=broken):
        world.sync()
    assert posts.load(world.guild.id)[str(world.game)]["message"] == message
    world.sync()
    assert not world.channel.sent


def test_no_post_without_a_usable_channel(world):
    look(world, world.member(71))
    world.channel.rights.send_messages = False
    world.sync()
    world.channel.rights.send_messages = True
    del world.channels[world.channel.id]
    world.sync()
    assert not world.channel.sent and posts.load(world.guild.id) == {}


def test_delete_member_data_also_removes_the_name_from_the_post(world):
    me, other = 282135683383033866, 1537590280457289790
    for ident in (me, other):
        look(world, world.member(ident), 4)
    world.sync()
    person = member_erasure.Person(me)
    for key in (f"looking_now:{world.guild.id}", posts._key(world.guild.id)):
        db.set_setting(key, person.scrub_text(db.get_setting(key)))
        assert str(me) not in db.get_setting(key)
    world.sync()
    assert str(me) not in world.channel.text and str(other) in world.channel.text


def test_long_lists_are_shortened(world):
    text = posts.card({"name": "A*B"}, [[10**18 + n, 1_800_000_000, ""] for n in range(40)])
    assert "… and 25 more" in text.description and len(text.description) < 4096
    text = posts.card({"name": "A"}, [[10**18 + n, 1_800_000_000, "x" * 500] for n in range(10)])
    assert " more" in text.description and len(text.description) < 4096


def test_staging_journey_posts_and_cleans_up(world):
    world.member(71)
    run = lambda: world.loop.run_until_complete(journeys.looking_journey(None, world.guild, 71))
    assert "removed again" in run()
    assert not world.channel.sent and looking_now.current(world.guild) == {}
    with pytest.raises(journeys.NotPossible):
        run()  # the channel rests for 15 minutes
    json.dumps(posts.load(world.guild.id))


def test_the_bot_pings_roles_only_where_a_message_names_them():
    from bot import GamerHQBot

    default = GamerHQBot()._connection.allowed_mentions
    assert (default.everyone, default.roles) == (False, False)
    role = SimpleNamespace(id=900)
    merged = default.merge(discord.AllowedMentions(everyone=False, users=False, roles=[role]))
    sent = merged.to_dict()
    assert (sent["parse"], sent["roles"]) == ([], [900])
