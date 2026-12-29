"""Say Hi on member cards and in ``/profile member`` (owner 2026-12-29).

The bot sends one private message that names the sender and links their Discord
profile. Once per Berlin calendar day for each member, at most ``DAILY_LIMIT``
members a day. On the own card the same button turns these messages off and on,
so no answer inside a private message is needed.
"""
import asyncio
import json
import logging
from weakref import WeakValueDictionary

import discord

from database import db, tenants
from services.progression_dailies import next_reset, today

log = logging.getLogger(__name__)
CUSTOM_ID = "gamerhq:say-hi:"
DAILY_LIMIT = 5
UNAVAILABLE = "Say Hi is unavailable right now. Please try again."
_locks = WeakValueDictionary()


class SayHiError(ValueError):
    """A member-facing reason why no message was sent."""


def _key(guild_id):
    return f"say_hi:{int(guild_id)}"


def _off_key(guild_id, member_id):
    return f"say_hi_off:{int(guild_id)}:{int(member_id)}"


def enabled(guild_id, member_id):
    """Whether this member accepts Say Hi messages; on until they turn it off."""
    return db.get_setting(_off_key(guild_id, member_id)) != "1"


def set_enabled(guild_id, member_id, value):
    tenants.require_guild(guild_id)
    db.set_setting(_off_key(guild_id, member_id), "" if value else "1")


def _load(guild_id, day):
    """Today's "sender:recipient" pairs; earlier days are dropped on the next save."""
    stored = json.loads(db.get_setting(_key(guild_id)) or "{}")
    return stored["pairs"] if stored.get("day") == day else []


def _message(guild, sender, card_link):
    from services.member_card_buttons import profile_url
    name = discord.utils.escape_markdown(sender.display_name.replace("<", "‹"))
    text = (f"👋 **{name}** (<@{sender.id}>) says hi from **{discord.utils.escape_markdown(guild.name)}**!\n"
            "Open their profile to write back.\n"
            "-# Don't want these? Press **Say Hi** on your own member card to turn them off.")
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Open Profile", emoji="💬", url=profile_url(sender.id)))
    if card_link:
        view.add_item(discord.ui.Button(label="My Member Card", url=card_link))
    return text, view


async def send(guild, sender, recipient_id, *, now=None):
    """Send one Say Hi; raises SayHiError with the reason when nothing was sent."""
    tenants.require_guild(guild.id)
    if sender.bot:
        raise SayHiError("Use Say Hi as a server member.")
    if sender.is_timed_out():
        raise SayHiError("You can't use Say Hi during a timeout.")
    try:
        recipient = await guild.fetch_member(recipient_id)
    except discord.NotFound:
        raise SayHiError("This member is no longer on the server.") from None
    if recipient.bot:
        raise SayHiError("Bots can't read Say Hi messages.")
    from services.profile_directory_service import card_link
    link = await card_link(guild, recipient_id)
    async with _locks.setdefault(guild.id, asyncio.Lock()):
        if not enabled(guild.id, recipient_id):
            raise SayHiError(f"<@{recipient_id}> has turned Say Hi messages off. **Message** opens their profile.")
        day, pair = today(now), f"{sender.id}:{recipient_id}"
        pairs = _load(guild.id, day)
        if pair in pairs:
            raise SayHiError(f"You already said hi to <@{recipient_id}> today. "
                             f"You can do it again <t:{next_reset(now)}:R>.")
        if sum(item.startswith(f"{sender.id}:") for item in pairs) >= DAILY_LIMIT:
            raise SayHiError(f"You can say hi to {DAILY_LIMIT} members a day. More <t:{next_reset(now)}:R>.")
        # Saved before sending: a lost answer from Discord never leads to a second message.
        db.set_setting(_key(guild.id), json.dumps({"day": day, "pairs": [*pairs, pair]}))
        text, view = _message(guild, sender, link)
        try:
            await recipient.send(text, view=view, allowed_mentions=discord.AllowedMentions.none())
        except discord.Forbidden:
            raise SayHiError(f"<@{recipient_id}> doesn't accept private messages from this server, "
                             "so nothing was sent.") from None


class SayHiButton(discord.ui.DynamicItem[discord.ui.Button], template=CUSTOM_ID + r"(?P<member>[1-9][0-9]{0,19})"):
    """Survives restarts: the custom ID names the member of the card."""

    def __init__(self, member_id):
        super().__init__(discord.ui.Button(label="Say Hi", emoji="👋", style=discord.ButtonStyle.secondary,
                                           custom_id=f"{CUSTOM_ID}{member_id}"))
        self.member_id = member_id

    @classmethod
    async def from_custom_id(cls, _interaction, _item, match):
        return cls(int(match["member"]))

    async def callback(self, interaction):
        guild, user = interaction.guild, interaction.user
        if guild is None or not isinstance(user, discord.Member):
            return await interaction.response.send_message("Use Say Hi on the server.", ephemeral=True)
        if user.id == self.member_id:
            view = SettingView(guild.id, user.id)
            return await interaction.response.send_message(view.text(), view=view, ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            await send(guild, user, self.member_id)
            text = f"👋 <@{self.member_id}> got a private message that you say hi, with a link to your profile."
        except SayHiError as exc:
            text = str(exc)
        except Exception as exc:
            log.warning("Say Hi failed guild=%s error=%s", guild.id, type(exc).__name__)
            text = UNAVAILABLE
        await interaction.followup.send(text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


class SettingView(discord.ui.View):
    """The private on/off switch behind Say Hi on the own card."""

    def __init__(self, guild_id, member_id):
        super().__init__(timeout=600)
        self.guild_id, self.member_id = guild_id, member_id
        self._label()

    def _label(self):
        self.switch.label = "Turn Off" if enabled(self.guild_id, self.member_id) else "Turn On"

    def text(self):
        state = "on" if enabled(self.guild_id, self.member_id) else "off"
        return (f"👋 Say Hi messages are **{state}** for you.\n"
                "While they are on, members can say hi once a day and you get a private message with their profile.")

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def switch(self, interaction, _button):
        set_enabled(self.guild_id, self.member_id, not enabled(self.guild_id, self.member_id))
        self._label()
        await interaction.response.edit_message(content=self.text(), view=self)
