"""Streamer Hub area: 🎥 STREAMERS category, streamer role, guide, calendar, events, cards.

Owner decision 2026-12-17: streamers get their own area. A recurring slot in which a
streamer plays with the community is one of GamerHQ's main selling points.

- `#streamer-schedule` (key `streamer-calendar`): public, read-only weekly plan
  (services/streamer_schedule.py). Slot cards are in `#events` like all others.
- `#streamer-cards`: public, read-only; one card per streamer.
- `#streamer-guide` (owner 2026-12-24, again its own channel): read-only for streamers. What
  they get, how to start, and the buttons **Set up Streamer Card**, **Request a Streamer
  Slot**, **Find Collab Partners**, **Get Featured** (services/streamer_reach.py, only once
  GamerHQ's own channels are known) and, while the public website API is on, **Card on
  Website** (own consent, services/website_consent.py).
- `#streamer-lounge`: forum only for streamers, to exchange setup, tools and tips, with
  search cards (services/streamer_collab.py) and one post in which the bot welcomes new
  streamers (services/streamer_welcome.py).
- **🔊 Streamer Lounge** and **➕ Create Streamer Voice**: voice for streamers and staff only
  (services/streamer_voice.py).
- `#streamer-events` was merged on 2026-12-22: never created again; an existing one stays
  until the owner archives it (services/channel_archive.py).
- Outside the area, **Apply as Streamer** on the applications board grants the role
  after an accepted application (existing reviewed recruitment flow).

The Host owns setup, IDs and permissions. The Event Manager Skill is unchanged.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time

import discord

from database import db, tenants
from services import website_consent
from services.onboarding_service import shown_name
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)

STREAMER = 'STREAMER_APPLICATION'
CATEGORY = 'streamers'
CATEGORY_NAME = '🎥 STREAMERS'
CHANNELS = {
    'streamer-calendar': '📅・streamer-schedule',
    'streamer-cards': '🎙️・streamer-cards',
    'streamer-guide': '📖・streamer-guide',
}
GUIDE = 'streamer-guide'
PUBLIC = frozenset(CHANNELS) - {GUIDE}
# Private forum where streamers help each other (setup, tools, growth).
LOUNGE = 'streamer-lounge'
LOUNGE_NAME = '💬・streamer-lounge'
LOUNGE_TAGS = ('Setup', 'Tools', 'Growth', 'Collab')
# Owner wish 2026-12-20: emojis in front of the lounge tags.
LOUNGE_TAG_EMOJIS = {'Setup': '🎛️', 'Tools': '🛠️', 'Growth': '📈', 'Collab': '🤝'}
GUIDE_HEADER = '# 🎥 Streamer Guide'
CARDS_HEADER = '# 🎙️ Our Streamers'
LOUNGE_REACTION = '👍'
CARD_LIMITS = {'link': 200, 'games': 100, 'when': 100, 'about': 300}
LINK_HOSTS = ('twitch.tv', 'youtube.com', 'youtu.be', 'kick.com', 'tiktok.com')


def area_key(guild_id):
    return f'streamer_area:{guild_id}'


def channel_key(guild_id, name):
    return f'managed_channel:{guild_id}:{name}'


def category_key(guild_id):
    return f'managed_category:{guild_id}:{CATEGORY}'


def active(guild):
    return db.get_setting(area_key(guild.id)) == '1'


# ---------------------------------------------------------------- role

def role_id(guild):
    """The reviewed Streamer team role, else the managed Streamer role (by stored ID)."""
    try:
        from services import team_recruitment_roles as roles
        bound = roles.mapping(guild, STREAMER)
        if isinstance(bound, dict) and type(bound.get('role_id')) is int:
            return bound['role_id']
    except (ValueError, KeyError, TypeError):
        pass
    raw = db.get_setting(f'managed_role:{guild.id}:streamer')
    return int(raw) if raw and raw.isdecimal() else None


def role(guild):
    rid = role_id(guild)
    return guild.get_role(rid) if rid else None


def is_streamer(member):
    rid = role_id(member.guild) if getattr(member, 'guild', None) is not None else None
    return bool(rid and any(held.id == rid for held in getattr(member, 'roles', ())))


# ---------------------------------------------------------------- resources

def channel(guild, name):
    raw = db.get_setting(channel_key(guild.id, name))
    found = guild.get_channel(int(raw)) if raw and raw.isdecimal() else None
    return found if found is not None and found in guild.text_channels else None


def forum(guild):
    raw = db.get_setting(channel_key(guild.id, LOUNGE))
    found = guild.get_channel(int(raw)) if raw and raw.isdecimal() else None
    return found if isinstance(found, discord.ForumChannel) else None


def category(guild):
    raw = db.get_setting(category_key(guild.id))
    found = guild.get_channel(int(raw)) if raw and raw.isdecimal() else None
    return found if isinstance(found, discord.CategoryChannel) else None


def _staff_roles(guild):
    from services.onboarding_service import is_staff
    return [r for r in guild.roles if is_staff(r)]


def desired_overwrites(guild, name, streamer_role, current=None):
    """Merge our targets into the existing overwrites; unrelated entries are kept."""
    result = dict(current or {})
    if name in PUBLIC:
        result[guild.default_role] = discord.PermissionOverwrite(
            view_channel=True, read_message_history=True, send_messages=False, add_reactions=True,
            send_messages_in_threads=False, create_public_threads=False, create_private_threads=False)
        if streamer_role is not None and streamer_role in result:
            # A public read-only board never needs a streamer write grant.
            result[streamer_role] = discord.PermissionOverwrite(send_messages=False)
    else:
        result[guild.default_role] = discord.PermissionOverwrite(view_channel=False, read_message_history=False)
        if streamer_role is not None:
            result[streamer_role] = streamer_guide_overwrite()
    result[guild.me] = discord.PermissionOverwrite(
        view_channel=True, read_message_history=True, send_messages=True, embed_links=True,
        manage_messages=True)
    for staff in _staff_roles(guild):
        result[staff] = discord.PermissionOverwrite(view_channel=True, read_message_history=True, send_messages=True)
    return result


def lounge_overwrites(guild, streamer_role, current=None):
    result = dict(current or {})
    result[guild.default_role] = discord.PermissionOverwrite(view_channel=False, read_message_history=False)
    if streamer_role is not None:
        result[streamer_role] = lounge_overwrite()
    result[guild.me] = discord.PermissionOverwrite(view_channel=True, read_message_history=True,
        send_messages=True, send_messages_in_threads=True, manage_threads=True, embed_links=True)
    for staff in _staff_roles(guild):
        result[staff] = discord.PermissionOverwrite(view_channel=True, read_message_history=True,
                                                    send_messages=True, send_messages_in_threads=True)
    return result


def lounge_overwrite():
    return discord.PermissionOverwrite(view_channel=True, read_message_history=True, send_messages=True,
                                       send_messages_in_threads=True, create_public_threads=True,
                                       attach_files=True, embed_links=True, add_reactions=True)


def streamer_guide_overwrite():
    return discord.PermissionOverwrite(view_channel=True, read_message_history=True, send_messages=False,
                                       send_messages_in_threads=False, create_public_threads=False,
                                       create_private_threads=False)


def is_guide_grant(channel_obj, role_obj, overwrite):
    """Recognize only the exact streamer grant on #streamer-lounge, #streamer-guide and the streamer voice."""
    guild = channel_obj.guild
    if role_obj.id != role_id(guild):
        return False
    from services import streamer_voice
    if streamer_voice.is_grant(channel_obj, overwrite):
        return True
    guide, lounge = channel(guild, 'streamer-guide'), forum(guild)
    return bool((guide is not None and guide.id == channel_obj.id and overwrite == streamer_guide_overwrite())
                or (lounge is not None and lounge.id == channel_obj.id and overwrite == lounge_overwrite()))


async def _map_role(guild, found, changed, failed):
    """Bind the Streamer role for Apply as Streamer once, through the reviewed inspection."""
    from services import team_recruitment_roles as roles
    if roles.mapping(guild, STREAMER):
        return
    try:
        _, signature = await roles.inspect_role(guild, STREAMER, found.id)
    except (ServerMessageError, discord.HTTPException, ValueError) as error:
        failed.append(f'[STREAMERS] Apply as Streamer role needs a check: {error}')
        return
    db.set_setting(roles.key(guild, STREAMER), json.dumps(signature))
    changed.append(f'[STREAMERS] ✅ Apply as Streamer grants {found.name}')


async def _category(guild, changed):
    from services.onboarding_service import alias
    found = category(guild)
    if found is None:
        named = [c for c in guild.categories if alias(c.name) in {'streamers', 'gamerhq-streamers'}]
        if len(named) > 1:
            raise ServerMessageError('Several STREAMERS categories exist; review manually.')
        found = named[0] if named else None
        if found is None:
            found = await guild.create_category(CATEGORY_NAME, reason='GamerHQ Streamer Hub')
            changed.append(f'[STREAMERS] ✅ Created category {CATEGORY_NAME}')
        db.set_setting(category_key(guild.id), found.id)
    if found.overwrites_for(guild.default_role).view_channel is False:
        # Public boards live here; a private category would hide them.
        from services.channel_change_service import edit
        rights = dict(found.overwrites)
        rights[guild.default_role] = discord.PermissionOverwrite(view_channel=True)
        await edit(found, overwrites=rights, reason='GamerHQ Streamer Hub public boards')
        changed.append('[STREAMERS] ✅ STREAMERS category made visible (boards stay read-only)')
    return found


async def _channel(guild, parent, name, streamer_role, changed):
    from services.onboarding_service import alias
    found = channel(guild, name)
    if found is None:
        named = [c for c in guild.text_channels if alias(c.name) == name]
        if len(named) > 1:
            raise ServerMessageError(f'Several #{name} channels exist; review manually.')
        if named:
            if named[0].category_id != parent.id:
                raise ServerMessageError(f'#{name} exists outside STREAMERS; move it there or rename it.')
            found = named[0]
        else:
            found = await parent.create_text_channel(
                CHANNELS[name], overwrites=desired_overwrites(guild, name, streamer_role, parent.overwrites),
                reason='GamerHQ Streamer Hub')
            changed.append(f'[STREAMERS] ✅ Created #{shown_name(name)}')
            if name == GUIDE and forum(guild) is not None:
                try:
                    await found.move(before=forum(guild), category=parent, reason='GamerHQ Streamer Hub')
                except (discord.HTTPException, ValueError):
                    log.info('Streamer guide stays at the end of STREAMERS guild=%s', guild.id)
        db.set_setting(channel_key(guild.id, name), found.id)
    rights = desired_overwrites(guild, name, streamer_role, found.overwrites)
    if found.overwrites != rights:
        from services.channel_change_service import edit
        await edit(found, overwrites=rights, reason='GamerHQ Streamer Hub access')
    return found


async def _lounge(guild, parent, streamer_role, changed):
    from services.onboarding_service import alias
    found = forum(guild)
    if found is None:
        named = [c for c in guild.channels if isinstance(c, discord.ForumChannel) and alias(c.name) == LOUNGE]
        if len(named) > 1:
            raise ServerMessageError('Several #streamer-lounge forums exist; review manually.')
        if named:
            if named[0].category_id != parent.id:
                raise ServerMessageError('#streamer-lounge exists outside STREAMERS; move it there or rename it.')
            found = named[0]
        else:
            found = await guild.create_forum(
                LOUNGE_NAME, category=parent, overwrites=lounge_overwrites(guild, streamer_role, parent.overwrites),
                topic='Streamers only: share your setup, tools and tips, and support each other.',
                available_tags=[discord.ForumTag(name=tag, emoji=LOUNGE_TAG_EMOJIS[tag]) for tag in LOUNGE_TAGS],
                default_reaction_emoji=LOUNGE_REACTION, reason='GamerHQ Streamer Hub')
            changed.append('[STREAMERS] ✅ Created forum #streamer-lounge')
        db.set_setting(channel_key(guild.id, LOUNGE), found.id)
    rights = lounge_overwrites(guild, streamer_role, found.overwrites)
    if found.overwrites != rights:
        from services.channel_change_service import edit
        await edit(found, overwrites=rights, reason='GamerHQ Streamer Hub access')
    tags = list(getattr(found, 'available_tags', None) or ())
    missing = [tag for tag in tags if tag.name in LOUNGE_TAG_EMOJIS and getattr(tag, 'emoji', None) is None]
    if missing:
        for tag in missing:
            tag.emoji = discord.PartialEmoji(name=LOUNGE_TAG_EMOJIS[tag.name])
        try:
            await found.edit(available_tags=tags, reason='GamerHQ Streamer Hub tag emojis')
            changed.append('[STREAMERS] ✅ Emojis for the #streamer-lounge tags')
        except discord.HTTPException:
            pass
    if getattr(found, 'default_reaction_emoji', None) is None:
        # Discord's forum checklist: a default reaction for posts (owner feedback 2026-12-20).
        try:
            await found.edit(default_reaction_emoji=LOUNGE_REACTION, reason='GamerHQ Streamer Hub reaction')
            changed.append('[STREAMERS] ✅ Default reaction 👍 for #streamer-lounge')
        except discord.HTTPException:
            pass
    return found


def _at(guild, name):
    target = forum(guild) if name == LOUNGE else channel(guild, name)
    return target.mention if target else f'#{shown_name(name)}'


def _voice(guild, which):
    from services import streamer_voice
    name = getattr(streamer_voice, which)
    found = streamer_voice.channel(guild, name)
    return found.mention if found else f'**{streamer_voice.CHANNELS[name]}**'


INVITE_LINE = '- 🔗 **Your own invite link** for your stream or bio.\n'


def guide_text(guild):
    """What streamers get, how to start and, once possible, more reach (owner 2026-12-24)."""
    from services import streamer_invites, streamer_reach
    from services.welcome_post import link
    return (f'{GUIDE_HEADER}\n\n'
            'Good to have you here! GamerHQ connects you with players and other streamers. '
            'Your channel and your style stay yours.\n\n'
            '**What you get**\n'
            f'- 📅 **Your own slot:** a regular time to play with the community. It is listed in '
            f'{_at(guild, "streamer-calendar")} and {link(guild, "public-events")}, and everyone who joins gets a reminder.\n'
            '- 🎧 **Your own event voice and chat:** your event has its own chat, and you open its voice channel '
            'whenever you want, also between two sessions.\n'
            '- 🌱 **Your own community:** players who like your event come back and stay in touch in its chat. '
            'Build a community with real bonds here.\n'
            f'- 🎙️ **Your Streamer Card:** your link, games and usual times in {_at(guild, "streamer-cards")}, '
            'visible to every member.\n'
            f'- 🔊 **Streamer voice:** meet in {_voice(guild, "LOUNGE")} or open a room with {_voice(guild, "CREATE")}. '
            'Only streamers and staff can see them.\n'
            + (INVITE_LINE if streamer_invites.is_enabled(guild) else '') +
            '- 🤝 **Collab partners:** find streamers of a similar size for a joint project of 1 to 4 weeks.\n'
            f'- 💬 **A place to talk shop:** setup, tools and growth in {_at(guild, LOUNGE)}, only for streamers '
            'and staff.\n\n'
            '**Start here**\n'
            '1. Set up your Streamer Card.\n'
            '2. Request your slot. The event team plans it with you in a private chat. Afterwards you host it and '
            'manage it under **My Events → Official Events**.\n'
            '3. Looking for someone to stream with? Post a search card.'
            + streamer_reach.guide_section())


def lounge_text(guild):
    """The pinned forum post: how to use the lounge; everything else is in the guide."""
    return ('# 💬 Streamer Lounge\n\n'
            f'This is your space to talk with other streamers. New here? Start in {_at(guild, GUIDE)}: your '
            'Streamer Card, your slot and everything else is there.\n\n'
            '**Talk shop:** press **New Post** and pick **Setup**, **Tools**, **Growth** or **Collab**. '
            'Only streamers and staff see this forum.\n\n'
            '**Find collab partners:** post a search card with team size, language, games and length (1–4 weeks). '
            'Streamers of a similar size press **I\'m Interested** and you plan it in the post. All cards have the '
            'tag **Collab**.\n\n'
            'Together we grow! 🌱')


async def ensure(guild, changed, failed):
    """Idempotent setup used by Apply Template and /lfg streamer-hub-setup."""
    tenants.require_guild(guild.id)
    from services import streamer_hub_service as hub
    try:
        streamer_role = role(guild) or await hub.ensure_role(guild)
        await _map_role(guild, streamer_role, changed, failed)
        parent = await _category(guild, changed)
        for name in CHANNELS:
            await _channel(guild, parent, name, streamer_role, changed)
        lounge = await _lounge(guild, parent, streamer_role, changed)
        from services.community_forums import ensure_starter
        await ensure_starter(guild, LOUNGE, lounge, changed, failed)
        from services import streamer_voice
        await streamer_voice.ensure(guild, parent, streamer_role, changed)
        db.set_setting(area_key(guild.id), '1')
        stale = db.get_setting(_guide_posted_key(guild)) != _guide_fingerprint(guild)
        if await publish_guide(guild) is not None and stale:
            changed.append('[STREAMERS] ✅ Streamer guide and buttons updated in #streamer-guide')
        from services import streamer_welcome
        await streamer_welcome.ensure_post(guild, lounge, changed)
        await publish_cards_intro(guild)
        from services import feature_guides
        await feature_guides.refresh(guild)
    except (ServerMessageError, discord.HTTPException, ValueError) as error:
        failed.append(f'[STREAMERS] {str(error)[:200]}')
        return False
    return True


def pending(guild):
    missing = [name for name in CHANNELS if channel(guild, name) is None]
    if forum(guild) is None:
        missing.append(LOUNGE)
    from services import streamer_voice
    if not missing and active(guild) and (voice := streamer_voice.missing(guild)):
        return ['[STREAMERS] Create voice channels for streamers and staff: ' + ', '.join(voice)]
    if not missing and role(guild) is not None and active(guild):
        return [] if db.get_setting(_guide_posted_key(guild)) == _guide_fingerprint(guild) else [
            '[STREAMERS] Update the streamer guide in #streamer-guide and the pinned post of #streamer-lounge']
    lines = ['[STREAMERS] Create the Streamer area: role 🎥 Streamer, '
             + ', '.join(f'#{shown_name(name)}' for name in (missing or [*CHANNELS, LOUNGE]))]
    if voice := streamer_voice.missing(guild):
        lines.append('[STREAMERS] Create voice channels for streamers and staff: ' + ', '.join(voice))
    return lines


def _guide_posted_key(guild):
    return f'streamer_guide_posted:{guild.id}'


def _guide_view(guild):
    from services import streamer_invites, streamer_reach
    return StreamerGuideView(website=website_consent.offered(guild), reach=bool(streamer_reach.options()),
                             invite=streamer_invites.is_enabled(guild))


def _guide_fingerprint(guild):
    """Current texts plus buttons, so a changed guide shows up in the Apply Template preview."""
    buttons = [item.custom_id for item in _guide_view(guild).children]
    return hashlib.sha256('\n'.join((guide_text(guild), lounge_text(guild), *buttons)).encode()).hexdigest()[:16]


async def publish_guide(guild):
    """Keep #streamer-guide and the pinned #streamer-lounge post current. None until both are."""
    from services.community_forums import update_starter
    from services.server_service import upsert_fixed_message
    target, lounge = channel(guild, GUIDE), forum(guild)
    if target is None or lounge is None:
        return None
    message = await upsert_fixed_message(
        target, setting_key=f'streamer_area_guide:{guild.id}', content=guide_text(guild), pin=True,
        view=_guide_view(guild), allowed_mentions=discord.AllowedMentions.none(),
        recover_match=lambda found: (found.content or '').startswith(GUIDE_HEADER))
    pinned, _ = await update_starter(guild, LOUNGE, lounge, lounge_text(guild), LoungeView())
    if message is None or pinned is None:
        return None
    db.set_setting(_guide_posted_key(guild), _guide_fingerprint(guild))
    return message


async def publish_cards_intro(guild):
    from services.server_service import upsert_fixed_message
    target = channel(guild, 'streamer-cards')
    if target is None:
        return None
    return await upsert_fixed_message(target, setting_key=f'streamer_area_cards_intro:{guild.id}',
        content=(f'{CARDS_HEADER}\n\nMeet the streamers who play with the GamerHQ community. '
                 'Join their slots in the streamer schedule.'), pin=True,
        recover_match=lambda message: (message.content or '').startswith(CARDS_HEADER))


# ---------------------------------------------------------------- streamer cards

def card_key(guild_id, user_id):
    return f'streamer_card:{guild_id}:{user_id}'


def load_card(guild_id, user_id):
    raw = db.get_setting(card_key(guild_id, user_id))
    return json.loads(raw) if raw else None


def validate_link(value):
    from urllib.parse import urlsplit
    from services.url_service import validate_url
    value = value.strip()
    # People type twitch.tv/name; the closed form would lose everything else they wrote.
    if value.lower().startswith('http://'):
        value = value[len('http://'):]
    if '://' not in value:
        value = f'https://{value}'
    hint = 'Use your Twitch, YouTube, Kick or TikTok channel link, for example https://twitch.tv/yourname.'
    try:
        validate_url(value)
    except ServerMessageError:
        raise ValueError(hint) from None
    host = (urlsplit(value).hostname or '').lower()
    if not any(host == allowed or host.endswith('.' + allowed) for allowed in LINK_HOSTS):
        raise ValueError(hint)
    return value


def card_payload(link, games, when, about, languages=''):
    from services.event_languages import parse
    values = {'link': validate_link(link)}
    for key, raw in (('games', games), ('when', when), ('about', about)):
        text, maximum = (raw or '').strip(), CARD_LIMITS[key]
        if not 1 <= len(text) <= maximum:
            raise ValueError(f'Provide {key} (1–{maximum} characters).')
        values[key] = text
    values['languages'] = list(parse(languages))
    return values


def render_card(member, data):
    def clean(value):
        return discord.utils.escape_markdown(discord.utils.escape_mentions(value))
    embed = discord.Embed(title=f'🎥 {clean(member.display_name)[:80]}', description=clean(data['about']),
                          color=discord.Color.purple())
    embed.add_field(name='Games', value=clean(data['games']), inline=False)
    from services.event_languages import label
    if label(data.get('languages')):
        embed.add_field(name='Language', value=label(data['languages']), inline=False)
    embed.add_field(name='Usually live', value=clean(data['when']), inline=False)
    embed.set_footer(text=f'GamerHQ streamer card • {member.id}')
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label='Watch', style=discord.ButtonStyle.link, url=data['link']))
    return embed, view


async def save_card(guild, member, data):
    tenants.require_guild(guild.id)
    if not is_streamer(member):
        raise PermissionError('Streamer cards are for members with the Streamer role.')
    target = channel(guild, 'streamer-cards')
    if target is None:
        raise ValueError('The streamer cards channel is not set up yet. Ask an admin.')
    previous = load_card(guild.id, member.id) or {}
    embed, view = render_card(member, data)
    message = None
    if previous.get('message_id'):
        try:
            message = await target.fetch_message(int(previous['message_id']))
            if message.author.id != guild.me.id:
                message = None
        except discord.NotFound:
            message = None
    if message is None:
        message = await target.send(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
    else:
        await message.edit(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(card_key(guild.id, member.id), json.dumps({**data, 'message_id': message.id}))
    return message


def website_streamers(guild):
    """Cards for the public website: current streamers who agreed. No IDs."""
    from services.event_languages import clean
    cards = []
    for member in website_consent.members(website_consent.STREAMER, guild):
        data = load_card(guild.id, member.id) if is_streamer(member) else None
        if data:
            cards.append({'name': member.display_name, **{key: data[key] for key in ('link', 'games', 'when', 'about')},
                          'languages': list(clean(data.get('languages')))})
    return sorted(cards, key=lambda card: card['name'].casefold())


class WebsiteCardView(discord.ui.View):
    """Private confirmation: show the own card on the public website, or hide it."""

    def __init__(self, member):
        super().__init__(timeout=300)
        self.desired = not website_consent.given(website_consent.STREAMER, member)
        self.confirm.label = 'Show on Website' if self.desired else 'Hide from Website'

    def text(self):
        if self.desired:
            return ('Everyone on the internet will be able to see your streamer card on the GamerHQ website: server '
                    'name, stream link, games, languages, usual times and About you. Later changes to your card appear there '
                    'too. You can hide it here at any time.')
        return 'Your streamer card is on the GamerHQ website. Hide it? This can take a few minutes.'

    @discord.ui.button(style=discord.ButtonStyle.success)
    async def confirm(self, interaction, button):
        if self.desired and not is_streamer(interaction.user):
            text = 'Streamer cards are for members with the Streamer role.'
        else:
            website_consent.set_consent(website_consent.STREAMER, interaction.user, self.desired)
            text = ('✅ Your streamer card will appear on the website within a few minutes.' if self.desired
                    else '✅ Your streamer card will disappear from the website within a few minutes.')
        await interaction.response.edit_message(content=text, view=None)
        self.stop()


class StreamerCardModal(discord.ui.Modal, title='Your Streamer Card'):
    link = discord.ui.TextInput(label='Stream link', placeholder='https://twitch.tv/yourname', max_length=200)
    games = discord.ui.TextInput(label='Games you stream', max_length=100)
    when = discord.ui.TextInput(label='When are you usually live?', placeholder='Wed and Sun, 8 PM CET', max_length=100)
    languages = discord.ui.TextInput(label='Stream languages, main one first (max. 2)', required=False,
                                     placeholder='English, German', max_length=60)
    about = discord.ui.TextInput(label='About you', style=discord.TextStyle.paragraph, max_length=300)

    def __init__(self, guild_id, actor_id, existing=None):
        super().__init__(timeout=300)
        self.guild_id, self.actor_id = guild_id, actor_id
        for field in ('link', 'games', 'when', 'about'):
            if existing and existing.get(field):
                getattr(self, field).default = existing[field]
        from services.event_languages import LANGUAGES, clean
        self.languages.default = ', '.join(LANGUAGES[code][1] for code in clean((existing or {}).get('languages'))) or None

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            if interaction.guild_id != self.guild_id or interaction.user.id != self.actor_id:
                raise PermissionError('This form belongs to another member.')
            data = card_payload(str(self.link), str(self.games), str(self.when), str(self.about),
                                str(self.languages))
            message = await save_card(interaction.guild, interaction.user, data)
            await interaction.followup.send(f'✅ Your streamer card is live: {message.jump_url}', ephemeral=True)
        except (ValueError, PermissionError, ServerMessageError, discord.HTTPException) as error:
            await interaction.followup.send(f'⚠️ {str(error)[:300]}', ephemeral=True)


class LoungeView(discord.ui.View):
    """Search cards belong to the forum, so their button is here as well as in the guide."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label='Find Collab Partners', emoji='🤝', custom_id='gamerhq:streamer:collab')
    async def collab(self, interaction, button):
        from services.streamer_collab import open_form
        await open_form(interaction)


class StreamerGuideView(discord.ui.View):
    def __init__(self, website=True, reach=True, invite=True):
        super().__init__(timeout=None)
        if not invite:
            self.remove_item(self.invite_link)
        if not website:
            self.remove_item(self.website)
        if not reach:
            self.remove_item(self.featured)

    @discord.ui.button(label='Set up Streamer Card', emoji='🎙️', style=discord.ButtonStyle.primary,
                       custom_id='gamerhq:streamer:card')
    async def card(self, interaction, button):
        if not interaction.guild or not is_streamer(interaction.user):
            return await interaction.response.send_message(
                'Streamer cards are for members with the Streamer role. Apply as Streamer first.', ephemeral=True)
        await interaction.response.send_modal(StreamerCardModal(
            interaction.guild.id, interaction.user.id, load_card(interaction.guild.id, interaction.user.id)))

    @discord.ui.button(label='Request a Streamer Slot', emoji='📅', style=discord.ButtonStyle.success,
                       custom_id='gamerhq:streamer:slot')
    async def slot(self, interaction, button):
        from services import ticket_service as tickets
        if not interaction.guild or not is_streamer(interaction.user):
            return await interaction.response.send_message(
                'Slot requests are for members with the Streamer role.', ephemeral=True)
        if tickets.event_request_role(interaction.guild) is None:
            return await interaction.response.send_message(
                'Slot requests open once the event team is set up. Please ask an admin.', ephemeral=True)
        from cogs.tickets import EventRequestModal
        await interaction.response.send_modal(EventRequestModal(interaction, bound_entry=False))

    @discord.ui.button(label='Find Collab Partners', emoji='🤝', custom_id='gamerhq:streamer:collab')
    async def collab(self, interaction, button):
        from services.streamer_collab import open_form
        await open_form(interaction)

    @discord.ui.button(label='Get Featured', emoji='📣', custom_id='gamerhq:streamer:featured')
    async def featured(self, interaction, button):
        from services.streamer_reach import open_form
        await open_form(interaction)

    @discord.ui.button(label='My Invite Link', emoji='🔗', custom_id='gamerhq:streamer:invite')
    async def invite_link(self, interaction, button):
        from services.streamer_invites import open_link
        await open_link(interaction, time.time())

    @discord.ui.button(label='Card on Website', emoji='🌐', custom_id='gamerhq:streamer:website')
    async def website(self, interaction, button):
        if not interaction.guild or not (is_streamer(interaction.user)
                                         or website_consent.given(website_consent.STREAMER, interaction.user)):
            text = 'Streamer cards are for members with the Streamer role.'
        elif not website_consent.offered(interaction.guild):
            text = 'The website does not show streamer cards yet.'
        elif load_card(interaction.guild.id, interaction.user.id) is None:
            text = 'Set up your Streamer Card first.'
        else:
            view = WebsiteCardView(interaction.user)
            return await interaction.response.send_message(view.text(), view=view, ephemeral=True)
        await interaction.response.send_message(text, ephemeral=True)


# ---------------------------------------------------------------- streamer slots

def is_slot(guild, card):
    """Official event whose organizer currently holds the Streamer role."""
    if not card.official or not str(card.owner_id).isdecimal():
        return False
    rid = role_id(guild)
    member = guild.get_member(int(card.owner_id))
    return bool(rid and member is not None and any(held.id == rid for held in member.roles))
