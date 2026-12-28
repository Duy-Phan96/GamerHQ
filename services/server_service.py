import discord

from database import db


class ServerMessageError(RuntimeError):
    pass


async def get_fixed_message(
    channel: discord.TextChannel,
    *,
    setting_key: str,
):
    """Return the currently stored managed message, or None if it no longer exists."""
    message_id = db.get_setting(setting_key)
    if not message_id:
        return None

    try:
        return await channel.fetch_message(int(message_id))
    except discord.NotFound:
        return None
    except (discord.Forbidden, discord.HTTPException) as exc:
        raise ServerMessageError(
            f"Could not fetch the existing managed message: {exc}"
        ) from exc


async def cleanup_pin_system_messages(
    channel: discord.TextChannel,
    *,
    bot_user_id: int | None = None,
    limit: int = 100,
):
    """Delete Discord 'pinned a message' system notices created by GamerHQ.

    Only MessageType.pins_add notices are touched. Normal user/bot messages are
    never considered. Failures are intentionally non-fatal because cosmetic
    cleanup must not break managed-message updates.
    """
    if bot_user_id is None:
        bot_user = channel.guild.me
        bot_user_id = bot_user.id if bot_user else None
    if bot_user_id is None:
        return 0

    deleted = 0
    try:
        from services.operation_context import count
        count('history_scans')
        async for message in channel.history(limit=limit):
            if (
                message.type == discord.MessageType.pins_add
                and message.author.id == bot_user_id
            ):
                try:
                    await message.delete()
                    deleted += 1
                except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                    pass
    except (discord.Forbidden, discord.HTTPException):
        pass
    return deleted


async def pin_managed_message(
    message: discord.Message,
    *,
    reason: str = "GamerHQ managed server information",
):
    """Pin a managed message and remove Discord's cosmetic pin notice."""
    if not message.pinned:
        await message.pin(reason=reason)
        await cleanup_pin_system_messages(
            message.channel,
            bot_user_id=message.guild.me.id if message.guild and message.guild.me else None,
            limit=20,
        )


async def upsert_fixed_message(channel, *, setting_key, content, pin=False, view=None,
                               recover_match=None, allowed_mentions=None, create_missing=True, adopt_pinned=False):
    """Refresh canonical defaults while preserving explicitly customized boards."""
    from services import managed_message_service as managed
    retired = managed.load(setting_key)
    if retired and retired.get('retired'):
        return None
    spec = managed.specs(channel.guild).get(setting_key)
    if not spec:
        async with managed.lock(setting_key):
            return await _upsert_fixed_message(channel, setting_key=setting_key, content=content,
                                              pin=pin, view=view, recover_match=recover_match,
                                              allowed_mentions=allowed_mentions, create_missing=create_missing,
                                              adopt_pinned=adopt_pinned)
    async with managed.lock(setting_key):
        state = managed.load(setting_key)
        if not create_missing and (not state or state.get('pending') or not managed.mapped(channel.guild, state)):
            raise ServerMessageError('Entry bindings need an owner check. Open Server Management → Support & Requests; no new message was created.')
        # A caller may have rendered legacy defaults just before a compact
        # migration acquired this lock. The current registry wins here.
        if managed.has_compact_selector_defaults(state):
            view = managed.render(state['default_buttons'])
            if setting_key == 'choose_games_message_id':
                from services.game_service import build_choose_games_message
                content = build_choose_games_message(compact=True)
        defaults = managed.serialize_view(view)
        managed.validate(channel.guild, setting_key, content, defaults)
        default_content = content
        if state and state['customized']:
            managed.validate(channel.guild, setting_key, state['content'], state['buttons'])
            content, view = state['content'], managed.render(state['buttons'], guild=channel.guild)
        original_match = recover_match

        def match(message):
            if state and state['channel_id'] == channel.id and state['message_id'] == message.id:
                # Accept only the last delivered body or an unconfirmed saved body.
                return (managed.owns(state, channel, message) or
                        (state.get('pending') and managed.digest(message.content) == managed.digest(state['content'])))
            return bool(original_match and original_match(message))

        current_id = db.get_setting(setting_key)
        current, lookup_done = None, False
        if state and current_id and str(state['message_id']) == current_id:
            lookup_done = True
            try:
                current = await channel.fetch_message(int(current_id))
            except discord.NotFound:
                current = None
            except discord.HTTPException:
                raise ServerMessageError('Could not inspect the managed message. Check permissions and retry.') from None
            if current and (not channel.guild.me or current.author.id != channel.guild.me.id or not match(current)):
                raise ServerMessageError('Managed message fingerprint changed; manual review required. Message preserved.')
        elif state and state['customized']:
            if state['channel_id'] != channel.id:
                raise ServerMessageError('Customized message channel changed; manual review required. Content retained.')
            if current_id:
                try:
                    await channel.fetch_message(int(current_id))
                except discord.NotFound:
                    pass
                else:
                    raise ServerMessageError('Customized message mapping changed; manual review required. Content retained.')
        message = await _upsert_fixed_message(channel, setting_key=setting_key, content=content,
                                             pin=pin, view=view, recover_match=match if state or original_match else None,
                                             allowed_mentions=discord.AllowedMentions.none(),
                                             prefetched=current, lookup_done=lookup_done, create_missing=create_missing,
                                             adopt_pinned=adopt_pinned)
        buttons = state['buttons'] if state and state['customized'] else defaults
        version = state['version'] if state else 0
        if state and any((state['content'] != content, state['buttons'] != buttons,
                          state['message_id'] != message.id, state['default_content'] != default_content,
                          state['default_buttons'] != defaults)):
            version += 1
        managed.store(dict(key=setting_key, guild_id=channel.guild.id, channel_id=channel.id,
                           message_id=message.id, label=spec[0], content=content, buttons=buttons,
                           default_content=default_content, default_buttons=defaults,
                           customized=bool(state and state['customized']), version=version,
                           content_hash=managed.digest(content), pending=False))
        return message


async def _upsert_fixed_message(
    channel: discord.TextChannel,
    *,
    setting_key: str,
    content: str | None,
    pin: bool = False,
    view: discord.ui.View | None = None,
    recover_match=None,
    allowed_mentions=None,
    prefetched=None,
    lookup_done=False,
    create_missing=True,
    adopt_pinned=False,
):
    """Create or edit one bot-managed fixed message and persist its message ID.

    The stored message is edited in place. If it was deleted, a new one is
    created and the stored ID is replaced. A layout message (LayoutView) has no
    text of its own: pass content=None and a recover_match that recognises it.
    """
    if content is None and recover_match is None:
        raise ValueError("A managed message without text needs recover_match.")
    message = prefetched
    message_id = db.get_setting(setting_key)

    if not lookup_done and message_id and str(message_id).isdigit():
        try:
            message = await channel.fetch_message(int(message_id))
        except discord.NotFound:
            message = None
        except (discord.Forbidden, discord.HTTPException) as exc:
            raise ServerMessageError(
                f"Could not fetch the existing managed message: {exc}"
            ) from exc

    try:
        # A bot can manage/delete other users' messages, but it cannot edit them.
        # Old manually-created GamerHQ guides may still have a stored message ID,
        # so only reuse a message when it was authored by this bot.
        bot_user = channel.guild.me
        if message is not None and (bot_user is None or message.author.id != bot_user.id):
            message = None
        from services.message_reconciliation import candidates, assert_unreferenced, canonical_equal
        if message is not None and recover_match is None and not canonical_equal(message.content, content):
            raise ServerMessageError('MANUAL_REVIEW: stored message has unknown canonical content; preserved without replacement.')
        if message is not None and recover_match is not None and not recover_match(message):
            # A stale mapping must not overwrite an unrelated bot/admin notice.
            message = None

        if message is None and not create_missing:
            raise ServerMessageError('The existing entry could not be verified. Open Support & Requests; no replacement was created.')

        matches = await candidates(channel, content=content, recover_match=recover_match,
                                   require_complete=message is None, adopt_pinned=adopt_pinned)
        if message is not None and all(item.id != message.id for item in matches):
            matches.append(message)
        if len(matches) > 1:
            raise ServerMessageError(
                f'MANUAL_REVIEW: Duplicate managed messages in channel {channel.id}; '
                f'key {setting_key}; candidates: {len(matches)}. '
                'Use /server message-duplicates; no messages changed.')
        if message is None and matches:
            message = matches[0]
            # The existing support migration deliberately retains its old intro
            # alias until all destination pins are ready. It is the same board.
            aliases = (f'support_message:{channel.guild.id}',) if setting_key == f'partner_message:{channel.guild.id}:intro' else ()
            assert_unreferenced(message.id, setting_key, equivalent_keys=aliases)
            if content is not None and canonical_equal(message.content, content) and hasattr(message, 'components'):
                expected = view.to_components() if view else []
                if ([part.to_dict() for part in message.components] != expected
                        or message.embeds or message.attachments):
                    raise ServerMessageError('MANUAL_REVIEW: matching body has different controls/attachments; preserve it and import its original configuration.')
            db.set_setting(setting_key, message.id)

        if message is None:
            message = await channel.send(content=content, view=view, allowed_mentions=allowed_mentions)
            db.set_setting(setting_key, message.id)
        else:
            expected = view.to_components() if view else []
            # Interactive views must still be installed in discord.py's dispatcher.
            unchanged = (view is None and message.content == content and not message.embeds and hasattr(message, 'components')
                         and [part.to_dict() for part in message.components] == expected)
            if not unchanged:
                updated = await message.edit(content=content, embed=None, view=view, allowed_mentions=allowed_mentions)
                if updated is not None: message = updated

        if pin:
            await pin_managed_message(
                message,
                reason="GamerHQ managed server information",
            )
            # Also clears older GamerHQ pin notices left behind by previous
            # versions of the bot.
            await cleanup_pin_system_messages(channel, limit=100)

        return message
    except (discord.Forbidden, discord.HTTPException) as exc:
        raise ServerMessageError(
            f"Could not update the managed server message: {exc}"
        ) from exc
