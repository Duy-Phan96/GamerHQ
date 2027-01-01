"""Incremental core-board migration, invoked only by owner setup."""
from database import db
from services import start_buttons
from services.event_chat_topic import is_skill_topic
from services.onboarding_service import (alias, unique, set_read_only, set_writable, shown_name,
                                         PUBLIC_AREA, START_AREA)
from services.server_service import ServerMessageError, upsert_fixed_message

EVENT_ORDER_BOARDS = ('public-events', 'create-event', 'tournaments', 'giveaways', 'community-events')
# LFG remains a managed public entry point but is not part of EVENTS order.
EVENT_BOARDS = (*EVENT_ORDER_BOARDS, 'looking-for-group')
EVENTS_INTRO = (
    '# 🎉 Community Events\n\n'
    'GamerHQ game nights and community sessions, run by our Event Managers. '
    'Events can be tied to a game, but they do not have to be.\n\n'
    '## 💡 Your idea\n'
    'Press **Create Event** below and fill in the short form. Our Event Managers confirm it in a private chat. '
    'From **Silver** you host the event yourself.\n\n'
    '🏆 Tournaments and 🎁 giveaways remain separate upcoming features.'
)


def core_category(guild, name):
    raw = db.get_setting(f'managed_category:{guild.id}:{name}')
    stored = guild.get_channel(int(raw)) if raw and raw.isdigit() else None
    named = unique(guild.categories, name)
    if stored in guild.categories:
        if named and named.id != stored.id:
            raise ServerMessageError(f'MANUAL_REVIEW: conflicting {name} category identities.')
        return stored
    return named


def event_order(guild, snapshot):
    """Replace only managed event slots; unrelated children's relative order stays intact."""
    events = core_category(guild, 'events')
    current = sorted((c for c in snapshot if getattr(c, 'category_id', None) == getattr(events, 'id', None)
                      and c in guild.text_channels), key=lambda c: (c.position, c.id)) if events else []
    by_id = {c.id: c for c in current}
    # edit() returns a new object before the gateway necessarily updates the cache.
    # Resolve identity from mappings, but placement from the fresh REST snapshot.
    ids = [c.id for name in EVENT_ORDER_BOARDS
           if (c := core_channel(guild, name)) and c.id in by_id] if events else []
    managed = iter(by_id[cid] for cid in ids if cid in by_id)
    return current, [next(managed) if c.id in ids else c for c in current]


def resource_key(guild, name):
    return f'managed_channel:{guild.id}:{name}'


def lfg_migration_key(guild):
    return f'events_lfg_layout_v2:{guild.id}'


def lfg_layout_migrated(guild, channel):
    return channel is not None and db.get_setting(lfg_migration_key(guild)) == str(channel.id)


def lfg_target(guild, channel, default):
    """Replace the old EVENTS default once, preserving other reviewed custom placements."""
    from services.structure_adoption_service import desired_channel_parent
    if lfg_layout_migrated(guild, channel):
        return desired_channel_parent(guild, 'looking-for-group', default)
    if channel is not None and db.get_setting(f'events_lfg_layout_v1:{guild.id}') == str(channel.id):
        adopted = desired_channel_parent(guild, 'looking-for-group', default)
        old_default = core_category(guild, 'events')
        if adopted is not None and (old_default is None or adopted.id != old_default.id):
            return adopted
    return default


def mark_lfg_layout(guild, channel, start):
    """Record only a verified new layout or preserved reviewed custom destination."""
    expected = lfg_target(guild, channel, start)
    if expected is None or channel.category_id != expected.id or lfg_layout_migrated(guild, channel):
        return
    from services.structure_adoption_service import save_runtime_state, snapshot_channel
    save_runtime_state(guild, 'channel', 'looking-for-group', snapshot_channel(channel))
    db.set_setting(lfg_migration_key(guild), channel.id)


def core_channel(guild, name):
    from services.channel_change_service import removed
    if removed(guild, name):
        return None
    from services.shared_event_category import owned_ids, is_skill_channel
    owned = owned_ids(guild) if name in EVENT_BOARDS else set()
    raw = db.get_setting(resource_key(guild, name))
    if raw and str(raw).isdigit():
        channel = guild.get_channel(int(raw))
        if channel in guild.text_channels:
            if name in EVENT_BOARDS and is_skill_channel(channel, owned):
                raise ServerMessageError(f'MANUAL_REVIEW: #{name} is Skill-owned.')
            return channel
    channel = unique([c for c in guild.text_channels if c.category
                      and alias(c.category.name) in PUBLIC_AREA], name)
    if channel and name in EVENT_BOARDS and is_skill_channel(channel, owned):
        raise ServerMessageError(f'MANUAL_REVIEW: #{name} is Skill-owned.')
    if channel is None and name != 'looking-for-group' and any(alias(c.name) == name for c in guild.text_channels):
        raise ServerMessageError(f'MANUAL_REVIEW: #{name} exists outside the expected core categories. No duplicate created.')
    if channel and (not channel.category or alias(channel.category.name) not in PUBLIC_AREA
                    or channel.overwrites_for(guild.default_role).view_channel is False
                    or channel.category.overwrites_for(guild.default_role).view_channel is False):
        raise ServerMessageError(f'MANUAL_REVIEW: unmapped #{name} has an unexpected category/privacy pattern. No duplicate created.')
    return channel


def mention(guild, name):
    channel = core_channel(guild, name)
    return channel.mention if channel else '#' + shown_name(name)


def channel_link(guild, name):
    """Mention for a guide: core channel first, else the one channel of that name
    anywhere (SUPPORT GAMERHQ, DEALS & SHOPPING, STREAMERS). Plain #name if missing or ambiguous.
    Owner 2026-12-21: #server-boosters and the marketplace showed as plain text."""
    from services.community_forums import managed_forum  # #discussions and #hobbies are no text channels.
    for find in (lambda: core_channel(guild, name), lambda: unique(guild.text_channels, name),
                 lambda: managed_forum(guild, name)):
        try:
            channel = find()
        except ServerMessageError:
            channel = None
        if channel:
            return channel.mention
    return '#' + shown_name(name)


def guide_text(guild):
    """The one bot message in #guide (owner 2026-12-21).

    The owner wants a single, tidy guide that the bot edits on every update
    instead of many separate posts; details live in the feature channels and
    common questions in #faq. Update this text in the same PR as any feature
    change it mentions. Discord allows 2,000 characters: channel mentions stay
    without bold (Discord highlights them anyway) to leave room for text.
    The Translate button shows data/translations/<language>/guide.md: change those too.
    """
    from services.support_service import guide_reference
    from services.ticket_service import guide_reference as ticket_reference
    from services.managed_message_service import temporary_voice_board

    link = lambda name: channel_link(guild, name)
    voice_board = temporary_voice_board(guild)
    from services import coin_and_dice, counting, monster_hunt
    games = [f'{text} {game.mention}' for text, game in (
        ('count up in', counting.channel(guild)), ('beat monsters in', monster_hunt.channel(guild)),
        ('flip coins and dice in', counting.channel(guild, coin_and_dice.CHANNEL))) if game]
    minigames = f'- **Minigames:** {", ".join(games)}.\n' if games else ''
    manage = f'manage it in {voice_board.mention}' if voice_board else 'manage it with `/voice manage`'
    from services.support_area import follow_links
    vote = 'vote and follow us' if follow_links() else 'vote'
    return (
        '# 📘 GamerHQ Guide\n'
        f'Quick answers: {link("faq")}. Or use the buttons below.\n\n'
        '## 🚀 Get started\n'
        f'1. Read {link("rules")}.\n'
        f'2. Pick your games in {link("choose-your-games")} to see their chats.\n'
        f'3. **Update Profile** in {link("choose-your-roles")} sets your hobbies and card in {link("membercards")}.\n'
        f'4. Say hi in {link("introductions")}.\n\n'
        '## 💬 Which chat?\n'
        f'- {link("general")}: anything.\n'
        f'- {link("gaming-chat")}: games in general. Find players with `/looking-for`.\n'
        '- **Game channels:** only that game; patch notes are posted there automatically, '
        'just chat around them.\n'
        f'- {link("pets")}, {link("food")}, {link("memes-and-clips")}: pictures.\n\n'
        '## 🎮 Play together\n'
        f'- **Events:** dates in {link("event-calendar")}; press **Join** in {link("public-events")}.\n'
        f'- **Your event:** {link("create-event")}. From **Silver** you host it.\n'
        f'- **Game night:** vote in {link("discussions")}.\n'
        f'- **Voice:** join **➕ Create Voice** for your own room, {manage}.\n'
        + minigames +
        '\n'
        '## 🏆 XP & Ranks\n'
        'Voice, events, Dailies and Say Thanks earn XP. '
        f'Ranks and achievements: {link("xp-progression")}.\n\n'
        '## 🎥 Streamers\n'
        'Your own slot, help with clips and ideas: '
        f'**Join as a Streamer** in {link("applications")}.\n\n'
        '## 💜 Support GamerHQ\n'
        f'Boost for 2,500 XP and VIP in {link("server-boosters")}, {vote} in {link("server-promotion")}.\n\n'
        + ticket_reference(guild) + '\n\n' + guide_reference(guild) + '\n\n'
        '## 💡 More\n'
        f'- **Ideas?** {link("suggestions")}.\n'
        '- **Music:** `m!play` or `p!play` in voice.\n'
        '- **Missing a channel?** Right-click the server name → **Show All Channels**.'
    )


def guide_view(guild):
    """The start buttons, then **Translate**."""
    from cogs.text_translations import TranslateView
    view, translate = start_buttons.view(guild), TranslateView('guide')
    if view is None:
        return translate
    for button in translate.children:
        view.add_item(button)
    return view


async def refresh_guide(guild):
    """Startup: keep an already posted main guide current (never posts a new one)."""
    if not db.get_setting(f'central_guide:{guild.id}'):
        return None
    try:
        guide = core_channel(guild, 'guide')
        if guide is None:
            return None
        return await upsert_fixed_message(guide, setting_key=f'central_guide:{guild.id}', content=guide_text(guild),
            pin=True, view=guide_view(guild), recover_match=lambda m: (m.content or '').startswith('# 📘 GamerHQ Guide'))
    except Exception:
        return None


def pending_voice_board(guild):
    """Preview line, so Apply Template stays available when only this text is old."""
    from services import managed_message_service as managed
    if managed.temporary_voice_board(guild) is None:
        return []
    state = managed.load(f'temporary_voice_intro:{guild.id}')
    if not state or state.get('customized') or state.get('content') == managed.TEMP_VOICE_COPY:
        return []
    return ['[VOICE] Renew the Temporary Voice text in #manage-voice']


async def refresh_voice_board(guild, changed, failed):
    """Apply Template: bring an existing #manage-voice pin to the current default text.

    The structure repair only creates missing boards. A pin the owner customized keeps its text.
    """
    from cogs.voice_controls import VoiceManageEntry
    from services import managed_message_service as managed
    board = managed.temporary_voice_board(guild)
    key = f'temporary_voice_intro:{guild.id}'
    before = db.get_setting(key)
    if board is None or not before:
        return
    try:
        old = managed.load(key)
        message = await upsert_fixed_message(
            board, setting_key=key, content=managed.TEMP_VOICE_COPY, pin=True, view=VoiceManageEntry(),
            recover_match=lambda m: (m.content or '').startswith('# 🔊 Temporary Voice'))
        new = managed.load(key)
        if message and new and not new.get('customized') and (not old or old.get('content') != new.get('content')):
            changed.append('[VOICE] Temporary Voice text renewed')
    except Exception:
        failed.append('[VOICE] Temporary Voice text could not be renewed; open Review Information Pins.')


async def refresh_boards(guild):
    from cogs.lfg import build_lfg_hub_view
    from cogs.suggestions import refresh_entry
    guide = core_channel(guild, 'guide')
    if guide:
        await upsert_fixed_message(guide, setting_key=f'central_guide:{guild.id}', content=guide_text(guild), pin=True,
            view=guide_view(guild), recover_match=lambda m: (m.content or '').startswith('# 📘 GamerHQ Guide'))
    suggestions = core_channel(guild, 'suggestions')
    if suggestions:
        await refresh_entry(suggestions)
    from cogs.server import default_copy_for, managed_channel_view, setting_key_for, resolve_channel_placeholders
    create = core_channel(guild, 'create-event')
    if create and db.get_setting(resource_key(guild, 'create-event')) == str(create.id):
        await upsert_fixed_message(create, setting_key=setting_key_for(create),
            content=resolve_channel_placeholders(guild, default_copy_for(create)), pin=True,
            view=managed_channel_view(create), recover_match=lambda m: (m.content or '').startswith('# 📅 Create Event'))
    events = core_channel(guild, 'community-events') if db.get_setting(resource_key(guild, 'community-events')) else None
    if events:
        await upsert_fixed_message(
            events,
            setting_key=f'community_events:{guild.id}',
            content=EVENTS_INTRO,
            pin=True,
            view=build_lfg_hub_view(),
            recover_match=lambda m: (m.content or '').startswith('# 🎉 Community Events'),
        )
    from services import feature_guides
    await feature_guides.refresh(guild)


async def migrate_boards(guild, changed, failed):
    from cogs.suggestions import STAFF_ALIASES, private_overwrites
    from services.channel_change_service import removed
    start, community = core_category(guild, 'start-here'), core_category(guild, 'community')
    if start is None or community is None:
        raise ServerMessageError('START HERE and COMMUNITY must exist before board migration.')
    # START HERE was split; an older server keeps #suggestions there until Apply Template.
    help_area = core_category(guild, 'help-feedback') or start
    games = core_category(guild, 'games')
    legacy_games = core_category(guild, 'gaming')
    if games and legacy_games and games.id != legacy_games.id:
        raise ServerMessageError('MANUAL_REVIEW: GAMES and GAMING identify different categories.')
    game_target = games or legacy_games
    if game_target and game_target.overwrites_for(guild.default_role).view_channel is False:
        raise ServerMessageError('MANUAL_REVIEW: GAMES category is private; public adoption refused.')
    # Resolve all targets before mutating; never adopt a per-game LFG channel.
    channels = {name: core_channel(guild, name) for name in ('guide', 'suggestions', *EVENT_BOARDS, 'introductions', 'membercards')}
    for name in ('guide', 'suggestions', 'create-event', 'public-events', 'community-events'):
        if not channels[name] and unique(guild.text_channels, name):
            raise ServerMessageError(f'#{name} exists outside the core categories; review its location before setup. No duplicate was created.')
    event = channels['community-events']
    matches = [c for c in guild.text_channels if alias(c.name) == 'community-events']
    if event and any(c.id != event.id for c in matches):
        raise ServerMessageError('Conflicting community-events IDs/names; review manually. No duplicate was created.')
    if event and (not event.category or alias(event.category.name) not in {'events', 'start-here', 'community'}):
        raise ServerMessageError('community-events is outside public core categories; review before making it public.')
    if event and not db.get_setting(resource_key(guild, 'community-events')) and (
        event.overwrites_for(guild.default_role).view_channel is False
        or event.category.overwrites_for(guild.default_role).view_channel is False
    ):
        raise ServerMessageError('Unmapped community-events is private; review before adopting it as a public board.')
    # Core boards may share the Event Manager category, but must never adopt
    # a Skill-owned event area or expose a private channel.
    with db.connect() as conn:
        owned = {int(row[0]) for row in conn.execute(
            "SELECT json_extract(state_json, '$.channelId') FROM skill_managed_resources WHERE guild_id=?",
            (guild.id,)) if row[0]}
    for name in ('looking-for-group', 'create-event', 'public-events'):
        board = channels[name]
        raw = db.get_setting(resource_key(guild, name))
        if raw and (board is None or str(board.id) != str(raw)):
            raise ServerMessageError(f'{name} binding is unavailable; review before creating or moving anything.')
        if board and (board.id in owned or is_skill_topic(getattr(board, 'topic', None))
                or not board.category
                or (alias(board.category.name) not in {'start-here', 'community', 'games', 'gaming', 'events'}
                    and not (name == 'looking-for-group' and raw and lfg_layout_migrated(guild, board)))
                or board.overwrites_for(guild.default_role).view_channel is False
                or board.category.overwrites_for(guild.default_role).view_channel is False):
            raise ServerMessageError(f'{name} is private, Skill-owned or has unexpected placement. Review its identity.')
    # Member cards (#502) have their own bot-owned read-only channel. It must
    # keep its exact public COMMUNITY identity: never move an adopted/private
    # channel or discover a replacement by name. #introductions stays a normal
    # member chat channel.
    cards = channels['membercards']
    cards_raw = db.get_setting(resource_key(guild, 'membercards'))
    if cards_raw and (cards is None or str(cards.id) != str(cards_raw)):
        if not removed(guild, 'membercards'):
            raise ServerMessageError('Member cards binding unavailable; manual review required.')
    if cards:
        from services.profile_directory_policy import check_candidate
        check_candidate(guild, cards, community, allow_unmapped=True)
    events = core_category(guild, 'events')
    staff_categories = [c for c in guild.categories if alias(c.name) in STAFF_ALIASES]
    if len(staff_categories) > 1:
        raise ServerMessageError('Multiple STAFF categories found; review manually.')
    staff = staff_categories[0] if staff_categories else None
    staff_inbox = unique(guild.text_channels, 'staff-suggestions')
    # All name/privacy checks above are read-only. Do not create or rename GAMES
    # (or persist its mapping) before another core board has passed validation.
    if events and events.overwrites_for(guild.default_role).view_channel is False:
        raise ServerMessageError('MANUAL_REVIEW: EVENTS category is private; public adoption refused.')
    from services.shared_event_category import configured_parents, shared_id
    if events and events.id in configured_parents(guild) and events.id != shared_id(guild, owned=owned):
        raise ServerMessageError('MANUAL_REVIEW: EVENTS has a conflicting Skill binding; Core migration refused.')
    if not games:
        if legacy_games:
            games = await legacy_games.edit(name='🎮 GAMES', reason='GamerHQ shared game system migration')
            changed.append('Renamed GAMING → GAMES (category ID preserved)')
        else:
            games = await guild.create_category('🎮 GAMES', reason='GamerHQ shared game channels')
            changed.append('Created GAMES')
    db.set_setting(f'managed_category:{guild.id}:games', games.id)
    if not events:
        events = await guild.create_category('🏆 EVENTS', reason='GamerHQ tournaments and giveaways')
        changed.append('Created EVENTS')
    db.set_setting(f'managed_category:{guild.id}:events', events.id)
    from services.structure_adoption_service import desired_channel_parent, desired_channel_name
    for name, default_target in [('looking-for-group', start), ('tournaments', events), ('giveaways', events), ('introductions', community)]:
        channel = channels[name]
        target = lfg_target(guild, channel, default_target) if name == 'looking-for-group' else desired_channel_parent(guild, name, default_target)
        if name == 'looking-for-group' and target.overwrites_for(guild.default_role).view_channel is False:
            raise ServerMessageError('MANUAL_REVIEW: adopted LFG destination is private; no move performed.')
        if channel and channel.category_id != target.id:
            from services.channel_change_service import edit
            channels[name] = await edit(channel, category=target, sync_permissions=False, reason='GamerHQ persisted core channel organization')
            if name == 'looking-for-group':
                from services.structure_adoption_service import save_runtime_state, snapshot_channel
                save_runtime_state(guild, 'channel', name, snapshot_channel(channels[name]))
            changed.append(f'Moved {name} → {target.name}; ID/history/overrides preserved')
        elif not channel:
            failed.append(f'Existing #{name} not found; no replacement/history created.')
        if name == 'looking-for-group' and channels[name]:
            mark_lfg_layout(guild, channels[name], start)
    for name, target in [('guide', start), ('suggestions', help_area), ('create-event', events), ('public-events', events), ('community-events', events)]:
        channel = channels[name]
        if removed(guild, name) or (name == 'community-events' and not channel):
            continue  # #community-events was merged into #events: never created again.
        if not channel:
            # Visible but read-only from creation, including bot access.
            import discord
            from types import SimpleNamespace
            from services.onboarding_service import guide_overwrites
            empty = SimpleNamespace(guild=guild, name=name, overwrites={}, overwrites_for=lambda target: discord.PermissionOverwrite())
            overwrites = guide_overwrites(empty)
            display = {'guide': '📘・guide', 'create-event': '✨・suggest-event', 'public-events': '🎉・events'}.get(name, name)
            channel = await target.create_text_channel(display, overwrites=overwrites, reason='GamerHQ managed board')
            channels[name] = channel
            db.set_setting(resource_key(guild, name), channel.id)
            changed.append(f'Created {name}')
        elif channel.category_id != target.id:
            channels[name] = await channel.edit(category=target, sync_permissions=False, reason='GamerHQ managed board location')
    guide_name = desired_channel_name(guild, 'guide', '📘・guide')
    events_name = desired_channel_name(guild, 'community-events', '🎉・community-events')
    lfg_name = desired_channel_name(guild, 'looking-for-group', '🎯・looking-for-group')
    if channels['guide'] and channels['guide'].name != guide_name:
        channels['guide'] = await channels['guide'].edit(name=guide_name, reason='GamerHQ persisted guide naming')
    if channels['community-events'] and channels['community-events'].name != events_name:
        channels['community-events'] = await channels['community-events'].edit(name=events_name, reason='GamerHQ persisted community events naming')
    if channels['looking-for-group'] and channels['looking-for-group'].name != lfg_name:
        channels['looking-for-group'] = await channels['looking-for-group'].edit(name=lfg_name, reason='GamerHQ persisted LFG naming')
    for name in ('looking-for-group', 'create-event', 'public-events', 'guide', 'suggestions', 'community-events'):
        if channels[name]:
            await set_read_only(channels[name])
    if channels['introductions']:
        await set_writable(channels['introductions'])
    if not removed(guild, 'membercards'):
        db.set_setting(f'managed_category:{guild.id}:community', community.id)
        if not cards:
            # Read-only for members from creation; only the bot posts cards.
            import discord
            from types import SimpleNamespace
            from services.profile_directory_policy import directory_overwrites
            empty = SimpleNamespace(guild=guild, name='membercards', overwrites={},
                                    overwrites_for=lambda target: discord.PermissionOverwrite())
            cards = await community.create_text_channel(
                '📇・membercards', overwrites=directory_overwrites(empty),
                topic='Member cards. Share yours with Show on member card in #choose-your-roles.',
                reason='GamerHQ member cards')
            changed.append('Created COMMUNITY/membercards')
        db.set_setting(resource_key(guild, 'membercards'), cards.id)
        await set_read_only(cards)
    if not staff:
        failed.append('No suitable STAFF category exists; staff-suggestions was not created. Create/review STAFF, then rerun setup. Submissions remain unavailable.')
    else:
        if not staff_inbox:
            staff_inbox = await staff.create_text_channel('staff-suggestions', overwrites=private_overwrites(guild), reason='GamerHQ private suggestion inbox')
            changed.append('Created private STAFF/staff-suggestions')
        else:
            # Privacy and move in the same API operation, never temporarily public.
            await staff_inbox.edit(category=staff, sync_permissions=False, overwrites=private_overwrites(guild, staff_inbox), reason='GamerHQ private suggestion inbox')
        db.set_setting(f'staff_suggestions_channel:{guild.id}', staff_inbox.id)
    for name in ('guide', 'suggestions', 'gaming-chat', *EVENT_BOARDS, 'bot-commands', 'choose-your-games', 'choose-your-roles'):
        channel = channels.get(name) or core_channel(guild, name)
        if channel:
            db.set_setting(resource_key(guild, name), channel.id)
    from services.channel_inventory import fetch
    current, ordered = event_order(guild, await fetch(guild))
    if [c.id for c in current] != [c.id for c in ordered]:
        from services.channel_change_service import bulk_positions
        managed_ids = {channel.id for name in EVENT_ORDER_BOARDS if (channel := channels.get(name))}
        await bulk_positions(guild, [{'id': c.id, 'position': i} for i, c in enumerate(ordered) if c.id in managed_ids],
                             reason='GamerHQ community events before tournaments and giveaways')
    from services.support_service import repair_support
    await repair_support(guild, changed)
    from services.ticket_service import repair
    await repair(guild, changed, failed)
    await refresh_boards(guild)


async def recover_core_ids(guild):
    """Explicit repair can recover pre-registry messages by stored ID plus author/marker."""
    import discord
    for name, message_key, prefix in (
        ('guide', f'central_guide:{guild.id}', '# 📘 GamerHQ Guide'),
        ('suggestions', f'suggestions_entry:{guild.id}', '💡 Suggestions'),
    ):
        if db.get_setting(resource_key(guild, name)):
            continue
        raw = db.get_setting(message_key)
        if not raw or not str(raw).isdigit():
            continue
        for channel in guild.text_channels:
            if not channel.category or alias(channel.category.name) not in START_AREA | {'community'}:
                continue
            try:
                message = await channel.fetch_message(int(raw))
            except discord.NotFound:
                continue
            if guild.me and message.author.id == guild.me.id and (message.content or '').startswith(prefix):
                db.set_setting(resource_key(guild, name), channel.id)
                break
