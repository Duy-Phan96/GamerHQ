"""Private persistent approval buttons for managed-channel drift."""
import logging
import asyncio
import sqlite3
import discord
from discord.ext import commands, tasks

from database import db, tenants
from services.tenant_routing import tenant_cycle
from services import channel_change_service as changes
from services import server_change_observer as observer
from services.onboarding_service import alias, is_staff
from services.response_service import SafeView
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)


def log_channel(guild):
    raw = db.get_setting(f'managed_channel:{guild.id}:bot-log')
    channel = guild.get_channel(int(raw)) if raw and raw.isdigit() else None
    if channel is None:
        matches = [c for c in guild.text_channels if alias(c.name) == 'bot-log']
        channel = matches[0] if len(matches) == 1 else None
    if channel is None or channel.permissions_for(guild.default_role).view_channel:
        return None
    # Check each role: any non-staff explicit visibility grant could expose the log.
    if any(not is_staff(role) and role != guild.default_role and not role.managed
           and channel.permissions_for(role).view_channel for role in guild.roles):
        return None
    for target, overwrite in channel.overwrites.items():
        staff = (target in guild.roles and is_staff(target)) or (isinstance(target, discord.Member) and any(is_staff(r) for r in target.roles))
        if target != guild.me and not staff and overwrite.view_channel is True:
            return None
    return channel


def render(record):
    status = record['status']
    title = ('🚨 Security-sensitive drift auto-repaired' if status == 'auto_repaired' else
             '🚨 Security repair FAILED — immediate owner attention required' if status == 'repair_failed' else
             '⚠️ Managed channel deleted' if 'deleted' in record['change_types'] else '⚙️ Server change detected')
    lines = [title, f"Resource: {record['resource_key']} ({record['resource_id']})",
             f"Risk: {record['risk_level']} · Status: {status}"]
    for field in record['change_types']:
        if field == 'permissions':
            before = record['old_desired_state'].get(field, {})
            after = record['current_discord_state'].get(field, {})
            ids = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
            lines.append('Managed permission differences:')
            for tid in ids[:6]:
                prior = discord.PermissionOverwrite.from_pair(*(discord.Permissions(v) for v in before.get(tid, [0, 0])))
                actual = discord.PermissionOverwrite.from_pair(*(discord.Permissions(v) for v in after.get(tid, [0, 0])))
                label = '@everyone' if tid == str(record['guild_id']) else f'Role/member {tid}'
                for bit in ('view_channel', 'send_messages', 'read_message_history', 'embed_links', 'attach_files',
                            'send_messages_in_threads', 'create_public_threads', 'create_private_threads', 'manage_messages'):
                    if getattr(prior, bit) != getattr(actual, bit):
                        lines.append(f'{label} {bit.replace("_", " ")}: desired {getattr(prior, bit)} → Discord {getattr(actual, bit)}')
            if len(ids) > 6:
                lines.append(f'… {len(ids) - 6} further overwrite differences; review Discord before acting.')
        else:
            lines.append(f"{field}: desired {record['old_desired_state'].get(field)} → Discord {record['current_discord_state'].get(field)}")
    if status == 'pending':
        lines.append('Only owner/admin can approve. Ignore keeps drift unresolved. Unsupported permissions cannot be adopted.')
    if status == 'auto_repaired':
        lines.append('Known-safe private/bot access restored automatically; unsafe permissions cannot be approved.')
    if record.get('restore_warning'):
        lines.append(record['restore_warning'])
    if record.get('resolution'):
        lines.append(record['resolution'])
    marker = f"Change: {record['resource_id']}/{record['revision']}"
    return '\n'.join(lines)[:1850] + '\n' + marker


class ChangeView(SafeView):
    def __init__(self, record, notify):
        super().__init__(timeout=None)
        self.record = record
        self.notify = notify
        deleted = 'deleted' in record['change_types']
        options = [('♻️ Restore Channel', 'restore'), ('🗑️ Remove from Setup', 'remove')] if deleted else [('✅ Apply to Setup', 'adopt'), ('↩️ Revert Change', 'revert')]
        options.append(('❌ Ignore', 'ignore'))
        for label, action in options:
            button = discord.ui.Button(label=label, style=discord.ButtonStyle.secondary,
                custom_id=f"gamerhq:change:{record['guild_id']}:{record['resource_id']}:{record['revision']}:{action}")
            async def callback(interaction, action=action):
                try:
                    changes.adoption.authorize(interaction.guild, interaction.user)
                    if interaction.guild.id != self.record['guild_id']:
                        raise ServerMessageError('This approval belongs to a different server.')
                except ServerMessageError as exc:
                    await interaction.response.send_message(str(exc), ephemeral=True)
                    return
                await interaction.response.defer(ephemeral=True)
                try:
                    updated = await changes.act(interaction.guild, interaction.user, self.record['resource_id'],
                                                self.record['revision'], action)
                    await self.notify(interaction.guild, updated)
                    await interaction.followup.send(f"Managed change: {updated['status']}.", ephemeral=True)
                except (ServerMessageError, discord.HTTPException) as exc:
                    await interaction.followup.send(str(exc), ephemeral=True)
            button.callback = callback
            self.add_item(button)


class ServerChanges(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._notification_locks = {}

    async def cog_load(self):
        if getattr(self.bot, 'guild_routes', None) is None:
            self.restore_tenant_views(None)
        self.maintenance.start()

    def restore_tenant_views(self, guild_id):
        for record in changes.records(guild_id):
            if record['status'] == 'pending' and record.get('message_id'):
                self.bot.add_view(ChangeView(record, self.notify), message_id=record['message_id'])

    @commands.Cog.listener()
    async def on_ready(self):
        from services import structure_adoption_service as structure
        for guild in self.bot.guilds:
            try:
                observer.feed.enable(guild)
                await structure.bootstrap(guild)
                await observer.reconcile(guild)
            except Exception:
                log.exception('Runtime structure bootstrap failed guild=%s', guild.id)

    async def cog_unload(self):
        self.maintenance.cancel()
        for task in changes._timers.values():
            task.cancel()
        changes._timers.clear()
        changes._dirty.clear()

    @commands.Cog.listener()
    async def on_resumed(self):
        for guild in self.bot.guilds:
            try:
                await observer.reconcile(guild)
            except Exception:
                log.exception('Owner change reconciliation failed guild=%s', guild.id)

    @commands.Cog.listener()
    async def on_guild_join(self, guild):
        await observer.reconcile(guild)

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        await observer.observe(channel.guild, observer.kind_of(channel), None, channel)

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before, after):
        from services import structure_adoption_service as structure
        guild, kind = after.guild, observer.kind_of(after)
        observer.feed.enable(guild)
        mark = observer.history_mark(guild)
        try:
            if isinstance(after, discord.CategoryChannel) and structure.category_mapping(guild, after.id):
                actor_id = await structure.audit_actor(guild, after.id, discord.AuditLogAction.channel_update)
                await structure.observe_category_update(before, after, actor_id=actor_id)
            elif isinstance(after, (discord.TextChannel, discord.VoiceChannel, discord.ForumChannel)) and structure.channel_mapping(guild, after.id):
                actor_id = await structure.audit_actor(guild, after.id, discord.AuditLogAction.channel_update)
                outcome = await structure.observe_channel_update(before, after, actor_id=actor_id)
                # Preserve the established security-review/repair contract.
                if isinstance(after, discord.TextChannel) and outcome.get('permissions_changed') and changes.identify(guild, after.id):
                    await changes.detect(before, after, self.notify, routes=getattr(self.bot, 'guild_routes', None))
        finally:
            # Unmapped resources and fields missing from the legacy log are no longer lost.
            # Known bot writes suppressed by the legacy observer are recorded here too.
            await observer.observe(guild, kind, before, after,
                ignore=observer.covered_fields(guild, after, kind, mark))

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        from services import structure_adoption_service as structure
        guild, kind = channel.guild, observer.kind_of(channel)
        observer.feed.enable(guild)
        mark = observer.history_mark(guild)
        try:
            if isinstance(channel, discord.CategoryChannel) and structure.category_mapping(guild, channel.id):
                actor_id = await structure.audit_actor(guild, channel.id, discord.AuditLogAction.channel_delete)
                await structure.observe_category_delete(channel, actor_id=actor_id)
            elif isinstance(channel, (discord.TextChannel, discord.VoiceChannel, discord.ForumChannel)) and structure.channel_mapping(guild, channel.id):
                actor_id = await structure.audit_actor(guild, channel.id, discord.AuditLogAction.channel_delete)
                await structure.observe_channel_delete(channel, actor_id=actor_id)
        finally:
            await observer.observe(guild, kind, channel, None,
                record=not observer.covered_fields(guild, channel, kind, mark, deleted=True))

    @commands.Cog.listener()
    async def on_guild_role_create(self, role):
        await observer.observe(role.guild, 'role', None, role)

    @commands.Cog.listener()
    async def on_guild_role_update(self, before, after):
        await observer.observe(after.guild, 'role', before, after)

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        await observer.observe(role.guild, 'role', role, None)

    @commands.Cog.listener()
    async def on_guild_update(self, before, after):
        await observer.observe(after, 'guild', before, after)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload):
        if payload.guild_id is None:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return
        from services import structure_adoption_service as structure
        await structure.observe_managed_message_delete(guild, payload.channel_id, payload.message_id)

    async def notify(self, guild, record):
        key = (guild.id, record['resource_id'])
        async with self._notification_locks.setdefault(key, asyncio.Lock()):
            # Delivery must never overwrite a newer approval/event record.
            record = changes.load(*key) or record
            await self._notify(guild, record)

    async def _notify(self, guild, record):
        channel = log_channel(guild)
        if not channel:
            log.warning('Managed drift retained without notification: private bot-log unavailable guild=%s', guild.id)
            return
        view = ChangeView(record, self.notify) if record['status'] == 'pending' else None
        try:
            message = None
            if record.get('message_id') and record.get('notification_channel_id') == channel.id:
                try:
                    message = await channel.fetch_message(record['message_id'])
                except discord.NotFound:
                    pass
            if message is None:
                marker = f"Change: {record['resource_id']}/{record['revision']}"
                async for candidate in channel.history(limit=30):
                    if candidate.author.id == guild.me.id and marker in (candidate.content or ''):
                        message = candidate
                        break
            if message:
                if message.author.id != guild.me.id:
                    raise ServerMessageError('Notification mapping points to another author; retained for review.')
                await message.edit(content=render(record), view=view, allowed_mentions=discord.AllowedMentions.none())
            else:
                message = await channel.send(content=render(record), view=view, allowed_mentions=discord.AllowedMentions.none())
            current = changes.load(guild.id, record['resource_id'])
            if current:
                current.update(notification_channel_id=channel.id, message_id=message.id,
                    delivered_status=record['status'] if current['revision'] == record['revision'] and current['status'] == record['status'] else None)
                changes.store(current)
        except (discord.HTTPException, ServerMessageError):
            log.exception('Managed change notification failed guild=%s', guild.id)

    @tasks.loop(seconds=60)
    @tenant_cycle
    async def maintenance(self):
        try:
            await self._maintenance()
        except sqlite3.Error:
            log.exception('Managed channel maintenance database unavailable; retry next cycle.')

    async def _maintenance(self):
        changes.expire()
        tenant = tenants.current()
        for record in changes.records(tenant.guild_id if tenant else None):
            guild = self.bot.get_guild(record['guild_id'])
            if guild and record['status'] == 'repair_failed':
                channel = guild.get_channel(record['resource_id'])
                if channel:
                    try:
                        await changes.process(guild, channel, record['resource_key'], self.notify, security=True)
                    except (discord.HTTPException, ServerMessageError):
                        log.exception('Security repair retry failed guild=%s', guild.id)
            if guild and (record['status'] == 'pending' or not record.get('message_id') or record.get('delivered_status') != record['status']):
                await self.notify(guild, record)

    @maintenance.before_loop
    async def before_maintenance(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(ServerChanges(bot))
