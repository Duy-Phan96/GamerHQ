"""Streamer Hub area: 🎥 STREAMERS category, streamer role, guide, calendar, events, cards.

Owner decision 2026-12-17: streamers get their own area. A recurring slot in which a
streamer plays with the community is one of GamerHQ's main selling points.

- `#streamer-schedule` (key `streamer-calendar`): public, read-only weekly plan
  (services/streamer_schedule.py). Slot cards are in `#events` like all others.
- `#streamer-cards`: public, read-only; one card per streamer.
- `#streamer-setup`: read-only for streamers. One button per step of the own card
  (services/streamer_setup.py, owner 2026-12-29).
- `#streamer-clips`: public; streamers and staff post clips, everyone else reads and reacts.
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
- Outside the area, **Join as a Streamer** on the applications board grants the role
  after an accepted application (existing reviewed recruitment flow).

The Host owns setup, IDs and permissions. The Event Manager Skill is unchanged.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time

import discord

from database import db, tenants
from services import streamer_profile, website_consent
from services.onboarding_service import shown_name
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)

STREAMER = 'STREAMER_APPLICATION'
CATEGORY = 'streamers'
CATEGORY_NAME = '🎥 STREAMERS'
CHANNELS = {
    'streamer-calendar': '📅・streamer-schedule',
    'streamer-cards': '🎙️・streamer-cards',
    'streamer-clips': '🎬・streamer-clips',
    'streamer-guide': '📖・streamer-guide',
    'streamer-setup': '🛠️・streamer-setup',
}
GUIDE = 'streamer-guide'
SETUP = 'streamer-setup'
CLIPS = 'streamer-clips'
PUBLIC = frozenset(CHANNELS) - {GUIDE, SETUP}
# Private forum where streamers help each other (setup, tools, growth).
LOUNGE = 'streamer-lounge'
LOUNGE_NAME = '💬・streamer-lounge'
LOUNGE_TAGS = ('Setup', 'Tools', 'Growth', 'Collab')
# Owner wish 2026-12-20: emojis in front of the lounge tags.
LOUNGE_TAG_EMOJIS = {'Setup': '🎛️', 'Tools': '🛠️', 'Growth': '📈', 'Collab': '🤝'}
GUIDE_HEADER = '# 🎥 Streamer Guide'
CARDS_HEADER = '# 🎙️ Our Streamers'
CLIPS_HEADER = '# 🎬 Streamer Clips'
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
        if name == CLIPS:
            if streamer_role is not None:
                result[streamer_role] = clips_overwrite()
        elif streamer_role is not None and streamer_role in result:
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


def clips_overwrite():
    return discord.PermissionOverwrite(view_channel=True, read_message_history=True, send_messages=True,
                                       attach_files=True, embed_links=True)


def streamer_guide_overwrite():
    return discord.PermissionOverwrite(view_channel=True, read_message_history=True, send_messages=False,
                                       send_messages_in_threads=False, create_public_threads=False,
                                       create_private_threads=False)


def is_guide_grant(channel_obj, role_obj, overwrite):
    """Recognize only the exact streamer grant on the channels of the Streamer area and its voice."""
    guild = channel_obj.guild
    if role_obj.id != role_id(guild):
        return False
    from services import streamer_voice
    if streamer_voice.is_grant(channel_obj, overwrite):
        return True
    lounge = forum(guild)
    grants = {GUIDE: streamer_guide_overwrite(), SETUP: streamer_guide_overwrite(), CLIPS: clips_overwrite()}
    return bool(any(overwrite == grant and (found := channel(guild, name)) is not None and found.id == channel_obj.id
                    for name, grant in grants.items())
                or (lounge is not None and lounge.id == channel_obj.id and overwrite == lounge_overwrite()))


async def _map_role(guild, found, changed, failed):
    """Bind the Streamer role for Join as a Streamer once, through the reviewed inspection."""
    from services import team_recruitment_roles as roles
    if roles.mapping(guild, STREAMER):
        return
    try:
        _, signature = await roles.inspect_role(guild, STREAMER, found.id)
    except (ServerMessageError, discord.HTTPException, ValueError) as error:
        failed.append(f'[STREAMERS] Join as a Streamer role needs a check: {error}')
        return
    db.set_setting(roles.key(guild, STREAMER), json.dumps(signature))
    changed.append(f'[STREAMERS] ✅ Join as a Streamer grants {found.name}')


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
            cards = channel(guild, 'streamer-cards')
            place = ({'after': cards} if name == CLIPS and cards is not None
                     else {'before': forum(guild)} if name in (GUIDE, SETUP) and forum(guild) is not None else None)
            if place:
                try:
                    await found.move(**place, category=parent, reason='GamerHQ Streamer Hub')
                except (discord.HTTPException, ValueError):
                    log.info('New streamer channel stays at the end of STREAMERS guild=%s', guild.id)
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


FOLLOW_LINE = ('- ⭐ **Followers:** allow it under **Edit Settings** of your Streamer Card. Your followers get a private '
               'message when you host or join a public event.\n')
CLIPS_LINE = ('- 🎬 **Clips:** if you want, we turn moments from your stream into clips for our TikTok and YouTube. '
              'Press **Get Featured**.\n')
INVITE_LINE = '- 🔗 **Your own invite link** for your stream or bio.\n'


def guide_text(guild):
    """What streamers get, how to start and, once possible, more reach (owner 2026-12-24)."""
    from services import contact_switch, streamer_invites, streamer_reach
    from services.welcome_post import link
    return (f'{GUIDE_HEADER}\n\n'
            'Good to have you here! You bring the stream, we help with clips, ideas and people to play with. '
            'Your channel and your style stay yours.\n\n'
            '**What you get**\n'
            f'- 📅 **Your own slot:** a regular time to play with the community. It is listed in '
            f'{_at(guild, "streamer-calendar")} and {link(guild, "public-events")}, and everyone who joins gets a reminder.\n'
            + (CLIPS_LINE if streamer_reach.links() else '') +
            f'- 💡 **Content ideas:** not sure what to stream next? Ask us or the community, for example in '
            f'{_at(guild, LOUNGE)}. We love hosting events with you.\n'
            "- 🤝 **Collab partners:** find streamers of a similar size and plan something together. "
            "We're happy to help you pull off longer projects too.\n"
            '- 🎧 **Your own event chat and voice:** players who like your event stay in touch there, '
            'also between two sessions.\n'
            f'- 🎙️ **Your Streamer Card:** your links, games and next lives in {_at(guild, "streamer-cards")}, '
            'visible to every member.\n'
            f'- 🔊 **Streamer voice:** meet in {_voice(guild, "LOUNGE")} or open a room with {_voice(guild, "CREATE")}. '
            'Only streamers and staff can see them.\n'
            + (FOLLOW_LINE if contact_switch.available(guild.id) else '')
            + (INVITE_LINE if streamer_invites.is_enabled(guild) else '') +
            '\n**Start here**\n'
            f'1. Set up your Streamer Card in {_at(guild, SETUP)}.\n'
            '2. Request your slot. The event team plans it with you in a private chat. Afterwards you host it and '
            'manage it under **My Events → Official Events**.\n'
            '3. Looking for someone to stream with? Post a search card.'
            + streamer_reach.guide_section())


def lounge_text(guild):
    """The pinned forum post: how to use the lounge; everything else is in the guide."""
    return ('# 💬 Streamer Lounge\n\n'
            f'This is your space to talk with other streamers. New here? Start in {_at(guild, GUIDE)}: your '
            'Streamer Card, your slot and everything else is there.\n\n'
            '**Need an idea?** Not sure what to stream next, or want a second opinion? Make a post and ask us or the '
            'other streamers. We love hosting events with you.\n\n'
            '**Talk shop:** press **New Post** and pick **Setup**, **Tools**, **Growth** or **Collab**. '
            'Only streamers and staff see this forum.\n\n'
            '**Find collab partners:** post a search card with team size, language, games and length. '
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
    from services.streamer_setup import SetupEntry
    setup = json.dumps(SetupEntry().to_components(), sort_keys=True)
    return hashlib.sha256('\n'.join((guide_text(guild), lounge_text(guild), *buttons, setup)).encode()).hexdigest()[:16]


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
    await publish_setup(guild)
    pinned, _ = await update_starter(guild, LOUNGE, lounge, lounge_text(guild), LoungeView())
    if message is None or pinned is None:
        return None
    db.set_setting(_guide_posted_key(guild), _guide_fingerprint(guild))
    return message


async def publish_setup(guild):
    """The post with one button per step in #streamer-setup."""
    from services.server_service import upsert_fixed_message
    from services.streamer_setup import SetupEntry, is_entry
    target = channel(guild, SETUP)
    if target is None:
        return None
    return await upsert_fixed_message(target, setting_key=f'streamer_area_setup:{guild.id}', content=None, pin=True,
                                      view=SetupEntry(), recover_match=is_entry,
                                      allowed_mentions=discord.AllowedMentions.none())


async def publish_cards_intro(guild):
    from services.server_service import upsert_fixed_message
    from services.welcome_post import link
    clips = channel(guild, CLIPS)
    if clips is not None:
        await upsert_fixed_message(clips, setting_key=f'streamer_area_clips_intro:{guild.id}',
            content=(f'{CLIPS_HEADER}\n\nThe best moments from our streamers. Streamers post their own clips here. '
                     'GamerHQ posts clips only from streamers who allow it on their Streamer Card.\n\n'
                     f'**You stream and want clips too?** Press **Join as a Streamer** in {link(guild, "applications")}.'),
            pin=True,
            recover_match=lambda message: (message.content or '').startswith(CLIPS_HEADER))
    target = channel(guild, 'streamer-cards')
    if target is None:
        return None
    return await upsert_fixed_message(target, setting_key=f'streamer_area_cards_intro:{guild.id}',
        content=(f'{CARDS_HEADER}\n\nMeet the streamers who play with the GamerHQ community. '
                 'Join their slots in the streamer schedule.\n\n'
                 '**You stream too?** We help with clips, content ideas and people to play with. '
                 f'Press **Join as a Streamer** in {link(guild, "applications")}.'), pin=True,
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
    hint = 'Use your Twitch, YouTube, Kick or TikTok channel link, for example `https://twitch.tv/yourname`.'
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


_saving = asyncio.Lock()  # Two first saves at once would post two cards; a renewal must not undo a change.


def draft_key(guild_id, user_id):
    """An unfinished card. Kept apart, so nothing else sees a card without a link."""
    return f'streamer_card_draft:{guild_id}:{user_id}'


def load_setup(guild_id, user_id):
    """The own card for editing, else the draft, plus the message ID of the posted card."""
    data = load_card(guild_id, user_id)
    if data is None:
        data = json.loads(db.get_setting(draft_key(guild_id, user_id)) or '{}')
    return streamer_profile.finish(data), data.get('message_id')


async def change_card(guild, member, change):
    """Apply one step. A posted card is updated at once (True), otherwise the draft is saved."""
    tenants.require_guild(guild.id)
    if not is_streamer(member):
        raise PermissionError('Streamer cards are for members with the Streamer role.')
    async with _saving:
        data, posted = load_setup(guild.id, member.id)
        change(data)
        data = streamer_profile.finish(data)
        if not posted:
            db.set_setting(draft_key(guild.id, member.id), json.dumps(data))
            return False
        _require_complete(data)
        await save_card(guild, member, data)
        return True


async def publish_card(guild, member):
    async with _saving:
        data, _ = load_setup(guild.id, member.id)
        _require_complete(data)
        return await save_card(guild, member, data)


async def save_website_card(guild, member, values):
    """The website sends only the plain fields; links, dates and clips from Discord stay."""
    async with _saving:
        previous, _ = load_setup(guild.id, member.id)
        return await save_card(guild, member, streamer_profile.from_website(previous, values))


def _require_complete(data):
    if left := streamer_profile.missing(data):
        raise ValueError('Your card needs ' + ', '.join(left) + '.')


def events_key(guild_id):
    return f'streamer_next_events:{guild_id}'


def remember_events(guild, cards, records):
    """Keep each streamer's next public event for the cards. ``records``: the posted event cards by event ID."""
    from services.event_cohosts import ordered
    found = {}
    for card in sorted(cards, key=lambda item: item.start_at):
        posted = records.get(card.event_id) or {}
        if not posted.get('messageId'):
            continue
        for host in ordered(card.owner_id, card.cohost_ids):
            member = guild.get_member(int(host))
            if member is not None and is_streamer(member):
                found.setdefault(host, {'id': card.event_id, 'title': card.title, 'at': card.start_at, 'url': (
                    f'https://discord.com/channels/{guild.id}/{posted["channelId"]}/{posted["messageId"]}')})
    value = json.dumps(found, sort_keys=True)
    if (db.get_setting(events_key(guild.id)) or '{}') != value:
        db.set_setting(events_key(guild.id), value)


def next_event(member):
    guild_id = getattr(getattr(member, 'guild', None), 'id', None)
    raw = db.get_setting(events_key(guild_id)) if guild_id else None
    event = json.loads(raw).get(str(member.id)) if raw else None
    if not event:
        return None
    from services.public_event_cards import load
    # An event that ended, was deleted or became private has no card any more.
    return event if (load(guild_id, event['id']) or {}).get('messageId') else None


def render_card(member, data):
    from services.member_follows import FollowButton, allowed
    guild = getattr(member, 'guild', None)
    follow = FollowButton(member.id, f'Follow on {guild.name}') if guild and allowed(guild.id, member.id) else None
    return streamer_profile.render(member, data, event=next_event(member), follow=follow)


def card_url(guild, user_id):
    """Link to the posted Streamer Card, or None."""
    target, message_id = channel(guild, 'streamer-cards'), (load_card(guild.id, user_id) or {}).get('message_id')
    return f'https://discord.com/channels/{guild.id}/{target.id}/{message_id}' if target and message_id else None


def _stamp(view):
    return hashlib.sha256(json.dumps(view.to_components(), sort_keys=True).encode()).hexdigest()[:16]


async def save_card(guild, member, data):
    tenants.require_guild(guild.id)
    if not is_streamer(member):
        raise PermissionError('Streamer cards are for members with the Streamer role.')
    target = channel(guild, 'streamer-cards')
    if target is None:
        raise ValueError('The streamer cards channel is not set up yet. Ask an admin.')
    previous = load_card(guild.id, member.id) or {}
    data = streamer_profile.finish(data)
    view = render_card(member, data)
    message = None
    if previous.get('message_id'):
        try:
            message = await target.fetch_message(int(previous['message_id']))
            if message.author.id != guild.me.id:
                message = None
        except discord.NotFound:
            message = None
    if message is None:
        message = await target.send(view=view, allowed_mentions=discord.AllowedMentions.none())
    else:
        # Cards from before 2026-12-29 are embeds; a layout message has neither text nor embeds.
        await message.edit(content=None, embed=None, view=view, allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(card_key(guild.id, member.id),
                   json.dumps({**data, 'message_id': message.id, 'stamp': _stamp(view)}))
    if db.get_setting(draft_key(guild.id, member.id)):
        db.set_setting(draft_key(guild.id, member.id), '')
    return message


async def refresh_cards(guild):
    """Renew posted cards whose content changed by itself: past streams, name, picture, design."""
    tenants.require_guild(guild.id)
    target, streamer_role = channel(guild, 'streamer-cards'), role(guild)
    if target is None or streamer_role is None:
        return 0
    renewed = 0
    for member in tuple(streamer_role.members):
        async with _saving:
            data = load_card(guild.id, member.id)
            if not data or not data.get('message_id'):
                continue
            view = render_card(member, data)
            stamp = _stamp(view)
            if data.get('stamp') == stamp:
                continue
            try:
                message = await target.fetch_message(int(data['message_id']))
                if message.author.id == guild.me.id:
                    await message.edit(content=None, embed=None, view=view,
                                       allowed_mentions=discord.AllowedMentions.none())
                    renewed += 1
            except discord.NotFound:
                pass  # Deleted by the team: it comes back only when the streamer saves again.
            except discord.HTTPException as error:
                log.warning('Streamer card not renewed guild=%s (%s)', guild.id, type(error).__name__)
                continue
            db.set_setting(card_key(guild.id, member.id), json.dumps({**data, 'stamp': stamp}))
    return renewed


def website_streamers(guild, hosted=()):
    """Cards for the public website: current streamers who agreed. No IDs.

    ``hosted`` are (host IDs, public event) pairs in order of time; each card gets its own ones.
    """
    from services.event_languages import clean
    cards = []
    for member in website_consent.members(website_consent.STREAMER, guild):
        data = load_card(guild.id, member.id) if is_streamer(member) else None
        if data:
            cards.append({'name': member.display_name, **{key: data[key] for key in ('link', 'games', 'when', 'about')},
                          'languages': list(clean(data.get('languages'))), **streamer_profile.website_fields(data),
                          'events': [event for hosts, event in hosted if str(member.id) in hosts]})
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
                    'name, stream and social links, games, languages, live times, next lives, bio and your next public GamerHQ events. Later changes to your card appear there '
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
        from services.streamer_setup import open_page
        await open_page(interaction)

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
            text = 'Publish your Streamer Card first.'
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
