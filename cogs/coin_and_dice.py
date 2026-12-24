"""Keeps the buttons of #coin-and-dice working after a restart. The game lives in services/coin_and_dice.py."""
from services.coin_and_dice import PlayView


async def setup(bot):
    bot.add_view(PlayView())
