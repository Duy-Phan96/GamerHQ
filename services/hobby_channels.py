"""#pets, #food and #memes-and-clips in COMMUNITY (owner 2026-12-29).

Quick pictures fit a text channel better than a forum, where every picture needs its
own titled post; #hobbies stays for longer topics. The server template creates the
channels like every other core channel. This step gives them their topic, their place
below #hobbies (once) and one pinned bot message. No roles, no pings, no extra rights.
"""
from __future__ import annotations

import hashlib
import logging

import discord

from database import db

log = logging.getLogger(__name__)

MARKER = 'hobby-channels'
# logical key -> (channel topic, heading, pinned text; {hobbies} becomes the forum link)
CHANNELS = {
    'pets': ('Photos, clips and stories of your pets.', '# 🐾 Pets',
             'Show us your pets! Photos, clips and funny stories are welcome.\n'
             '- Tell us the name and what your pet is up to.\n'
             '- No pets? Say hello to the others.\n\n'
             '-# Longer topics such as food, training or vet tips go in {hobbies} with the tag **Pets**.'),
    'food': ('What are you eating? Photos, snacks and recipes.', '# 🍕 Food',
             'What is on your plate? Share home cooking, takeaway or your gaming snacks.\n'
             '- A photo is enough, a short recipe is even better.\n'
             '- Be kind about the taste of others.\n\n'
             '-# Full recipes and longer topics go in {hobbies} with the tag **Food & Cooking**.'),
    'memes-and-clips': ('Memes, funny moments, game clips and screenshots.', '# 😂 Memes & Clips',
                        'Post memes, your best or funniest game clips and screenshots.\n'
                        '- Keep it friendly: nothing hateful, sexual or shocking.\n'
                        '- Not your clip? Name who made it.\n'
                        '- No advertising for channels or streams.\n\n'
                        '-# Longer topics go in {hobbies} with the tag **Memes & Clips**.'),
}


def channel(guild, name):
    from services.channel_change_service import removed
    if removed(guild, name):
        return None
    raw = db.get_setting(f'managed_channel:{guild.id}:{name}')
    found = guild.get_channel(int(raw)) if raw and str(raw).isdecimal() else None
    return found if isinstance(found, discord.TextChannel) else None


def message_key(guild, name):
    return f'hobby_channel_message:{guild.id}:{name}'


def hash_key(guild, name):
    return f'hobby_channel_hash:{guild.id}:{name}'


def intro_text(guild, name):
    from services.community_structure_service import channel_link
    _, heading, text = CHANNELS[name]
    return f'{heading}\n\n' + text.replace('{hobbies}', channel_link(guild, 'hobbies'))


def _digest(guild, name):
    return hashlib.sha256(intro_text(guild, name).encode()).hexdigest()


def _outdated(guild, name):
    return db.get_setting(hash_key(guild, name)) != _digest(guild, name) or not db.get_setting(message_key(guild, name))


def pending(guild):
    """Read-only preview lines; channels that do not exist yet are listed by the template itself."""
    from services import channel_layout
    present = [name for name in CHANNELS if channel(guild, name) is not None]
    notes = [f'Hobby channels: update the pinned text in #{name}' for name in present if _outdated(guild, name)]
    if present and not channel_layout.placed(guild, MARKER):
        notes.append('Channel layout: place the hobby channels below #hobbies')
    return notes


async def ensure(guild, changed, failed, *, actor_id=None):
    """Apply Template step. Reports problems instead of raising; safe to repeat."""
    from services import channel_layout
    from services.channel_change_service import edit
    from services.server_service import ServerMessageError, upsert_fixed_message
    present = {name: found for name in CHANNELS if (found := channel(guild, name)) is not None}
    if not present:
        return
    await channel_layout.place_channels(guild, MARKER, tuple(CHANNELS), changed, failed, actor_id=actor_id)
    for name, target in present.items():
        topic, heading, _ = CHANNELS[name]
        try:
            if not target.topic:  # A topic staff wrote stays.
                await edit(target, topic=topic, reason='GamerHQ hobby channels')
            if not _outdated(guild, name):
                continue
            await upsert_fixed_message(
                target, setting_key=message_key(guild, name), content=intro_text(guild, name), pin=True,
                recover_match=lambda m, heading=heading: (m.content or '').startswith(heading),
                allowed_mentions=discord.AllowedMentions.none())
            db.set_setting(hash_key(guild, name), _digest(guild, name))
            changed.append(f'[HOBBIES] Updated the pinned text in #{name}')
        except (discord.HTTPException, ServerMessageError):
            log.warning('Hobby channel text failed guild=%s channel=%s', guild.id, name, exc_info=True)
            failed.append(f'[HOBBIES] The text in #{name} could not be posted. Run Apply Template again.')
