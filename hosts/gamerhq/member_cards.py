"""Member cards for signed-in members on the website: browse, open one, hide the own, look for players.

Shows only what the card in #membercards already shows, plus rank, level and achievements
(owner 2026-12-23). Every member can hide their card here; the card in Discord stays.
"""
from __future__ import annotations

import logging
import re
import time

from database import db
from database import member_profiles as store
from hosts.gamerhq import public_api
from hosts.gamerhq.public_api import Refused, _iso
from services import profile_directory_service as directory
from services import looking_alerts, looking_now, looking_posts, progression_ranks, steam_games, website_consent
from services.event_game_link import exact_game
from services.role_service import ROLE_GROUPS

log = logging.getLogger(__name__)
CACHE_SECONDS = 30


def _current(guild, record):
    """The member of a posted card, or None after they left or rejoined."""
    member = guild.get_member(record["member_id"])
    if member is None or member.bot or member.joined_at is None:
        return None
    return member if record["membership_epoch"] == directory.membership_epoch(member) else None


def shown(guild):
    """(card, member) for every posted card whose member did not hide it on the website."""
    hidden = {member.id for member in website_consent.members(website_consent.CARD_HIDDEN, guild)}
    found = ((record, _current(guild, record)) for record in store.published(guild.id))
    return [(record, member) for record, member in found if member is not None and member.id not in hidden]


def _platforms(guild):
    found = []
    for option in ROLE_GROUPS["🖥️ Platform"]:
        row = db.get_managed_role_by_key("base", option.key)
        if row and guild.get_role(int(row["role_id"])):
            found.append((int(row["role_id"]), option.label))
    return found


def _search(entry, names):
    """{"game", "until"} of a running search, with "url" for a game from Steam; None if the game is gone."""
    if str(entry["game"]).startswith("steam:"):
        return {"game": entry["name"], "until": _iso(entry["until"]), "url": steam_games.link(entry["game"][6:])}
    return {"game": names[entry["game"]], "until": _iso(entry["until"])} if entry["game"] in names else None


class Cards:
    """The list is built once for all viewers and kept briefly."""

    def __init__(self, bot):
        self.bot, self.expires, self.cards = bot, 0.0, []

    async def all(self, guild):
        if time.monotonic() >= self.expires:
            await self._build(guild)
        # An entry can end while the list is still kept.
        now = _iso(int(time.time()))
        return [{**card, "now": None} if card["now"] and card["now"]["until"] <= now else card for card in self.cards]

    async def _build(self, guild):
        ladder = progression_ranks.display_ladder(
            await progression_ranks.load_ladder(self.bot.skill_runtime, guild.id))
        selectable = db.get_selector_games()
        games = [(int(game["role_id"]), game["name"]) for game in selectable]
        names = {game["id"]: game["name"] for game in selectable}
        looking = looking_now.entries(guild)
        platforms = _platforms(guild)
        cards = []
        for record, member in shown(guild):
            held = {role.id for role in member.roles}
            rank = next((rank.name for rank in reversed(ladder) if rank.role_id in held), None)
            cards.append({
                "id": str(record["message_id"]), "name": member.display_name, "rank": rank,
                "games": [name for role_id, name in games if role_id in held],
                "platforms": [label for role_id, label in platforms if role_id in held],
                "lookingFor": record["looking_for"],
                "now": _search(looking[member.id], names) if member.id in looking else None,
            })
        self.cards = sorted(cards, key=lambda card: card["name"].casefold())
        self.expires = time.monotonic() + CACHE_SECONDS

    async def read(self, guild, member, _body):
        record = store.get(guild.id, member.id)
        own = str(record["message_id"]) if record and record["state"] == "published" else None
        held = {role.id for role in member.roles}
        return {"visible": not website_consent.given(website_consent.CARD_HIDDEN, member), "own": own,
                "games": [{"id": str(game["id"]), "name": game["name"],
                           "discord": looking_posts.channel(guild, game) is not None}
                          for game in db.get_selector_games()
                          if int(game["role_id"]) in held],
                "steam": {"discord": looking_posts.channel(guild, looking_posts.other_games(guild)) is not None},
                "looking": self._own_search(guild, member), "alerts": looking_alerts.available(), "cards": await self.all(guild)}

    @staticmethod
    def _own_search(guild, member):
        """The running search of this member, also without a visible card."""
        entry = looking_now.entries(guild).get(member.id)
        found = _search(entry, {game["id"]: game["name"] for game in db.get_selector_games()}) if entry else None
        return {"id": str(entry["game"]), **found, "discord": looking_posts.shows(
            guild, looking_posts.place(guild, entry["game"])[0], member.id)} if found else None

    async def steam(self, _guild, _member, text):
        """Games on Steam for a typed name; games of our own library are left out."""
        library = db.get_selector_games()
        try:
            found = await steam_games.search((text or "")[:100], timeout=8)
        except steam_games.Unavailable:
            raise Refused(503, "steam_unavailable", "Steam is not answering right now.") from None
        return {"games": [{"id": f"steam:{app_id}", "name": name, "url": steam_games.link(app_id)}
                          for app_id, name in found if exact_game(name, library) is None]}

    @staticmethod
    async def _from_steam(game_id):
        """The name of a game the search offered; refuses anything else."""
        try:
            name = await steam_games.name(game_id[6:])
        except steam_games.Unavailable:
            raise Refused(503, "steam_unavailable", "Steam is not answering right now.") from None
        if name is None or exact_game(name, db.get_selector_games()):
            raise Refused(409, "no_game", "This game cannot be chosen.")
        return name

    async def read_one(self, guild, _member, card_id):
        card = next((card for card in await self.all(guild) if card["id"] == card_id), None)
        record = next((row for row in store.published(guild.id) if str(row["message_id"]) == card_id), None)
        member = _current(guild, record) if card and record else None
        if member is None:
            raise Refused(404, "gone", "This card is not available.")
        try:
            progress = await public_api.progress(self.bot, self.bot.skill_runtime, guild, member.id)
        except Exception:
            log.info("Member card without progress for guild=%s", guild.id)
            progress = {}
        return {
            **card, "about": record["about"], "interests": record["interests"], "since": _iso(int(member.joined_at.timestamp())),
            "level": progress.get("level"), "achievements": progress.get("achievements", []),
            "url": f"https://discord.com/channels/{guild.id}/{record['channel_id']}/{record['message_id']}",
        }

    async def save(self, guild, member, body):
        if not isinstance(body, dict) or set(body) != {"visible"} or not isinstance(body["visible"], bool):
            raise Refused(400, "invalid", "This change is not valid.")
        website_consent.set_consent(website_consent.CARD_HIDDEN, member, not body["visible"])
        self.expires = 0.0

    async def look(self, guild, member, body):
        """Start or stop looking for players in one of the member's own games or in a game from Steam.

        ``discord`` is optional: only a website that says so first also shows it in the game's channel.
        ``informed`` is optional too: the app told the member that others with the game get a message.
        It needs a visible card and one of our own games, because only their roles say who plays it.
        """
        if (not isinstance(body, dict) or set(body) - {"discord", "informed"} != {"game", "hours"}
                or not all(isinstance(body.get(name, False), bool) for name in ("discord", "informed"))):
            raise Refused(400, "invalid", "This change is not valid.")
        if body["game"] is None:
            looking_now.stop(guild.id, member.id)
        else:
            if type(body["hours"]) is not int or body["hours"] not in looking_now.HOURS:
                raise Refused(400, "invalid", "This change is not valid.")
            if isinstance(body["game"], str) and re.fullmatch(r"steam:[1-9]\d{0,9}", body["game"]):
                if body.get("informed"):
                    raise Refused(400, "invalid", "This change is not valid.")
                name = await self._from_steam(body["game"])
                looking_now.start(member, body["game"], body["hours"], discord=body.get("discord", False), name=name)
                self.expires = 0.0
                return
            held = {role.id for role in member.roles}
            game = next((game for game in db.get_selector_games()
                         if str(game["id"]) == body["game"] and int(game["role_id"]) in held), None)
            if game is None:
                raise ValueError("The member does not have this game.")
            informed, card = body.get("informed", False), store.get(guild.id, member.id)
            if informed and not (card and card["state"] == "published" and _current(guild, card)
                                 and not website_consent.given(website_consent.CARD_HIDDEN, member)):
                raise Refused(409, "no_card", "Show your member card first.")
            looking_now.start(member, game["id"], body["hours"], discord=body.get("discord", False))
            if informed:
                looking_alerts.started(member, game, looking_now.current(guild)[member.id][1], str(card["message_id"]))
        self.expires = 0.0

    async def alerts(self, _guild, member, body):
        """Register or remove one phone for messages about searches."""
        if (not isinstance(body, dict) or set(body) != {"token", "on", "language", "platform"}
                or not isinstance(body["on"], bool) or body["platform"] not in looking_alerts.PLATFORMS
                or not all(isinstance(body[name], str) for name in ("token", "language"))
                or not 0 < len(body["token"]) <= looking_alerts.MAX_TOKEN or not body["token"].isascii()):
            raise Refused(400, "invalid", "This change is not valid.")
        if body["on"] and not looking_alerts.available():
            raise Refused(409, "not_offered", "Messages on the phone are not offered here.")
        looking_alerts.register(member, body["token"], body["on"], body["language"])
