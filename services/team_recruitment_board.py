"""Optional team-recruitment board over the existing managed content lifecycle."""
import discord

from database import db, tenants
from services.server_service import ServerMessageError

COPY = (
    '# 📋 Join the GamerHQ Team\n\n'
    '**Help us build a friendly gaming community!**\n\n'
    "We're always looking for people who want to make GamerHQ a welcoming place "
    'to find mates, play together and have fun.\n\n'
    '**🛡️ Moderator**\n'
    'Help new members, answer questions, support the community, keep discussions friendly, '
    'enforce our rules fairly and help resolve conflicts. Reliability, patience and a positive attitude matter.\n\n'
    '**🎮 Event Manager**\n'
    'Organize gaming nights, tournaments and community events. Help players find people '
    'to play with, coordinate schedules and bring new event ideas to life.\n\n'
    '**🎙️ Commentator / Caster**\n'
    'Bring events to life with live commentary, explain the action, highlight great plays '
    'and keep the audience engaged. Help build excitement and support fair, friendly competition.\n\n'
    '## 🎥 Join as a Streamer\n'
    'Not a team job: add your channel link and you get the Streamer role right away. You bring the stream, we help with the rest: your own regular slot with '
    'the community, clips of your best moments on our TikTok and YouTube if you want, help with content ideas, '
    'and streamers of a similar size to team up with, for longer projects too. Your channel stays yours.\n\n'
    "Interested? Choose a position below to check if applications are open. We'll review your "
    'application privately and get back to you. Your answers are visible to existing authorized '
    'support staff. Do not share sensitive information.'
)
ACTIONS = {
    'APPLY_MODERATOR': ('Apply as Moderator', 'gamerhq:recruitment:moderator'),
    'APPLY_EVENT_MANAGER': ('Apply as Event Manager', 'gamerhq:recruitment:event-manager'),
    'APPLY_COMMENTATOR': ('Apply as Commentator', 'gamerhq:recruitment:commentator'),
    'APPLY_STREAMER': ('Join as a Streamer', 'gamerhq:recruitment:streamer'),
}
KINDS = {
    'MODERATOR_APPLICATION': 'APPLY_MODERATOR',
    'EVENT_MANAGER_APPLICATION': 'APPLY_EVENT_MANAGER',
    'COMMENTATOR_APPLICATION': 'APPLY_COMMENTATOR',
    'STREAMER_APPLICATION': 'APPLY_STREAMER',
}


STREAMER_EMOJI = '🎥'


def upgrade_defaults(guild):
    """Offer Join as a Streamer through the normal Reset to Default (owner feedback 2026-12-20).

    Boards registered before the Streamer role keep their stored defaults. Only the
    database defaults are upgraded; the live message changes when the owner confirms a reset.
    """
    from services import managed_message_service as managed
    state = managed.load(key(guild))
    if not isinstance(state, dict) or state.get('retired') or state.get('pending'):
        return False
    defaults = state.get('default_buttons') or []
    old = state.get('default_content') or ''
    labels = [{**b, 'label': ACTIONS[b['target']][0]} if b.get('target') in ACTIONS else b for b in defaults]
    if ([b.get('target') for b in defaults] == list(ACTIONS) and (old != COPY or labels != defaults)
            and old.startswith(COPY.split('\n', 1)[0] + '\n')):
        # Same buttons, newer text or names (owner 2026-12-31: "Join as a Streamer", not "Apply").
        state['default_content'], state['default_buttons'] = COPY, labels
        state['version'] = state.get('version', 0) + 1
        managed.store(state)
        return True
    if [b.get('target') for b in defaults] != [a for a in ACTIONS if a != 'APPLY_STREAMER']:
        return False
    state['default_buttons'] = [*defaults, dict(label=ACTIONS['APPLY_STREAMER'][0], emoji=STREAMER_EMOJI,
                                                type='ACTION', target='APPLY_STREAMER', enabled=True)]
    state['default_content'] = COPY
    state['version'] = state.get('version', 0) + 1
    managed.store(state)
    return True


async def refresh(guild):
    """Startup: bring an existing, not customized board to the current text and button names."""
    from services import managed_message_service as managed
    upgrade_defaults(guild)
    async with managed.lock(key(guild)):
        state = managed.load(key(guild))
        if (not state or any(state.get(flag) for flag in ('customized', 'pending', 'retired'))
                or (state['content'], state['buttons']) == (state['default_content'], state['default_buttons'])):
            return False
        message = await managed.inspect(guild, state)
        updated = {**state, 'content': state['default_content'], 'buttons': state['default_buttons'],
                   'version': state['version'] + 1, 'pending': True}
        managed.validate(guild, state['key'], updated['content'], updated['buttons'])
        managed.store(updated)  # Intent first, like an edit in Managed Messages.
        await message.edit(content=updated['content'], view=managed.render(updated['buttons'], guild=guild),
                           allowed_mentions=discord.AllowedMentions.none())
        managed.store({**updated, 'pending': False, 'content_hash': managed.digest(updated['content'])})
        return True


def key(guild):
    return f'applications_board:{guild.id}'


def mapping(guild):
    return f'managed_channel:{guild.id}:applications'


def requested(guild):
    from services import ticket_service as tickets
    tenants.require_guild(guild.id)
    return bool(db.get_setting(mapping(guild)) or db.get_setting(key(guild))
                or any(tickets.recruitment_enabled(guild, kind) for kind in KINDS))


def destination(guild):
    from services.onboarding_service import alias
    from services.channel_change_service import removed
    from services.server_operations import private
    from services.managed_content_pack import verify_host_destination
    tenants.require_guild(guild.id)
    raw = db.get_setting(mapping(guild))
    # HELP & FEEDBACK since 2026-12-22; START HERE until Apply Template moved the board.
    parents = {str(value): name for name in ('start-here', 'help-feedback')
               if (value := db.get_setting(f'managed_category:{guild.id}:{name}'))}
    channel = guild.get_channel(int(raw)) if raw and raw.isascii() and raw.isdigit() else None
    if (removed(guild, 'applications') or channel not in guild.text_channels
            or channel.guild.id != guild.id or alias(channel.name) != 'applications'
            or str(channel.category_id) not in parents or private(channel)
            or sum(alias(c.name) == 'applications' for c in guild.text_channels) != 1):
        return None
    parent = guild.get_channel(channel.category_id)
    everyone = guild.get_role(guild.id)
    if (parent not in guild.categories or alias(parent.name) != parents[str(parent.id)]
            or everyone is None or channel.overwrites_for(everyone).send_messages is not False):
        return None
    try:
        verify_host_destination(guild, channel)
    except (ServerMessageError, ValueError, KeyError, TypeError):
        return None
    return channel


async def history_problem(guild, channel):
    """No publication, registration or repair through ambiguous/manual history."""
    from services import message_reconciliation as messages, managed_message_service as managed
    if channel is None or channel != destination(guild):
        return 'Applications needs a verified mapped public read-only HELP & FEEDBACK channel.'
    found, total = await messages.history_snapshot(channel)
    normal = [m for m in found.values() if m.type == discord.MessageType.default]
    if total > messages.SCAN_LIMIT or any(
            m.type not in (discord.MessageType.default, discord.MessageType.pins_add)
            for m in found.values()):
        return 'Applications history is incomplete or contains unsupported messages.'
    raw = db.get_setting(key(guild))
    state = managed.load(key(guild))
    if not normal:
        return 'Previously registered Applications message is missing; owner review required.' if raw or state else None
    if len(normal) != 1:
        return 'Applications contains multiple messages; preserve them for owner review.'
    message = normal[0]
    if (message.author.id != guild.me.id or message.guild.id != guild.id
            or message.channel.id != channel.id or message.embeds or message.attachments
            or getattr(message, 'webhook_id', None)):
        return 'Applications contains an unverified message; preserve it for owner review.'
    if raw and raw != str(message.id):
        return 'Applications message mapping changed; owner review required.'
    if not state and (message.content != COPY or not message.pinned):
        return 'Unregistered Applications text or pin needs owner review; no replacement.'
    if state and (not managed.owns(state, channel, message) or message.content != state['content']):
        return 'Registered Applications content changed; preserve it for owner review.'
    return None


def source_binding(guild, message, channel_id, kind):
    """Verify interaction envelope and registered payload before opening a modal."""
    from services import managed_message_service as managed, server_operations as ops
    if guild is None or kind not in KINDS:
        raise ServerMessageError('Use the current registered Applications board.')
    channel = destination(guild)
    if (channel is None or message is None or message.channel.id != channel.id
            or channel_id != channel.id or message.guild.id != guild.id
            or message.author.id != guild.me.id or not message.pinned
            or db.get_setting(key(guild)) != str(message.id)):
        raise ServerMessageError('Use the current registered Applications board.')
    state = managed.load(key(guild))
    if not state or state.get('retired') or not managed.owns(state, channel, message):
        raise ServerMessageError('Applications board registration needs owner review.')
    managed.validate(guild, key(guild), state['content'], state['buttons'])
    if (state.get('pending') or message.content != state['content']
            or not ops.component_payload_matches([p.to_dict() for p in getattr(message, 'components', [])],
                                                   managed.render(state['buttons']).to_components())
            or not any(b['type'] == 'ACTION' and b['target'] == KINDS[kind] and b['enabled']
                       for b in state['buttons'])):
        raise ServerMessageError('Applications board controls or content changed. Contact the owner.')
    return state


async def binding(guild, message, channel_id, kind):
    from services import managed_message_service as managed
    state = source_binding(guild, message, channel_id, kind)
    live = await managed.inspect(guild, state)
    source_binding(guild, live, channel_id, kind)
