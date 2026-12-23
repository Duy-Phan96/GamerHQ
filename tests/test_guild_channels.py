import asyncio
import unittest
from types import SimpleNamespace

import discord

from services.guild_channels import fetch_channels


def _text(ident, name):
    return {"id": str(ident), "type": 0, "name": name, "position": 0, "guild_id": "1",
            "permission_overwrites": [], "nsfw": False, "parent_id": None}


class FakeHttp:
    def __init__(self, data):
        self.data = data

    async def get_all_guild_channels(self, guild_id):
        return self.data


class GuildChannelsTests(unittest.TestCase):
    def test_skips_unknown_channel_type_instead_of_failing(self):
        data = [_text(10, "general"), {"id": "20", "type": 20, "name": "server-hub", "position": 1}]

        class Guild:
            id = 1

            async def fetch_channels(self):
                raise discord.InvalidData("Unknown channel type 20 for channel ID 20.")

        guild = Guild()
        guild._state = SimpleNamespace(http=FakeHttp(data))
        captured = []
        import services.guild_channels as module
        original = module._guild_channel_factory
        try:
            # Build with a stand-in constructor; real TextChannel needs a full state.
            module._guild_channel_factory = lambda kind: (
                (lambda guild, state, data: captured.append(data["id"]) or data["id"]), None) if kind == 0 else (None, None)
            result = asyncio.run(fetch_channels(guild))
        finally:
            module._guild_channel_factory = original
        self.assertEqual(result, ["10"])
        self.assertEqual(captured, ["10"])

    def test_uses_library_result_when_all_types_are_known(self):
        class Guild:
            id = 1

            async def fetch_channels(self):
                return ["a", "b"]

        self.assertEqual(asyncio.run(fetch_channels(Guild())), ["a", "b"])

    def test_type_20_is_unknown_to_discord_py(self):
        from discord.channel import _guild_channel_factory
        self.assertIsNone(_guild_channel_factory(20)[0])


if __name__ == "__main__":
    unittest.main()
