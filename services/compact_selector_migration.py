"""Explicit owner-reviewed compact-selector migration for existing registered pins."""
import copy
import discord
from services import managed_message_service as managed
from services.server_service import ServerMessageError


def keys(guild):
    return {f'role_message:{guild.id}:gaming_content': 'Gaming Setup',
            f'role_message:{guild.id}:language': 'Interests & Notifications',
            'choose_games_message_id': 'Choose Your Games'}


def require_owner(guild, actor):
    managed.require_admin(guild, actor)
    if actor.id != guild.owner_id:
        raise ServerMessageError('Only the server owner may migrate selector controls.')


async def draft_for(guild, state, message):
    from cogs.roles import RoleToggleView, PreferenceEntryView
    from cogs.games import ChooseGamesButtons, GameQuickEntryView
    from services.game_service import build_choose_games_message
    from services.server_operations import component_payload_matches, public_message_issue
    from services.managed_content_pack import verify_host_destination
    from services.message_reconciliation import references, fingerprint
    key = state['key']
    if key not in keys(guild) or state.get('retired') or managed.has_compact_selector_defaults(state):
        raise ServerMessageError('Selector board is not eligible or already migrated.')
    if state['buttons'] != state['default_buttons']:
        raise ServerMessageError('Customized buttons need individual review.')
    if await public_message_issue(guild, message.channel, publish=True):
        raise ServerMessageError('Selector destination permissions need review.')
    verify_host_destination(guild, message.channel)
    references(message.id, key)
    if (message.type != discord.MessageType.default or message.embeds
            or getattr(message, 'attachments', []) or getattr(message, 'webhook_id', None)):
        raise ServerMessageError('Selector contains unsupported components.')
    content = state['content']
    if key == 'choose_games_message_id':
        legacy = ChooseGamesButtons()
        old = managed.serialize_view(legacy)
        browse, suggest = copy.deepcopy(old)
        browse['label'] = 'Browse Games'
        buttons = [browse, *managed.serialize_view(GameQuickEntryView()), suggest]
        if content == build_choose_games_message():
            content = build_choose_games_message(compact=True)
        else:
            content = content.replace('Select Games', 'Browse Games')
            if 'Quick Select' not in content:
                content += '\n\n**Quick Select**\nOpen Popular or a letter range directly.'
    else:
        platform = key.endswith(':gaming_content')
        legacy = RoleToggleView('🎮 Gaming Setup' if platform else '🔔 Interests & Notifications')
        old = managed.serialize_view(legacy)
        buttons = [managed.serialize_view(PreferenceEntryView())[0 if platform else 1]]
    if state['buttons'] != old or not component_payload_matches(
            [c.to_dict() for c in getattr(message, 'components', [])], legacy.to_components()):
        raise ServerMessageError('Live or stored controls differ from the verified legacy pattern.')
    managed.validate(guild, key, content, buttons)
    return dict(key=key, version=state['version'], snapshot=managed.digest(state),
                fingerprint=fingerprint(message), content=content, buttons=buttons)


async def preview(guild, actor):
    require_owner(guild, actor)
    drafts, report = [], []
    for key, label in keys(guild).items():
        item = dict(key=key, label=label, status='REVIEW_REQUIRED')
        try:
            state = managed.load(key)
            if not state:
                raise ServerMessageError('Existing pin is not registered; verify its exact identity first.')
            message = await managed.inspect(guild, state)
            if managed.has_compact_selector_defaults(state):
                from services.server_operations import component_payload_matches
                managed.validate(guild, key, state['content'], state['buttons'])
                if not component_payload_matches([c.to_dict() for c in message.components],
                                                  managed.render(state['buttons']).to_components()):
                    raise ServerMessageError('Compact controls differ from saved state.')
                item['status'] = 'UNCHANGED'
            else:
                draft = await draft_for(guild, state, message)
                drafts.append(draft)
                item.update(status='READY', message_id=str(message.id),
                            before=state['content'], after=draft['content'],
                            before_buttons=state['buttons'], after_buttons=draft['buttons'])
        except ServerMessageError as exc:
            item['reason'] = str(exc)
        except (discord.HTTPException, KeyError, TypeError, ValueError, TimeoutError):
            item['reason'] = 'Selector identity or permissions could not be verified.'
        report.append(item)
    require_owner(guild, actor)
    return drafts, report


async def apply(guild, actor, drafts, *, confirmed=False):
    require_owner(guild, actor)
    if not confirmed:
        raise ServerMessageError('Review and explicitly confirm selector changes first.')
    results = []
    for draft in copy.deepcopy(drafts):
        try:
            await managed.save(guild, actor, draft, confirmed=True, compact_selector_repair=True)
            status = 'SAVED'
        except (ServerMessageError, discord.HTTPException, KeyError, TypeError, ValueError, TimeoutError):
            state = managed.load(draft['key'])
            status = 'PENDING' if state and state.get('pending') else 'SKIPPED'
        results.append(dict(key=draft['key'], status=status))
        if status == 'PENDING':
            break
    return results
