"""/looking-for: our games, games from Steam in one shared card, and what is refused."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from cogs import looking_for as command
from database import db
from services import looking_now, looking_posts as posts, member_erasure, steam_games
from test_looking_posts import Channel, world as posts_world  # noqa: F401

ONE, TWO = 282135683383033866, 1537590280457289790
APP, NAME = 3722330, "Shift [At] Midnight"


@pytest.fixture
def world(posts_world):  # noqa: F811
    world = posts_world
    chat = Channel(5001, "gaming-chat")
    chat.guild = world.guild
    world.channels[chat.id] = chat
    other = SimpleNamespace(id=950, name="🎮 Other Games", mentionable=True, mention="<@&950>")
    world.guild.roles = [world.role, other]
    world.role.name = "Example Game"
    world.guild.get_role = {role.id: role for role in world.guild.roles}.get
    world.guild.text_channels = [chat, SimpleNamespace(name="🎮・choose-your-games", mention="<#77>")]
    world.chat, world.run = chat, world.loop.run_until_complete
    with patch("services.community_structure_service.core_channel", lambda _guild, _name: chat), \
            patch.object(steam_games, "search", AsyncMock(return_value=[(APP, NAME), (9, "Example Game")])), \
            patch.object(steam_games, "name", AsyncMock(return_value=NAME)):
        yield world


def start(world, member, text, hours=2, note=None):
    return world.run(command.begin(member, text, hours, note))


def refused(world, member, text, note=None):
    with pytest.raises(command.NotFound) as error:
        start(world, member, text, note=note)
    assert looking_now.current(world.guild) == {}
    return str(error.value)


def test_our_game_uses_the_card_of_its_channel(world):
    answer = start(world, world.member(71), "example game", note="Ranked, *EU*")
    assert "<#4001>" in answer and "gamerhq.app" in answer
    assert "<@71>" in world.channel.text and r"Ranked, \*EU\*" in world.channel.text and not world.chat.sent
    assert world.run(command.end(world.people[71])) and not world.channel.sent


def test_steam_games_share_one_card_and_one_ping(world):
    first = start(world, world.member(ONE), f"steam:{APP}", note="[x](y)")
    assert "<#5001>" in first and "gamerhq.app" not in first
    world.people[TWO] = SimpleNamespace(**{**vars(world.member(TWO)), "roles": []})
    start(world, world.people[TWO], "shift at midnight")
    world.sync(15)
    message, = world.chat.sent.values()
    assert world.chat.pings == ["<@&950> Who wants to play?"] and not world.channel.sent
    assert f"<@{ONE}> until <t:{1_800_000_000 + 7200}:t> · **[Shift (At) Midnight]({steam_games.link(APP)})** · (x)(y)" in world.chat.text
    assert f"<@{TWO}>" in world.chat.text
    raw = member_erasure.Person(ONE).scrub_text(db.get_setting(posts._key(world.guild.id)))
    assert [row[0] for row in json.loads(raw)["other"]["shown"]] == [TWO]
    for ident in (ONE, TWO):
        world.run(command.end(world.people[ident]))
    assert not world.chat.sent


def test_switching_from_steam_to_our_game_moves_the_member(world):
    member = world.member(71)
    start(world, member, f"steam:{APP}")
    start(world, member, str(world.game))
    assert not world.chat.sent and "<@71>" in world.channel.text and "steam" not in world.channel.text


def test_what_is_refused(world):
    member = world.member(71)
    for note in ("join discord.gg/abc", "https://example.invalid", "www.example.invalid"):
        assert "links" in refused(world, member, str(world.game), note)
    member.roles = []
    assert "<#77>" in refused(world, member, str(world.game))
    steam_games.name.return_value = None  # no game, or for adults only
    assert "did not find" in refused(world, member, f"steam:{APP}")
    assert "did not find" in refused(world, member, "something else")
    world.chat.rights.send_messages = False
    steam_games.name.return_value = NAME
    assert "no channel" in refused(world, member, f"steam:{APP}")


def test_suggestions(world):
    member = world.member(71)
    own = ("Example Game", str(world.game))
    steam_games.search.return_value = []
    assert world.run(command.suggestions(member, "")) == [own]
    steam_games.search.return_value = [(APP, NAME), (9, "Example Game")]
    assert world.run(command.suggestions(member, "exam")) == [own, (f"{NAME} · Steam", f"steam:{APP}")]
    steam_games.search.side_effect = steam_games.Unavailable
    assert world.run(command.suggestions(member, "exam")) == [own]
    start(world, member, str(world.game))
    assert world.run(command.suggestions(member, ""))[0][1] == command.STOP


@pytest.mark.parametrize("data, expected", [
    ({"type": "game", "name": "A", "content_descriptors": {"ids": [2, 5]}}, "A"), ({"type": "game", "name": "A"}, "A"),
    ({"type": "game", "name": "A", "content_descriptors": {"ids": [3]}}, None), ({"type": "dlc", "name": "A"}, None), (None, None)])
def test_steam_names(data, expected):
    import asyncio
    answer = {"7": {"success": data is not None, "data": data}}
    with patch.object(steam_games, "_get", AsyncMock(return_value=answer)):
        assert asyncio.run(steam_games.name(7)) == expected


def test_steam_search_reads_and_keeps_answers():
    import asyncio
    found = {"items": [{"type": "app", "id": 7, "name": "A"}, {"type": "sub", "id": 8, "name": "Pack"}]}
    with patch.object(steam_games, "_get", AsyncMock(return_value=found)) as get:
        assert asyncio.run(steam_games.search("  some  game ")) == [(7, "A")]
        assert get.call_args.kwargs["term"] == "some game"
        assert asyncio.run(steam_games.search("ab")) == [] and get.await_count == 1
