import logging
import asyncio
import time
import discord
from discord.ext import commands

from database import db
from services.discord_permissions import unsupported_overwrite_bits
from services import streamer_voice
from services.game_area_safety import area_lock
from services.temp_voice_service import (empty_cleanup, forget, restrict_legacy_owner,
    global_generator, creation_issue, creation_overwrites)


GLOBAL_VOICE_CATEGORY = "🔊 VOICE CHANNELS"
GLOBAL_CREATE_VOICE = "➕ Create Voice"
LEGACY_GLOBAL_VOICES = {"🎮 Gaming 1", "🎮 Gaming 2"}


class VoiceGenerator(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._creation_locks = {}
        self._last_creation = {}

    @staticmethod
    def _global_category(guild: discord.Guild):
        return next(
            (c for c in guild.categories if c.name.casefold() == GLOBAL_VOICE_CATEGORY.casefold()),
            None,
        )

    async def ensure_global_voice_structure(self, guild: discord.Guild):
        """Keep the public GamerHQ voice area aligned with the agreed blueprint."""
        category = self._global_category(guild)
        if category is None:
            return

        generator = next(
            (
                c for c in category.voice_channels
                if c.name.casefold() == GLOBAL_CREATE_VOICE.casefold()
            ),
            None,
        )
        if generator is None:
            try:
                await guild.create_voice_channel(
                    GLOBAL_CREATE_VOICE,
                    category=category,
                    reason="GamerHQ global Create Voice generator",
                )
            except (discord.Forbidden, discord.HTTPException):
                pass

        # Gaming 1 / Gaming 2 were the old static rooms. The user explicitly
        # replaced them with the global Create Voice generator. Never kick
        # users out: an occupied legacy room is left alone until it is empty.
        for channel in list(category.voice_channels):
            if channel.name in LEGACY_GLOBAL_VOICES and not channel.members:
                try:
                    await channel.delete(reason="Replaced by GamerHQ global Create Voice")
                except (discord.Forbidden, discord.HTTPException):
                    pass

    async def cleanup_empty_temp_channels(self, guild):
        for channel_id in db.get_temp_voice_ids():
            channel = guild.get_channel(channel_id)
            if channel is None:
                logging.getLogger(__name__).warning('Temporary voice %s absent from guild %s cache; retained for /server health review.', channel_id, guild.id)
                continue
            try:
                if isinstance(channel, discord.VoiceChannel) and not channel.members:
                    await empty_cleanup(channel)
                elif isinstance(channel, discord.VoiceChannel):
                    await restrict_legacy_owner(channel)
            except discord.HTTPException:
                logging.getLogger(__name__).exception('Temporary voice recovery failed channel=%s; tracking retained.', channel_id)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        if db.get_temp_voice(channel.id):
            forget(channel.id)

    async def _create_global_temp_voice(self, member: discord.Member, generator: discord.VoiceChannel):
        return await self._create_room(member, generator, 0, f"🔊 {member.display_name}'s Room")

    @staticmethod
    def _still_joined(member, generator):
        # Voice-state dispatch can be queued behind the member creation lock.
        # Read the current gateway state, not only the original event payload.
        state = member.voice
        return state is not None and state.channel is not None and state.channel.id == generator.id

    async def _existing_room(self, member, generator, game_id, *, streamer=False):
        """Reuse only the member's own tracked room in this exact area."""
        guild = member.guild
        for cid in db.get_temp_voice_ids():
            row = db.get_temp_voice(cid)
            if not row or row['host_id'] != member.id or row['game_id'] != game_id:
                continue
            if streamer_voice.is_room(cid) != streamer:
                continue  # A public room and a streamer room are separate areas.
            channel = guild.get_channel(cid)
            if channel is None:
                try:
                    channel = await guild.fetch_channel(cid)
                except discord.NotFound:
                    raise ValueError('Tracked temporary voice channel is missing; review its saved binding.') from None
            if (not isinstance(channel, discord.VoiceChannel) or channel.guild.id != guild.id
                    or channel.category_id != generator.category_id):
                raise ValueError('Tracked temporary voice ownership or placement needs review.')
            return channel
        return None

    async def _create_room(self, member, generator, game_id, name, *, role=None, streamer=False):
        """Reuse tracked rooms on retry; never move someone who left the generator."""
        guild = member.guild
        if not self._still_joined(member, generator):
            return
        issue = creation_issue(guild, generator)
        if issue:
            logging.getLogger(__name__).warning('Temporary voice blocked: %s', issue)
            return
        try:
            temp = await self._existing_room(member, generator, game_id, streamer=streamer)
        except (ValueError, discord.HTTPException, TimeoutError) as exc:
            logging.getLogger(__name__).warning('Temporary voice tracking needs review: %s', type(exc).__name__)
            return
        if not self._still_joined(member, generator):
            return
        reservation = f'temp_voice_creation:{guild.id}:{member.id}:{game_id}' + (':streamer' if streamer else '')
        if temp is None:
            if db.get_setting(reservation):
                logging.getLogger(__name__).warning('Temporary voice creation pending; owner review required before another create.')
                return
            overwrites = creation_overwrites(member, generator, role=role,
                                             base=generator.overwrites if streamer else None)
            unsupported = unsupported_overwrite_bits(guild.me.guild_permissions, overwrites)
            if unsupported.value:
                logging.getLogger(__name__).warning('Temporary voice blocked: unsupported overwrite flags.')
                return
            db.set_setting(reservation, str(generator.id))
            try:
                temp = await guild.create_voice_channel(name=name, category=generator.category, overwrites=overwrites,
                    reason="GamerHQ temporary voice")
            except (discord.HTTPException, TimeoutError) as exc:
                if isinstance(exc, discord.HTTPException) and exc.status in (400, 403, 404):
                    db.set_setting(reservation, '')
                logging.getLogger(__name__).warning('Temporary voice creation unconfirmed: %s; review /server health.',
                                                    type(exc).__name__)
                return
            if streamer:
                db.set_setting(streamer_voice.room_key(temp.id), '1')
            db.add_temp_voice(temp.id, member.id, game_id)
        db.set_setting(reservation, '')
        if not self._still_joined(member, generator):
            # Keep the tracked room for occupancy-aware cleanup; no stale forced move.
            return temp
        try:
            await member.move_to(temp, reason="GamerHQ Create Voice")
        except (discord.HTTPException, TimeoutError):
            logging.getLogger(__name__).warning('Temporary voice move failed; room tracking retained for recovery.')
        return temp

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        channel = after.channel
        global_entry, _ = global_generator(member.guild) if channel and not member.bot else (None, '')
        streamer_entry = streamer_voice.generator(member.guild) if channel and not member.bot else None
        tracked = channel and any(entry is not None and channel.id == entry.id
                                  for entry in (global_entry, streamer_entry))
        generator = channel and (
            tracked
            or db.get_streamer_profile_by_create_voice(member.guild.id, channel.id)
            or any(g['create_voice_channel_id'] == channel.id for g in db.get_area_games()))
        if not member.bot and generator and before.channel != channel:
            key = (member.guild.id, member.id)
            async with self._creation_locks.setdefault(key, asyncio.Lock()):
                # Gateway duplicates and rapid reconnects must not create many rooms.
                if not tracked:
                    recent = time.monotonic() - self._last_creation.get(key, float('-inf')) < 5
                else:
                    recent = False  # The room's persisted ownership is the idempotency guard.
                if recent:
                    if before.channel and db.get_temp_voice(before.channel.id):
                        await empty_cleanup(before.channel)
                    return
                self._last_creation[key] = time.monotonic()
                await self._handle_voice_state_update(member, before, after)
        else:
            await self._handle_voice_state_update(member, before, after)

    async def _handle_voice_state_update(self, member, before, after):
        if before.channel == after.channel:
            return
        if member.bot:
            if before.channel and db.get_temp_voice(before.channel.id):
                await empty_cleanup(before.channel)
            return

        # Joined a Create Voice generator.
        if after.channel:
            # Global public generator in VOICE CHANNELS.
            global_entry, _ = global_generator(member.guild)
            if global_entry is not None and after.channel.id == global_entry.id:
                await self._create_global_temp_voice(member, after.channel)
            elif (entry := streamer_voice.generator(member.guild)) is not None and after.channel.id == entry.id:
                await self._create_room(member, after.channel, 0, f"🎥 {member.display_name}'s Room"[:100], streamer=True)
            else:
                # Optional Streamer-area Create Voice generator.
                streamer_profile = db.get_streamer_profile_by_create_voice(member.guild.id, after.channel.id)
                if streamer_profile:
                    streamer_cog = self.bot.get_cog("Streamer")
                    if streamer_cog:
                        temp = await streamer_cog.create_streamer_temp_voice(member.guild, member, streamer_profile)
                        if temp:
                            await member.move_to(temp, reason="GamerHQ Streamer Create Voice")
                    return

                # Per-game Create Voice generator.
                games = db.get_area_games()
                game = next(
                    (g for g in games if g["create_voice_channel_id"] == after.channel.id),
                    None,
                )
                if game:
                    async with area_lock(game["id"]):
                        game = db.get_game_by_id(game["id"])
                        if not game or not game.get("category_id") or not game.get("area_enabled"):
                            return
                        category = member.guild.get_channel(game["category_id"])
                        role = member.guild.get_role(game["role_id"])
                        if (not isinstance(category, discord.CategoryChannel) or role is None
                                or after.channel.category_id != category.id):
                            logging.getLogger(__name__).warning('Temporary voice skipped: stale game area mapping game=%s', game['id'])
                            return
                        await self._create_room(member, after.channel, game["id"],
                            f"🔊 {member.display_name}'s Party", role=role)

        # Remove any tracked temporary channel once empty.
        if before.channel and before.channel.id in set(db.get_temp_voice_ids()):
            if len(before.channel.members) == 0:
                await empty_cleanup(before.channel)

        # If one of the old Gaming rooms was occupied during startup, remove it
        # automatically after the final member leaves.
        if (
            before.channel
            and before.channel.name in LEGACY_GLOBAL_VOICES
            and before.channel.category
            and before.channel.category.name.casefold() == GLOBAL_VOICE_CATEGORY.casefold()
            and len(before.channel.members) == 0
        ):
            try:
                await before.channel.delete(reason="Replaced by GamerHQ global Create Voice")
            except (discord.Forbidden, discord.HTTPException):
                pass


async def setup(bot):
    await bot.add_cog(VoiceGenerator(bot))
