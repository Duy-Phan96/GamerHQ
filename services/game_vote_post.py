"""The game night vote in #discussions (owner 2026-12-24: on Discord instead of the website).

One lasting forum post by the bot, created by Apply Template. It shows this week's standings
and is edited in place after every vote. When a week with votes ends, the post gets one short
message with the winner, which also moves it up in the forum. Votes: services/game_vote.py.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging

import discord

from database import db
from services import community_forums as forums, game_vote
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
FORUM, NAME = "discussions", "game-night-vote"
TITLE = "🗳️ Game Night Vote"
SHOWN = 10
_locks: dict[int, asyncio.Lock] = {}


def _shown_key(guild):
    return f"game_vote_shown:{guild.id}"


def _names():
    return {game["id"]: game["name"] for game in db.get_selector_games()}


def _bold_safe(name):
    """Shortened, so ten games and a tie always fit into one Discord message (2,000 characters)."""
    return discord.utils.escape_markdown(name if len(name) <= 60 else name[:59] + "…")


def _votes(count):
    return f"{count} {'vote' if count == 1 else 'votes'}"


def ranking(guild):
    """[(game ID, name, votes)] of all games members can vote for, most votes first."""
    counts = game_vote.counts(guild)
    return sorted(((game, name, counts[game]) for game, name in _names().items()),
                  key=lambda row: (-row[2], row[1].casefold()))


def last_winner(guild):
    """'**Game** with 3 votes', or None when the last week had no votes."""
    last, names = game_vote.last(guild), _names()
    winners = [_bold_safe(names[game]) for game in last["games"] if game in names] if last else []
    if not winners:
        return None
    more = f" and {len(winners) - 5} more" if len(winners) > 5 else ""
    return f"**{', '.join(winners[:5])}**{more} with {_votes(last['votes'])}{' each' if len(winners) > 1 else ''}"


def text(guild):
    voted = [row for row in ranking(guild) if row[2]]
    lines = [f"{position}. **{_bold_safe(name)}** · {_votes(votes)}"
             for position, (_, name, votes) in enumerate(voted[:SHOWN], 1)]
    if len(voted) > SHOWN:
        lines.append(f"… and {len(voted) - SHOWN} more")
    winner = last_winner(guild)
    return ("**Which game should the next game night be about?**\n"
            "Press **Vote** and pick a game. You have one vote per week and can change it any time. "
            "Only the numbers are shown, never who voted.\n\n"
            f"**This week** · ends <t:{game_vote.ends_at()}:R>\n"
            + ("\n".join(lines) or "No votes yet. Be the first!")
            + (f"\n\n**Last week:** {winner}" if winner else "")
            + "\n\nThe event team uses the result to plan game nights. "
              "Tell others below why your game should win!")


def pending(guild):
    if forums.managed_forum(guild, FORUM) is None or db.get_setting(forums.welcome_key(guild, NAME)):
        return []
    return ["[FORUM] Create the Game Night Vote post in #discussions"]


async def _update(guild, forum):
    content = text(guild)
    message, edited = await forums.update_starter(guild, NAME, forum, content, PostView())
    if message is not None:
        db.set_setting(_shown_key(guild), hashlib.sha256(content.encode()).hexdigest())
    return edited


async def ensure(guild, changed, failed):
    """Apply Template: create the post once, later only bring it up to date."""
    forum = forums.managed_forum(guild, FORUM)
    if forum is None:
        return
    async with _locks.setdefault(guild.id, asyncio.Lock()):
        key = forums.welcome_key(guild, NAME)
        try:
            if db.get_setting(key):
                try:
                    if await _update(guild, forum):
                        changed.append("[FORUM] Updated the Game Night Vote post in #discussions")
                    return
                except discord.NotFound:
                    db.set_setting(key, "")  # Deleted by hand: create it again below.
            tags = [tag for tag in forum.available_tags if not tag.moderated]
            tag = next((tag for tag in tags if tag.name == "Polls"), tags[0] if tags else None)
            created = await forum.create_thread(
                name=TITLE, content=text(guild), view=PostView(), applied_tags=[tag] if tag else [],
                allowed_mentions=discord.AllowedMentions.none(), reason="GamerHQ game night vote")
            db.set_setting(key, getattr(created, "thread", created).id)
            changed.append("[FORUM] Created the Game Night Vote post in #discussions")
        except (ServerMessageError, discord.HTTPException) as error:
            failed.append(f"[FORUM] Game Night Vote post in #discussions: {str(error)[:200]}")


async def refresh(guild):
    """Show the current numbers; touches Discord only when they changed. Never creates the post."""
    forum = forums.managed_forum(guild, FORUM)
    if forum is None or not db.get_setting(forums.welcome_key(guild, NAME)):
        return
    async with _locks.setdefault(guild.id, asyncio.Lock()):
        if db.get_setting(_shown_key(guild)) != hashlib.sha256(text(guild).encode()).hexdigest():
            try:
                await _update(guild, forum)
            except discord.NotFound:
                db.set_setting(forums.welcome_key(guild, NAME), "")  # Apply Template offers it again.
                return
        winner = last_winner(guild)
        if not game_vote.claim_announcement(guild) or not winner:
            return
        post = int(db.get_setting(forums.welcome_key(guild, NAME)))
        thread = guild.get_thread(post) or await guild.fetch_channel(post)
        await thread.send(f"🏆 Last week's winner: {winner}. The new vote is open, press **Vote** at the top.",
                          allowed_mentions=discord.AllowedMentions.none())


async def refresh_safely(guild):
    try:
        await refresh(guild)
    except (ServerMessageError, discord.HTTPException) as error:
        log.warning("Game night vote post not updated in guild %s (%s)", guild.id, type(error).__name__)


class SearchModal(discord.ui.Modal, title="Search Game"):
    query = discord.ui.TextInput(label="Game", placeholder="e.g. Path of Exile. Empty shows all games.",
                                 required=False, max_length=100)

    def __init__(self, picker):
        super().__init__()
        self.picker = picker

    async def on_submit(self, interaction):
        await self.picker.search(interaction, str(self.query).strip())


class PickerView(discord.ui.View):
    """Private: choose, change or take back the own vote."""
    PAGE_SIZE = 25

    def __init__(self, member):
        super().__init__(timeout=600)
        self.member, self.page, self.note = member, 0, ""
        self.found = None  # Game IDs of the search, None = all games.
        self.selector = discord.ui.Select(placeholder="Choose a game", row=0)
        self.selector.callback = self.choose
        self.add_item(self.selector)
        self.show()

    def show(self):
        rows = [row for row in ranking(self.member.guild) if self.found is None or row[0] in self.found]
        self.own = game_vote.own(self.member)
        self.pages = max(1, -(-len(rows) // self.PAGE_SIZE))
        self.page = min(max(self.page, 0), self.pages - 1)
        shown = rows[self.page * self.PAGE_SIZE:(self.page + 1) * self.PAGE_SIZE]
        self.selector.options = [
            discord.SelectOption(label=name[:100], value=str(game), default=game == self.own,
                                 description=_votes(votes) if votes else None)
            for game, name, votes in shown] or [discord.SelectOption(label="No games yet", value="none")]
        self.selector.disabled = not shown
        self.previous.disabled, self.next.disabled = self.page == 0, self.page >= self.pages - 1
        self.remove.disabled = self.own is None

    def content(self):
        name = _names().get(self.own)
        return (f"{self.note}**Your vote:** {discord.utils.escape_markdown(name) if name else 'none yet'}\n"
                f"The vote ends <t:{game_vote.ends_at()}:R>. Games with the most votes come first "
                f"(page {self.page + 1} of {self.pages}).")

    async def redraw(self, interaction):
        self.show()
        await interaction.response.edit_message(content=self.content(), view=self,
                                                allowed_mentions=discord.AllowedMentions.none())

    async def save(self, interaction, game, note):
        game_vote.vote(self.member, game)
        self.note = note
        await self.redraw(interaction)
        await refresh_safely(self.member.guild)

    async def choose(self, interaction):
        game = next((game for game in _names() if str(game) == self.selector.values[0]), None)
        if game is None:
            self.note = "This game is no longer available. Your vote was not changed.\n\n"
            return await self.redraw(interaction)
        await self.save(interaction, game, "✅ Vote saved.\n\n")

    async def search(self, interaction, query):
        from services.event_game_link import search_games
        found = [game["id"] for game in search_games(query, db.get_selector_games())] if query else None
        if found == []:
            self.note = f"No game found for **{discord.utils.escape_markdown(query)}**.\n\n"
        else:
            self.found, self.page, self.note = found, 0, ""
        await self.redraw(interaction)

    async def turn(self, interaction, step):
        self.page, self.note = self.page + step, ""
        await self.redraw(interaction)

    @discord.ui.button(label="Previous Games", row=1)
    async def previous(self, interaction, button):
        await self.turn(interaction, -1)

    @discord.ui.button(label="Next Games", row=1)
    async def next(self, interaction, button):
        await self.turn(interaction, 1)

    @discord.ui.button(label="Search Game", emoji="🔎", style=discord.ButtonStyle.primary, row=1)
    async def find_game(self, interaction, button):
        await interaction.response.send_modal(SearchModal(self))

    @discord.ui.button(label="Remove My Vote", style=discord.ButtonStyle.danger, row=1)
    async def remove(self, interaction, button):
        await self.save(interaction, None, "Your vote was removed.\n\n")


async def open_picker(interaction):
    member = interaction.user
    if interaction.guild is None or not isinstance(member, discord.Member) or member.joined_at is None:
        return await interaction.response.send_message("Use this button inside the server.", ephemeral=True)
    view = PickerView(member)
    await interaction.response.send_message(view.content(), view=view, ephemeral=True,
                                            allowed_mentions=discord.AllowedMentions.none())


class PostView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Vote", emoji="🗳️", style=discord.ButtonStyle.primary,
                       custom_id="gamerhq:game-night-vote:vote")
    async def vote(self, interaction, button):
        await open_picker(interaction)
