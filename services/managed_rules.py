"""Rules-specific review over the existing managed-message registry and operations.

No Discord rules-screening API, channel creation, deletion or unpinning belongs here.
An unresolved send is a durable hold, not permission to send another message.
"""
import time

import discord

from database import db, tenants
from services import managed_message_service as managed, message_reconciliation as messages
from services.server_service import ServerMessageError

DEFAULT_COPY = (
    # Owner 2026-12-21: bold rule titles showed an empty line before their text in
    # Discord; small headings (like #guide) keep title and text together.
    "# 📜 GamerHQ Rules\n\n"
    "**We're here to game, chat and have a good time. These few rules keep it that way. 🎮**\n\n"
    "### 1. 🤝 Be decent\n"
    "Treat people the way you'd want to be treated. Banter is fine, bullying, hate and discrimination are not.\n\n"
    "### 2. 🌍 English, mostly\n"
    "GamerHQ is international, so we keep public chats in English and everyone can join in. "
    "A few words in your own language are totally fine, just don't let it take over the channel.\n\n"
    "### 3. 💬 Right place, no spam\n"
    "Post things where they fit. No spam, mass pings or random DMs to people who didn't ask for them.\n\n"
    "### 4. 📢 No ads\n"
    "Don't promote your server, channel or links without asking the team first. "
    "Streamers: check out the Streamer area instead.\n\n"
    "### 5. 🔞 Keep it clean\n"
    "No NSFW, gore or illegal stuff. No cheats, piracy or account trading.\n\n"
    "### 6. 🔒 Private stays private\n"
    "Don't share personal info, yours or anyone else's. That means addresses, phone numbers, passwords and so on.\n\n"
    "### 7. 🎤 Good vibes in voice\n"
    "No earrape, soundboard spam or trolling. Let others talk and enjoy the game.\n\n"
    "### 8. 🛡️ Talk to the team\n"
    "If something feels off, contact a staff member instead of starting drama in chat. Mods have the final say.\n\n"
    "We'd rather talk than punish, but if needed it goes warning → timeout → kick → ban. "
    "Discord's Terms and Community Guidelines apply too. Have fun! ✌️"
)
HEADINGS = frozenset({"# 📜 GamerHQ Rules", "# 📜 GamerHQ Community Rules", "# GamerHQ Rules",
                      "# [📜](https://discord.com/assets/9b50a2e1be3cd515.svg) GamerHQ Rules"})
ACTIONS = frozenset({'CREATE', 'ADOPT', 'MIGRATE', 'RESUME', 'RESUME_EDIT'})


def key(guild):
    return f'rules_board:{guild.id}'


def mapping(guild):
    return f'managed_channel:{guild.id}:rules'


def destination(guild, name='rules'):
    """Only persisted, unique, public Host text-channel identities are eligible."""
    from services.onboarding_service import alias
    from services.channel_change_service import removed
    from services.server_operations import private
    from services.shared_event_category import blocked_destination, owned_ids, shared_id
    from services.server_configuration_preview import skill_configuration

    tenants.require_guild(guild.id)
    raw = db.get_setting(f'managed_channel:{guild.id}:{name}')
    target = guild.get_channel(int(raw)) if raw and raw.isascii() and raw.isdigit() else None
    if (removed(guild, name) or target not in guild.text_channels or target.guild.id != guild.id
            or alias(target.name) != name or private(target)
            or sum(alias(c.name) == name for c in guild.text_channels) != 1):
        return None
    if name == 'rules':
        parent = guild.get_channel(target.category_id) if target.category_id is not None else None
        if not parent or parent not in guild.categories or alias(parent.name) != 'start-here':
            return None
        everyone = guild.get_role(guild.id)
        if everyone is None:
            return None
        allowed = target.overwrites_for(everyone).send_messages
        if allowed is True or (allowed is None and everyone.permissions.send_messages):
            return None
    try:
        owned = owned_ids(guild)
        protected, _ = skill_configuration(guild)
        if blocked_destination(guild, target, protected, shared=shared_id(guild, owned=owned), owned=owned):
            return None
    except (ServerMessageError, ValueError, KeyError, TypeError):
        return None
    return target


def default_copy(guild):
    support = destination(guild, 'need-support')
    if support is None:
        return DEFAULT_COPY
    return DEFAULT_COPY.replace('contact a staff member', f'contact a staff member in {support.mention}')


def upgrade_defaults(guild):
    """Reset to Default must offer the current rules (owner 2026-12-21, RC44).

    The rules board stores its default text when it is registered, so a board from
    before #704 still reset to the old seven rules. Only the stored default changes;
    the live message changes when the owner confirms Reset to Default.
    """
    from services import managed_message_service as managed
    state = managed.load(key(guild))
    if not isinstance(state, dict) or state.get('retired') or state.get('pending'):
        return False
    current = default_copy(guild)
    if state.get('default_content') == current:
        return False
    state['default_content'] = current
    state['version'] = state.get('version', 0) + 1
    managed.store(state)
    return True


def view():
    """The one control under the rules: their prepared translations (owner 2026-12-31)."""
    from cogs.text_translations import TranslateView
    return TranslateView('rules')


def _only_translate(message):
    from services.text_translations import BUTTON_ID
    items = [item for row in getattr(message, 'components', []) for item in getattr(row, 'children', [row])]
    return not items or [getattr(item, 'custom_id', None) for item in items] == [BUTTON_ID + 'rules']


def plain(message):
    return (message.type == discord.MessageType.default and bool(message.content.strip())
            and not message.embeds and not getattr(message, 'attachments', [])
            and _only_translate(message) and not getattr(message, 'webhook_id', None))


def evidence(message):
    return (message.id, message.author.id, message.pinned, messages.fingerprint(message))


def legacy_heading(message):
    return message.content.split('\n', 1)[0].strip() in HEADINGS


def state_for(guild, channel, content, default, *, mid=0, pending=False, customized=False, legacy=None):
    state = dict(key=key(guild), guild_id=guild.id, channel_id=channel.id, message_id=mid,
                 label='Rules', content=content, buttons=[], default_content=default, default_buttons=[],
                 customized=customized, version=1, content_hash=managed.digest(content), pending=pending)
    if pending:
        state.update(rules_creation=True, rules_legacy=legacy)
    return state


async def inspect_row(guild, channel):
    """Classify a complete bounded inventory, including non-Host messages."""
    from services import server_operations as ops

    k = key(guild)
    row = dict(key=k, name=k, label='Rules', kind='message', channel=channel, guild=guild,
               parent=None, content=None, resource=None, safe=[], candidates=[], raw=None,
               status='AMBIGUOUS', rules_action='REVIEW_REQUIRED', signature=[], other_ids=[])
    try:
        if channel is None or channel != destination(guild):
            return dict(row, reason='Rules needs a verified mapped public read-only START HERE channel.')
        if issue := await ops.public_message_issue(guild, channel):
            return dict(row, reason=issue)
        default = default_copy(guild)
        support = destination(guild, 'need-support')
        if support is not None and await ops.public_message_issue(guild, support):
            default = DEFAULT_COPY
        raw, state = db.get_setting(k), managed.load(k)
        row.update(raw=raw, content=default, default_content=default)
        found, total = await messages.history_snapshot(channel)
        if total > messages.SCAN_LIMIT:
            return dict(row, reason='Rules history is incomplete; no publication or adoption authorized.')
        normal = sorted((m for m in found.values() if m.type == discord.MessageType.default), key=lambda m: m.id)
        if any(m.type not in (discord.MessageType.default, discord.MessageType.pins_add)
               for m in found.values()):
            return dict(row, reason='Rules contains other message types; owner review required.')
        if any(m.channel.id != channel.id or m.guild.id != guild.id for m in normal):
            return dict(row, reason='Rules message identity does not match the destination.')
        host = [m for m in normal if m.author.id == guild.me.id]
        signature = (ops.wire(channel), raw, state, default, tuple(evidence(m) for m in normal))

        def result(action, reason, *, status='AMBIGUOUS', selected=None, content=default):
            return dict(row, rules_action=action, status=status, reason=reason, content=content,
                        signature=[signature, action, content],
                        resource=selected if selected and str(selected.id) == raw else None,
                        candidates=[selected] if selected else [], safe=[selected.id] if selected and status != 'AMBIGUOUS' else [],
                        selected=selected, other_ids=[m.id for m in normal if selected is None or m.id != selected.id])

        async def publication(action, reason, *, status='AMBIGUOUS', selected=None, content=default):
            managed.validate(guild, k, content, [])
            if issue := await ops.public_message_issue(guild, channel, publish=True):
                return result('REVIEW_REQUIRED', 'Rules publication blocked: ' + issue, selected=selected, content=content)
            return result(action, reason, status=status, selected=selected, content=content)

        if state is not None:
            if (not isinstance(state, dict) or state.get('key') != k or state.get('guild_id') != guild.id
                    or state.get('channel_id') != channel.id or state.get('retired')
                    or state.get('buttons') != [] or state.get('default_buttons') != []):
                return result('REVIEW_REQUIRED', 'Rules registry identity or controls need review.')
            managed.validate(guild, k, state['content'], [])
            if state.get('pending') and state.get('rules_creation'):
                # The only resumable create is a uniquely verified already-sent Host message.
                mid = state['message_id']
                legacy = state.get('rules_legacy')
                others = [m for m in normal if m.author.id != guild.me.id]
                if (len(host) != 1 or len(others) != int(legacy is not None)
                        or (legacy is not None and list(evidence(others[0])) != legacy)
                        or not plain(host[0]) or host[0].content != state['content']
                        or mid not in (0, host[0].id) or raw not in (None, str(host[0].id))
                        or managed.digest(state['content']) != state['content_hash']):
                    return result('REVIEW_REQUIRED', 'Previous publication is unresolved; never resend automatically.')
                messages.references(host[0].id, k)
                return await publication('RESUME', 'Verify and finish the already-sent Rules message.',
                                         selected=host[0], content=state['content'])
            mid = state['message_id']
            if (raw != str(mid) or len(host) != 1 or host[0].id != mid or not plain(host[0])):
                return result('REVIEW_REQUIRED', 'Registered Rules identity or competing Host messages need review.')
            message = host[0]
            messages.references(message.id, k)
            if state.get('pending'):
                if not message.pinned or (message.content != state['content'] and
                                          managed.digest(message.content) != state['content_hash']):
                    return result('REVIEW_REQUIRED', 'Pending Rules edit does not match the current message.')
                return await publication('RESUME_EDIT', 'Review the pending edit before completing it.',
                                         selected=message, content=state['content'])
            if (not managed.owns(state, channel, message) or not message.pinned
                    or managed.digest(state['content']) != state['content_hash']):
                return result('REVIEW_REQUIRED', 'Registered Rules pin or fingerprint changed; preserve it for review.')
            return result('REGISTERED', 'Official Rules is verified. Other messages are preserved.',
                          status='EXACT_MATCH', selected=message, content=state['content'])

        if not normal and not raw:
            return await publication('CREATE', 'No existing message in complete Rules history.', status='MISSING')
        if len(normal) != 1:
            return result('REVIEW_REQUIRED', 'Multiple or unidentifiable Rules messages; no changes authorized.')
        message = normal[0]
        if not plain(message) or (raw and raw != str(message.id)):
            return result('REVIEW_REQUIRED', 'Existing Rules identity or content needs review.')
        messages.references(message.id, k)
        if message.author.id == guild.me.id and message.pinned and (raw or legacy_heading(message)):
            managed.validate(guild, k, message.content, [])
            return result('ADOPT', 'Register the existing pinned Host message without editing it.',
                          status='AMBIGUOUS' if raw else 'SAFE_ADOPTION', selected=message, content=message.content)
        if not raw and message.author.id != guild.me.id and not getattr(message.author, 'bot', False) and legacy_heading(message):
            return await publication('MIGRATE', 'Publish an exact Host copy; the original is retained.',
                                     selected=message, content=message.content)
        return result('REVIEW_REQUIRED', 'Existing message cannot safely be identified as the Rules board.')
    except (ServerMessageError, discord.HTTPException, ValueError, TimeoutError, KeyError, TypeError):
        return dict(row, reason='Rules ownership, permissions or complete history could not be verified.')


def register(guild, row, message, *, state=None):
    """Persist via the same setting and registry used by all managed boards."""
    channel = row['channel']
    tenants.require_guild(guild.id)
    if (db.get_setting(mapping(guild)) != str(channel.id) or channel.guild.id != guild.id
            or message.channel.id != channel.id or message.guild.id != guild.id
            or message.author.id != guild.me.id or not message.pinned or not plain(message)
            or message.content != row['content']):
        raise ServerMessageError('Rules publication could not be verified; no other message will be changed.')
    messages.references(message.id, key(guild))
    managed.validate(guild, key(guild), message.content, [])
    if state is None:
        state = state_for(guild, channel, message.content, message.content, mid=message.id,
                          customized=message.content != row['default_content'])
    state = dict(state, message_id=message.id, pending=False, content_hash=managed.digest(message.content))
    state.pop('rules_creation', None)
    state.pop('rules_legacy', None)
    db.set_setting(key(guild), message.id)
    managed.store(state)
    return message


async def apply_reviewed(guild, actor, row, *, confirmed=False):
    """Caller holds existing operations and board locks and has revalidated evidence."""
    tenants.require_guild(guild.id)
    managed.require_admin(guild, actor)
    if not confirmed or actor.id != guild.owner_id or row['guild'].id != guild.id or row['rules_action'] not in ACTIONS:
        raise ServerMessageError('Owner preview and explicit confirmation required for Rules.')
    channel = row['channel']
    k = key(guild)
    action = row['rules_action']
    if action == 'ADOPT':
        message = await channel.fetch_message(row['selected'].id)
        if evidence(message) != evidence(row['selected']):
            raise ServerMessageError('Rules message changed; reopen the preview.')
        managed.require_admin(guild, actor)
        if actor.id != guild.owner_id:
            raise ServerMessageError('Owner required to register Rules.')
        return register(guild, row, message)
    if action in ('CREATE', 'MIGRATE'):
        legacy = list(evidence(row['selected'])) if action == 'MIGRATE' else None
        state = state_for(guild, channel, row['content'], row['content'], pending=True,
                          customized=action == 'MIGRATE', legacy=legacy)
        # Write intent before send. A crash/timeout without positive evidence never causes a second send.
        managed.store(state)
        try:
            message = await channel.send(content=row['content'], view=view(),
                                         nonce=managed.digest([guild.id, channel.id, k])[:25],
                                         allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as exc:
            if exc.status in (400, 401, 403, 404):
                # Definite rejection: no message was sent; release only this creation intent.
                with db.connect() as conn:
                    conn.execute('DELETE FROM managed_message_content WHERE setting_key=? AND guild_id=?', (k, guild.id))
            raise
        if (message.channel.id != channel.id or message.author.id != guild.me.id
                or not plain(message) or message.content != row['content']):
            raise ServerMessageError('Rules send result is uncertain; review before any retry.')
        state['message_id'] = message.id
        managed.store(state)
    else:
        state = managed.load(k)
        message = await channel.fetch_message(row['selected'].id)
        if evidence(message) != evidence(row['selected']):
            raise ServerMessageError('Rules message changed; reopen the preview.')
        if action == 'RESUME_EDIT':
            managed.require_admin(guild, actor)
            if message.content != state['content']:
                await message.edit(content=state['content'], view=view(), allowed_mentions=discord.AllowedMentions.none())
            message = await channel.fetch_message(message.id)
            managed.require_admin(guild, actor)
            if actor.id != guild.owner_id:
                raise ServerMessageError('Owner required to finish Rules recovery.')
            return register(guild, row, message, state=state)
    managed.require_admin(guild, actor)
    if actor.id != guild.owner_id:
        raise ServerMessageError('Owner required to pin Rules.')
    if not message.pinned:
        await message.pin(reason='Owner-confirmed managed Rules publication')
    message = await channel.fetch_message(message.id)
    managed.require_admin(guild, actor)
    if actor.id != guild.owner_id:
        raise ServerMessageError('Owner required to finish Rules registration.')
    return register(guild, row, message, state=state)


async def preview(guild, actor, bot=None):
    from services import server_operations as ops

    tenants.require_guild(guild.id)
    managed.require_admin(guild, actor)
    if actor.id != guild.owner_id:
        raise ServerMessageError('Only the server owner can review Rules publication.')
    rows = await ops.scan(guild, bot, fresh=True, message_keys={key(guild)})
    row = next((r for r in rows if r['key'] == key(guild)), None)
    if row is None:
        row = dict(rules_action='REVIEW_REQUIRED', reason='Rules channel mapping is missing or unverified.',
                   content=None, signature=[], other_ids=[], selected=None)
    return dict(guild_id=guild.id, actor_id=actor.id, created=time.time(),
                signature=row['signature'], action=row['rules_action'], row=row)


async def confirm(guild, actor, draft, bot=None, *, confirmed=False):
    tenants.require_guild(guild.id)
    managed.require_admin(guild, actor)
    if (not confirmed or actor.id != guild.owner_id or draft['actor_id'] != actor.id
            or draft['guild_id'] != guild.id or time.time() - draft['created'] > 240
            or draft['action'] not in ACTIONS):
        raise ServerMessageError('Open a fresh owner Rules preview and confirm.')
    async with managed.lock(f'operations:{guild.id}'), managed.lock(key(guild)):
        fresh = await preview(guild, actor, bot)
        if fresh['signature'] != draft['signature'] or fresh['action'] != draft['action']:
            raise ServerMessageError('Rules evidence changed; reopen the preview.')
        return await apply_reviewed(guild, actor, fresh['row'], confirmed=True)
