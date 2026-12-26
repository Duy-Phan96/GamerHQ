"""/roll and the buttons of #coin-and-dice. The game lives in services/coin_and_dice.py."""
import discord
from discord import app_commands
from discord.ext import commands

from services import coin_and_dice as game


class CoinAndDice(commands.Cog):
    roll = app_commands.Group(name='roll', description='Roll dice or flip a coin; only you see the result',
                              guild_only=True)

    @roll.command(name='dice1', description='Roll one die')
    async def dice1(self, interaction: discord.Interaction):
        await game.play(interaction, game.ONE_DIE)

    @roll.command(name='dice2', description='Roll two dice')
    async def dice2(self, interaction: discord.Interaction):
        await game.play(interaction, game.TWO_DICE)

    @roll.command(name='coin', description='Flip a coin')
    async def coin(self, interaction: discord.Interaction):
        await game.play(interaction, game.COIN)


async def setup(bot):
    bot.add_view(game.PlayView())  # Keeps the buttons working after a restart.
    bot.add_dynamic_items(game.ShareButton)
    await bot.add_cog(CoinAndDice())
