"""/looking-for: start or end a search for players in Discord (owner 2027-01-01).

The same search as on the website; services/looking_posts.py shows it. Games without their own
role come from Steam and share one card in #gaming-chat.
"""
import logging
import re

import discord
from discord import app_commands
from discord.ext import commands

from database import db
from services import looking_now, looking_posts, steam_games
from services.event_game_link import _names, _norm, search_games

log = logging.getLogger(__name__)
STOP = "stop"
LINK = re.compile(r"://|www\.|discord\.(gg|com)|\.gg/", re.IGNORECASE)


class NotFound(Exception):
    """The text for the member."""


def _own(text, games):
    """The library game with exactly this name or alias."""
    query = _norm(text)
    return next((game for game in games if query == _names(game)[0]),
                next((game for game in games if query and query in _names(game)), None))


async def suggestions(member, text):
    """[(label, value)]: a running search first, then our games, then Steam."""
    games, held = db.get_selector_games(), {role.id for role in member.roles}
    text = text.strip()
    found = []
    if member.id in looking_now.current(member.guild) and (not text or "end my search".startswith(text.casefold())):
        found.append(("⏹️ End my search", STOP))
    mine = search_games(text, games) if text else [game for game in games if int(game["role_id"]) in held]
    found += [(game["name"], str(game["id"])) for game in mine]
    try:
        steam = await steam_games.search(text) if len(found) < 25 else []
    except steam_games.Unavailable:
        steam = []
    found += [(f"{name[:90]} · Steam", f"steam:{app_id}") for app_id, name in steam if _own(name, games) is None]
    return [(label[:100], value) for label, value in found[:25]]


async def resolve(text):
    """(game ID, name) for a chosen suggestion or typed name."""
    games = db.get_selector_games()
    game = next((game for game in games if str(game["id"]) == text), None) or _own(text, games)
    if game is None:
        app_id = text[6:] if re.fullmatch(r"steam:\d{1,10}", text) else next(
            (app_id for app_id, name in await steam_games.search(text, timeout=8) if _norm(name) == _norm(text)), None)
        name = await steam_games.name(app_id) if app_id else None
        if name is None:
            raise NotFound("I did not find this game. Type its name and pick it from the list.")
        game = _own(name, games)
        if game is None:
            return f"steam:{app_id}", name
    return game["id"], game["name"]


async def begin(member, text, hours, note):
    """Start the search and return the answer for the member."""
    guild, note = member.guild, " ".join((note or "").split())
    if LINK.search(note):
        raise NotFound("Please leave links out of the note.")
    game_id, name = await resolve(text)
    key, game = looking_posts.place(guild, game_id)
    if key != looking_posts.OTHER and int(game["role_id"]) not in {role.id for role in member.roles}:
        pick = next((channel for channel in guild.text_channels if channel.name.endswith("choose-your-games")), None)
        raise NotFound(f"Pick **{name}** in {pick.mention if pick else '#choose-your-games'} first, then you see its channel.")
    target = looking_posts.channel(guild, game)
    if target is None:
        raise NotFound(f"There is no channel for **{name}** right now.")
    steam = key == looking_posts.OTHER
    looking_now.start(member, game_id, hours, discord=True, note=note, name=name if steam else "")
    until = looking_now.current(guild)[member.id][1]
    await looking_posts.sync(guild)
    posted = looking_posts.shows(guild, key, member.id)
    return (f"✅ You are looking for players: **{discord.utils.escape_markdown(name)}** until <t:{until}:t>.\n"
            + (f"Others see it in {target.mention}." if posted else f"It appears in {target.mention} in a few minutes.")
            + ("" if steam else " If your member card is visible, it is also on gamerhq.app."))


async def end(member):
    looking_now.stop(member.guild.id, member.id)
    await looking_posts.sync(member.guild)
    return "⏹️ Your search has ended."


class EndView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="End Search", emoji="⏹️", style=discord.ButtonStyle.secondary, custom_id="looking_for:end")
    async def stop_search(self, interaction: discord.Interaction, _button):
        await interaction.response.defer()
        await interaction.edit_original_response(content=await end(interaction.user), view=None)


class LookingFor(commands.Cog):
    @app_commands.command(name="looking-for", description="Find players: show others what you want to play right now")
    @app_commands.guild_only()
    @app_commands.describe(game="Type the name: our games and every game on Steam", hours="How long you are looking (2 hours if empty)",
                           note="Optional: mode, rank, platform or language")
    @app_commands.choices(hours=[app_commands.Choice(name=f"{hours} hour{'s' if hours > 1 else ''}", value=hours)
                                 for hours in looking_now.HOURS])
    async def looking_for(self, interaction: discord.Interaction, game: app_commands.Range[str, 1, 100], hours: int = 2,
                          note: app_commands.Range[str, 1, 100] | None = None):
        await interaction.response.defer(ephemeral=True, thinking=True)
        view = discord.utils.MISSING
        try:
            if game == STOP:
                text = await end(interaction.user)
            else:
                text, view = await begin(interaction.user, game, hours, note), EndView()
        except NotFound as error:
            text = str(error)
        except steam_games.Unavailable:
            text = "Steam is not answering right now. Please try again in a few minutes."
        await interaction.followup.send(text, view=view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @looking_for.autocomplete("game")
    async def games(self, interaction: discord.Interaction, current: str):
        return [app_commands.Choice(name=label, value=value) for label, value in await suggestions(interaction.user, current)]


async def setup(bot):
    bot.add_view(EndView())  # keeps the button working after a restart
    await bot.add_cog(LookingFor())
