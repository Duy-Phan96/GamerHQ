"""Least-privilege publishing access for the separately deployed Amazon and Awin bots."""
import discord

from services.music_bot_service import DENIED_RIGHTS
from services.instant_gaming_service import BOT_RIGHTS
from services.onboarding_service import guide_overwrites


AWIN_LABEL = 'Awin bot #random-coupons access'


def publisher(name):
    """Integration whose bot may post on this board."""
    return 'awin' if name == 'electricity' else 'amazon'


def configured_bot(guild, name='amazon'):
    from services.bot_group_service import member
    return member(guild, publisher(name))


def deniable(guild):
    """Discord refuses the whole overwrite (403) when it names a right GamerHQ itself lacks.

    manage_roles in a channel overwrite is reserved for administrators, even for a deny.
    """
    own = getattr(getattr(guild, 'me', None), 'guild_permissions', None)
    if own is None or own.administrator:
        return DENIED_RIGHTS
    return tuple(bit for bit in DENIED_RIGHTS if bit != 'manage_roles' and getattr(own, bit))


def publisher_overwrite(existing=None, denied=DENIED_RIGHTS):
    value = discord.PermissionOverwrite.from_pair(*existing.pair()) if existing else discord.PermissionOverwrite()
    for bit in denied:
        setattr(value, bit, False)
    for bit in BOT_RIGHTS:
        setattr(value, bit, True)
    return value


def channel_overwrites(channel, name='amazon', *, bot=None):
    """Public read-only board plus the one verified bot that posts there."""
    rights = guide_overwrites(channel)
    bot = bot or configured_bot(channel.guild, name)
    if bot:
        rights[bot] = publisher_overwrite(rights.get(bot), deniable(channel.guild))
    # Preserve an explicitly adopted public-board exception (for example the
    # owner's reviewed @everyone send_messages choice) just like other managed
    # Marketplace boards. Amazon publisher access remains independently scoped.
    from services.channel_change_service import public_policy
    return public_policy(channel.guild, name, rights)


def category_overwrites(category, rights, *, bot=None):
    """Allow the verified publisher to see Marketplace without category-wide posting."""
    bot = bot or configured_bot(category.guild)
    if bot:
        value = discord.PermissionOverwrite.from_pair(*rights.get(bot, category.overwrites_for(bot)).pair())
        for bit in deniable(category.guild):
            setattr(value, bit, False)
        value.view_channel = True
        value.read_message_history = True
        value.send_messages = False
        value.embed_links = None
        value.attach_files = None
        rights[bot] = value
    return rights


async def repair(channel, name='amazon'):
    """Repair only this board; identity may use one exact member fetch."""
    from services.bot_group_service import fetch_member
    from services.channel_change_service import edit
    bot = await fetch_member(channel.guild, publisher(name))
    rights = channel_overwrites(channel, name, bot=bot)
    if channel.overwrites == rights:
        return bot
    own = channel.permissions_for(channel.guild.me)
    if own.administrator:
        await edit(channel, overwrites=rights, reason='GamerHQ publisher bot access')
        return bot
    # Without Administrator, Discord refuses (403) an edit that names a right GamerHQ does
    # not hold here, and one full edit names them all. Change one target at a time, the
    # publisher first, and leave optional rights that cannot be granted as they are.
    from services.channel_change_service import expect, permissions
    lacking = [bit for bit in BOT_RIGHTS if bot and not getattr(own, bit)]
    if lacking:
        raise RuntimeError('GamerHQ itself lacks ' + ', '.join(lacking) + ' in this channel')
    current = dict(channel.overwrites)
    for target in sorted(rights, key=lambda target: target != bot):
        value = _grantable(current.get(target), rights[target], own)
        if value == current.get(target, discord.PermissionOverwrite()):
            continue
        current[target] = value
        expect(channel.guild, channel.id, permissions=permissions(current))
        await channel.set_permissions(target, overwrite=value, reason='GamerHQ publisher bot access')
    return bot


def _grantable(old, new, own):
    """The new overwrite, keeping the old value of every right GamerHQ does not hold."""
    old = old or discord.PermissionOverwrite()
    value = discord.PermissionOverwrite.from_pair(*new.pair())
    for (bit, before), (_, after) in zip(old, new):
        if before != after and not getattr(own, bit):
            setattr(value, bit, before)
    return value


def diagnostics(guild):
    from services.support_service import AMAZON_BOARDS, resource
    from services.bot_group_service import member
    from services.channel_change_service import removed
    from services.server_service import ServerMessageError
    label = 'Amazon bot #amazon access'
    bot = member(guild, 'amazon')
    try:
        boards = {name: resource(guild, name) for name in AMAZON_BOARDS if not removed(guild, name)}
    except ServerMessageError as exc:
        return (label, 'MANUAL_REVIEW', str(exc))
    if not bot:
        return (label, 'WARN',
                'Select the installed Amazon bot in /server manage → Community Features → Integrations, then run Preview Fixes.')
    if not boards.get('amazon'):
        return (label, 'WARN', 'Managed #amazon channel is unavailable; review Marketplace first.')
    drifted = [name for name, channel in boards.items() if channel and not _access_ok(channel, bot)]
    if drifted:
        return (label, 'REPAIRABLE', 'Amazon publisher permissions drifted in ' + ', '.join('#' + n for n in drifted)
                + '; Preview Fixes can restore the scoped overwrite.')
    return (label, 'PASS', 'Verified bot has posting/embed access only on the managed Amazon boards.')


def awin_diagnostics(guild):
    """Nothing to report until the owner selects the optional Awin bot."""
    from services.bot_group_service import member
    from services.server_service import ServerMessageError
    from services.support_service import resource
    bot = member(guild, 'awin')
    if bot is None:
        return None
    try:
        board = resource(guild, 'electricity')
    except ServerMessageError as exc:
        return (AWIN_LABEL, 'MANUAL_REVIEW', str(exc))
    if board is None:
        return None
    if _access_ok(board, bot):
        return (AWIN_LABEL, 'PASS', 'Verified bot has posting/embed access only in #random-coupons.')
    return (AWIN_LABEL, 'REPAIRABLE', 'Awin bot may not post in #random-coupons; Preview Fixes can set the scoped overwrite.')


def _access_ok(channel, bot):
    explicit = all(getattr(channel.overwrites_for(bot), bit) is True for bit in BOT_RIGHTS)
    effective = all(getattr(channel.permissions_for(bot), bit) for bit in BOT_RIGHTS)
    safe = not any(getattr(channel.overwrites_for(bot), bit) is True for bit in DENIED_RIGHTS)
    return explicit and effective and safe and bool(
        channel.category and channel.category.overwrites_for(bot).view_channel is not False)
