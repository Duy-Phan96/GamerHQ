"""Private, best-effort operational notices. Never discovers or creates channels."""
import hashlib
import logging

import discord
from database import db
from services.onboarding_service import is_staff
from services.staff_access import is_mapped

log = logging.getLogger(__name__)


def overwrites(guild, channel):
    # Preserve unrelated deny flags; remove posting/public grants on this log only.
    result = {target: discord.PermissionOverwrite.from_pair(*value.pair())
              for target, value in channel.overwrites.items()}
    result.setdefault(guild.default_role, discord.PermissionOverwrite()).view_channel = False
    for target in set(result) | {role for role in guild.roles if is_staff(role)}:
        if target == guild.default_role or target == guild.me or target in guild.roles and is_mapped(guild, target):
            continue
        value = result.setdefault(target, discord.PermissionOverwrite())
        staff = (target in guild.roles and is_staff(target)) or any(is_staff(r) for r in getattr(target, 'roles', []))
        value.view_channel = bool(staff)
        value.read_message_history = bool(staff)
        value.send_messages = False
        value.send_messages_in_threads = False
        value.create_public_threads = False
        value.create_private_threads = False
    result[guild.me] = discord.PermissionOverwrite(view_channel=True, send_messages=True,
        read_message_history=True, embed_links=True)
    return result


def channel(guild, *, name='server-log'):
    raw = db.get_setting(f'managed_channel:{guild.id}:{name}')
    parent = db.get_setting(f'managed_category:{guild.id}:staff')
    value = guild.get_channel(int(raw)) if raw and raw.isdigit() else None
    if not value or value not in guild.text_channels or not parent or str(value.category_id) != parent:
        return None
    if value.overwrites_for(guild.default_role).view_channel is not False:
        return None
    for target, rights in value.overwrites.items():
        staff = (target in guild.roles and (is_staff(target) or is_mapped(guild, target))
                 or any(is_staff(r) for r in getattr(target, 'roles', [])))
        if rights.view_channel is True and target != guild.me and not staff:
            return None
    permissions = value.permissions_for(guild.me)
    return value if permissions.view_channel and permissions.send_messages and permissions.embed_links else None


def bot_log(guild):
    """(channel, None) or (None, reason) for private managed-change notices. Read-only, fails closed."""
    from services.onboarding_service import alias
    raw = db.get_setting(f'managed_channel:{guild.id}:bot-log')
    value = guild.get_channel(int(raw)) if raw and raw.isdigit() else None
    if value is None:
        matches = [c for c in guild.text_channels if alias(c.name) == 'bot-log']
        if len(matches) != 1:
            return None, (f'{len(matches)} channels are named bot-log and none is linked' if matches
                          else 'no bot-log channel exists')
        value = matches[0]
    problem = private_problem(guild, value, 'bot-log')
    return (None, problem) if problem else (value, None)


def private_problem(guild, value, name):
    """Why this channel is not a safe private staff destination, or None. Read-only."""
    def allowed(role):
        # The template itself opens private areas to the linked GamerHQ Staff role.
        return is_staff(role) or is_mapped(guild, role)

    if value.permissions_for(guild.default_role).view_channel:
        return f'@everyone can view {name}'
    # Check each role: any non-staff explicit visibility grant could expose the log.
    for role in guild.roles:
        if (role != guild.default_role and not role.managed and not allowed(role)
                and value.permissions_for(role).view_channel):
            return f'non-staff role {role.id} can view {name}'
    own_role = getattr(guild, 'self_role', None)
    for target, rights in value.overwrites.items():
        if rights.view_channel is not True or target == guild.me or own_role is not None and target == own_role:
            continue
        roles = [target] if target in guild.roles else getattr(target, 'roles', [])
        if not any(allowed(role) for role in roles):
            return f'non-staff role or member {target.id} can view {name}'
    permissions = value.permissions_for(guild.me)
    if not (permissions.view_channel and permissions.send_messages and permissions.read_message_history):
        return f'GamerHQ needs View Channel, Send Messages and Read Message History in {name}'
    return None


def claim(guild_id, event):
    key = f'server_log:{guild_id}:' + hashlib.sha256(event.encode()).hexdigest()
    with db.connect() as connection:
        cursor = connection.execute('INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)', (key, 'reserved'))
        return cursor.rowcount == 1


async def emit(guild, event, title, description, *, management=True):
    """Trusted, bounded copy only. Reserve before send: uncertain delivery is not retried."""
    try:
        destination = channel(guild)
        if destination is None or not claim(guild.id, event):
            return False
        from cogs.server_management import OpenManagementView
        await destination.send(embed=discord.Embed(title=title[:200], description=description[:3500]),
            view=OpenManagementView() if management else None, allowed_mentions=discord.AllowedMentions.none())
        return True
    except Exception:
        # Startup/logging must never fail the operation or leak HTTP payloads/private values.
        log.warning('Server operational notice unavailable; review /server manage. No automatic resend.')
        return False


async def startup(guild, bot):
    from release_info import get_version, get_commit, release_notes
    version, commit = get_version(), get_commit()
    await emit(guild, f'deployment:{version}:{commit}', '🚀 GamerHQ Updated',
        f'**Version**\n{version} · {commit[:12]}\n\n**What’s New**\n' + release_notes() +
        '\n\n**Status**\n✅ Startup successful\n✅ Database ready\n✅ Persistent views loaded')
    from services.feature_guides import sync as sync_guides
    await sync_guides(guild)
    # Owner 2026-12-20: the main guide and #faq follow each release, not only Server Structure.
    from services.community_structure_service import refresh_guide
    await refresh_guide(guild)
    from services.text_translations import ensure_rules_button
    await ensure_rules_button(guild)
    from services import faq_channel
    await faq_channel.publish(guild)
    # Owner rule 2026-12-21: channel texts follow XP/achievement changes on every release.
    try:
        from services.progression_structure import refresh_texts
        await refresh_texts(guild, bot)
    except Exception:
        log.warning('#xp-progression text was not refreshed; Server Structure updates it.')
    try:
        from services import support_area
        await support_area.refresh(guild)
    except Exception:
        log.warning('SUPPORT GAMERHQ texts or VIP roles were not refreshed; Server Structure updates them.')
    try:
        from services import team_recruitment_board
        await team_recruitment_board.refresh(guild)
    except Exception:
        log.warning('#applications text was not refreshed; Managed Messages → Reset to Default updates it.')
    try:
        from services import role_panel_service
        await role_panel_service.refresh_intro(guild)
    except Exception as error:
        log.warning('Profile Settings in #choose-your-roles was not refreshed (%s); Managed Messages can reset it.',
                    type(error).__name__)
    try:
        from services import counting
        await counting.publish(guild, bot)
    except Exception:
        log.warning('#counting rules were not refreshed; Server Structure updates them.')
    try:
        from services import monster_hunt
        await monster_hunt.publish(guild)
    except Exception:
        log.warning('#monster-hunt rules were not refreshed; Server Structure updates them.')
    try:
        from services import coin_and_dice
        await coin_and_dice.publish(guild)
    except Exception:
        log.warning('#coin-and-dice rules were not refreshed; Server Structure updates them.')
    try:
        from cogs.translator import refresh as refresh_translator
        await refresh_translator(guild, bot)
    except Exception:
        log.warning('Translator message was not refreshed; Repair Channel in its Skill settings updates it.')
    from services.bot_posts import offer, restore_sent_views
    await offer(guild, version)
    try:
        from services.streamer_hub_service import forget_deleted_channels
        forget_deleted_channels(guild)
    except Exception:
        log.warning('Legacy streamer channel mappings were not reviewed; no retry needed.')
    try:
        await restore_sent_views(guild)
    except Exception:
        log.warning('Sent bot post previews were not refreshed; no retry needed.')


async def startup_checks(guild, bot):
    """Self-test and settings review; call after the Skills of this guild are restored."""
    from services.feature_selftest import after_deploy
    try:
        await after_deploy(guild, bot)
    except Exception:
        log.warning('Self-test unavailable; run /server dev → Self-Test.')
    from services.health_service import scan
    findings = await scan(guild, bot, messages=False)
    issues = [f for f in findings if f.state in {'CRITICAL', 'REPAIRABLE', 'RECONCILE', 'MANUAL_REVIEW'}]
    if issues:
        signature = hashlib.sha256('\n'.join(sorted(f.name + f.state for f in issues)).encode()).hexdigest()
        await emit(guild, 'warning:' + signature, '⚠️ GamerHQ Needs Attention',
            f'GamerHQ started successfully, but {len(issues)} server settings need review.\n'
            'Open **Server Management** or use `/server manage` to review structure, permissions and messages.')
