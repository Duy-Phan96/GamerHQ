"""Copyable, private Discord reports with an optional full text export."""
from io import BytesIO
import logging

import discord

log = logging.getLogger(__name__)
REPORT_ACTIONS = {'gamerhq:report:copy': 'Copy Report', 'gamerhq:report:full': 'Full Report',
                  'gamerhq:report:previous': 'Previous Report Page', 'gamerhq:report:next': 'Next Report Page'}


async def report_error(interaction, error, action):
    code = error.code if isinstance(error, discord.HTTPException) else None
    acknowledged = interaction.response.is_done()
    log.warning('Discord report action=%s interaction=%s guild=%s acknowledged=%s error=%s code=%s',
                action, getattr(interaction, 'id', None), getattr(interaction, 'guild_id', None),
                acknowledged, type(error).__name__, code)
    if acknowledged or code in (10062, 40060) or isinstance(error, (discord.InteractionResponded, TimeoutError, OSError)):
        return
    try:
        await interaction.response.send_message(
            f'{action} could not finish. Reopen the panel and try again. This report action is read-only.',
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
    except (discord.HTTPException, discord.InteractionResponded, TimeoutError, OSError):
        return


class ReportErrors:
    """Handle report callbacks separately from the parent's setup actions."""

    async def on_error(self, interaction, error, item):
        action = REPORT_ACTIONS.get(getattr(item, 'custom_id', None))
        if action:
            await report_error(interaction, error, action)
        else:
            await super().on_error(interaction, error, item)


def pages(text, limit=1850):
    remaining = text.replace('```', '``\u200b`')
    while len(remaining.encode('utf-16-le')) // 2 > limit:
        end = len(remaining.encode('utf-16-le')[:2 * limit].decode('utf-16-le', errors='ignore'))
        newline = remaining.rfind('\n', 0, end)
        split = newline + 1 if newline > 0 else end
        yield remaining[:split]
        remaining = remaining[split:]
    yield remaining


async def copy_report(interaction, text):
    chunks = list(pages(text))
    await interaction.response.send_message(ephemeral=True, allowed_mentions=discord.AllowedMentions.none(),
                                            content=f'```text\n{chunks[0]}\n```',
                                            view=ReportPages(interaction, chunks) if len(chunks) > 1 else None)


async def full_report(interaction, text, filename):
    await interaction.response.send_message(ephemeral=True, allowed_mentions=discord.AllowedMentions.none(),
                                            file=discord.File(BytesIO(text.encode('utf-8')), filename=filename),
                                            view=CopyFullReport(interaction, text))


def repair_preview_report(guild, draft):
    """Describe the reviewed repair selection without scanning or applying anything."""
    from database import db
    from services.server_operations import in_phase, needs_repair
    from services.server_service import ServerMessageError

    if draft['mode'] != 'repair' or draft['guild_id'] != guild.id:
        raise ValueError('Repair preview required.')
    scope = draft.get('scope')
    decisions = []
    kinds = {
        'category': 'Review managed category permissions',
        'text': 'Review managed name, placement and permissions',
        'voice': 'Review managed name, placement and permissions',
        'message': 'Review existing managed pin, registration or default content',
        'order': 'Review managed channel order',
        'bot-role': 'Review existing bot grouping',
    }
    with db.read_only():
        for row in draft['rows']:
            status, kind = row['status'], row['kind']
            label = 'Channel settings' if kind == 'warning' else ' '.join(row['label'].split())
            if not in_phase(row, scope):
                decision, reason = 'Skip', 'Outside the selected repair scope'
            elif row.get('optional'):
                decision, reason = 'Skip', 'Optional resource retained'
            elif scope in ('channels', 'placement') and not row.get('destination'):
                decision, reason = 'Skip', 'No verified destination'
            elif row.get('skill_protected') or row.get('shared_event_parent'):
                decision, reason = 'Skip', 'Protected Skill resource or shared event parent'
            elif status != 'EXACT_MATCH' or row.get('resource') is None:
                decision, reason = 'Skip', 'No verified linked resource; review identity separately'
            else:
                try:
                    needed = needs_repair(guild, row, placement=scope == 'placement')
                except ServerMessageError:
                    decision, reason = 'Needs review', 'Policy could not be verified; confirmation revalidates before any change'
                else:
                    if needed:
                        decision = 'Repair candidate'
                        reason = ('Review managed placement; retain permissions' if scope == 'placement'
                                  else kinds.get(kind, 'Review managed repair'))
                    else:
                        decision, reason = 'Skip', 'No eligible repair under the reviewed policy'
            decisions.append((decision, label, kind, status, reason))
    lines = [
        'GamerHQ Fix Common Issues — read-only repair preview',
        f"Scope: {scope or 'all managed resources'}",
        'Repair candidates are selected for fresh validation, not guaranteed changes. Changed or unsafe resources are skipped.',
        ' · '.join(f'{name}: {sum(item[0] == name for item in decisions)}'
                   for name in ('Repair candidate', 'Skip', 'Needs review')),
    ]
    for decision, label, kind, status, reason in decisions:
        lines.append(f'[{decision}] {label} ({kind}) — Identity: {status} — {reason}')
    return '\n'.join(lines) + '\n'


async def send_repair_report(view, interaction, *, download=False):
    """Recheck the original owner, guild and plan lifetime on every export."""
    import time

    parent = getattr(view, 'parent', view)
    if (parent.repair_report_text is None or parent.finished or parent.is_finished()
            or view.is_finished() or time.time() - parent.draft['created'] > 240):
        await interaction.response.send_message('This repair report is closed or expired. Open a fresh preview.',
                                                ephemeral=True)
        return
    if (interaction.guild is None or interaction.guild.id != parent.guild.id
            or interaction.user.id != parent.admin_id
            or interaction.user.id != interaction.guild.owner_id):
        await interaction.response.send_message('Only the server owner can access this report.', ephemeral=True)
        return
    if not await view.interaction_check(interaction):
        return
    if download:
        await full_report(interaction, parent.repair_report_text, 'repair-preview.txt')
    else:
        await copy_report(interaction, parent.repair_report_text)


class CopyFullReport(ReportErrors, discord.ui.View):
    def __init__(self, interaction, text):
        super().__init__(timeout=240)
        self.guild_id = interaction.guild.id
        self.actor_id = interaction.user.id
        self.text = text

    async def interaction_check(self, interaction):
        return await report_owner_check(interaction, self.guild_id, self.actor_id)

    @discord.ui.button(label='Copy Report', custom_id='gamerhq:report:copy')
    async def copy(self, interaction, button):
        await copy_report(interaction, self.text)


async def report_owner_check(interaction, guild_id, actor_id):
    allowed = (interaction.guild_id == guild_id and interaction.user.id == actor_id
               and actor_id == interaction.guild.owner_id)
    if not allowed:
        await interaction.response.send_message('This report is private.', ephemeral=True)
    return allowed


class ReportPages(ReportErrors, discord.ui.View):
    def __init__(self, interaction, chunks):
        super().__init__(timeout=240)
        self.guild_id = interaction.guild.id
        self.actor_id = interaction.user.id
        self.chunks = chunks
        self.index = 0
        self.previous.disabled = True

    async def interaction_check(self, interaction):
        return await report_owner_check(interaction, self.guild_id, self.actor_id)

    async def turn(self, interaction, offset):
        previous = self.index
        self.index = max(0, min(previous + offset, len(self.chunks) - 1))
        self.previous.disabled = self.index == 0
        self.next.disabled = self.index == len(self.chunks) - 1
        try:
            await interaction.response.edit_message(content=f'```text\n{self.chunks[self.index]}\n```', view=self,
                                                    allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            self.index = previous
            self.previous.disabled = previous == 0
            self.next.disabled = previous == len(self.chunks) - 1
            raise

    @discord.ui.button(label='Previous Page', custom_id='gamerhq:report:previous')
    async def previous(self, interaction, button):
        await self.turn(interaction, -1)

    @discord.ui.button(label='Next Page', custom_id='gamerhq:report:next')
    async def next(self, interaction, button):
        await self.turn(interaction, 1)
