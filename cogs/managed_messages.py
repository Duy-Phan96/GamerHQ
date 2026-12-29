"""Ephemeral owner/admin UI for the existing /server pinned-messages command."""
import copy
import io
import sqlite3
from dataclasses import dataclass

import discord
from services import managed_message_service as service, managed_content_batch as batch
from services.server_service import ServerMessageError


async def error(interaction, message):
    send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    await send(message, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


@dataclass
class Session:
    guild: object
    actor_id: int
    generation: int = 0
    finished: bool = False


class EditorView(discord.ui.View):
    def __init__(self, session):
        super().__init__(timeout=600)
        self.session = session
        session.generation += 1
        self.generation = session.generation

    async def interaction_check(self, interaction):
        if (self.session.finished or self.generation != self.session.generation or
                interaction.user.id != self.session.actor_id or not interaction.guild or
                interaction.guild.id != self.session.guild.id or
                not service.authorized(interaction.guild, interaction.user)):
            await error(interaction, 'This editor expired, belongs to another administrator, or you no longer have access. Reopen /server pinned-messages.')
            return False
        return True

    async def on_error(self, interaction, exception, item):
        # Never echo Discord payloads, database values or custom URLs in errors.
        text = str(exception) if isinstance(exception, ServerMessageError) else 'Could not complete this action. Check /server health and reopen the editor.'
        await error(interaction, text)

    def button(self, label, callback, *, disabled=False, style=discord.ButtonStyle.secondary):
        item = discord.ui.Button(label=label, style=style, disabled=disabled)
        item.callback = callback
        self.add_item(item)

    def select(self, placeholder, options, callback):
        item = discord.ui.Select(placeholder=placeholder, options=options)
        async def selected(interaction):
            await callback(interaction, item.values[0])
        item.callback = selected
        self.add_item(item)

    async def cancel(self, interaction):
        self.session.finished = True
        await interaction.response.edit_message(content='Cancelled. No draft changes saved.', view=None)
        self.stop()


async def show(interaction, text, view):
    if interaction.response.is_done():
        await interaction.edit_original_response(content=text, view=view, allowed_mentions=discord.AllowedMentions.none())
    else:
        await interaction.response.edit_message(content=text, view=view, allowed_mentions=discord.AllowedMentions.none())


class Channels(EditorView):
    def __init__(self, session, states):
        super().__init__(session)
        self.states = states
        channels = {s['channel_id']: session.guild.get_channel(s['channel_id']) for s in states}
        options = [discord.SelectOption(label=c.name[:100], value=str(cid)) for cid, c in channels.items()]
        for start in range(0, len(options), 25):  # Discord allows 25 options per menu.
            self.select('Select channel' if start == 0 else 'More channels', options[start:start + 25], self.choose)
        self.button('Export Content', self.export_content, disabled=not states)
        self.button('Review Existing Pins', self.review_existing_pins)
        notification = service.load(service.legacy_notification_key(session.guild))
        if notification and any(b.get('target') == 'ROLE_stream-updates' for b in notification['buttons']):
            self.button('Review Notification Controls', self.review_notification_controls)
        if session.actor_id == session.guild.owner_id:
            self.button('Review Compact Selectors', self.review_compact_selectors)
            self.button('Review Voice Channel', self.review_voice_channel)
            self.button('Review Information Pins', self.review_introduction_setup)
            self.button('Review Rules', self.review_rules)
        self.button('Cancel', self.cancel)

    async def review_rules(self, interaction):
        from services import managed_rules as rules
        await interaction.response.defer(ephemeral=True, thinking=True)
        draft = await rules.preview(interaction.guild, interaction.user, interaction.client)
        row = draft['row']
        if draft['action'] in rules.ACTIONS:
            await interaction.followup.send(row['content'], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        other_ids = row['other_ids']
        ids = ', '.join(str(mid) for mid in other_ids[:10]) or 'None'
        if len(other_ids) > 10:
            ids += f' (+{len(other_ids) - 10} more)'
        text = f"Rules: {draft['action']} · {row['reason']}\nOther message IDs (preserved): {ids}\nNo original message will be deleted or unpinned."
        if row.get('selected') and draft['action'] != 'REGISTERED':
            text += f"\nReviewed existing message ID: {row['selected'].id}. It will not be deleted or unpinned."
        if draft['action'] == 'REGISTERED':
            text += f"\nVerified official message ID: {row['selected'].id}. After reviewing the official pin, the owner may remove an obsolete manual message in Discord."
        controls = {'view': ConfirmRules(self.session, draft)} if draft['action'] in rules.ACTIONS else {}
        await interaction.followup.send(text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none(), **controls)


    async def review_compact_selectors(self, interaction):
        from services import compact_selector_migration as migration
        await interaction.response.defer(ephemeral=True, thinking=True)
        drafts, report = await migration.preview(interaction.guild, interaction.user)
        summary = '\n'.join(f"{row['label']}: {row['status']}" for row in report)
        controls = {"view": ConfirmCompactSelectors(self.session, drafts)} if drafts else {}
        await interaction.followup.send(
            "Review compact selector controls (existing registered pins only):\n" + summary
            + "\nOnly verified rows will be updated. No role assignments or channel IDs change.",
            file=discord.File(io.BytesIO(batch.encode(report)), filename='compact-selectors-preview.json'),
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none(), **controls)

    async def review_voice_channel(self, interaction):
        from services.server_operations import preview_voice_channel
        await interaction.response.defer(ephemeral=True, thinking=True)
        draft, status = await preview_voice_channel(interaction.guild, interaction.user, interaction.client)
        controls = {"view": ConfirmVoiceChannel(self.session, draft)} if status == 'READY' else {}
        await interaction.followup.send(
            "Manage Voice channel: " + status + ". Only the verified existing Voice Channels parent is eligible. "
            "No category, generator or temporary rooms will change. After creation reopen Review Information Pins.",
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none(), **controls)

    async def review_introduction_setup(self, interaction):
        from services.server_operations import preview_introduction_setup
        await interaction.response.defer(ephemeral=True, thinking=True)
        draft, report = await preview_introduction_setup(interaction.guild, interaction.user, interaction.client)
        summary = '\n'.join(f"{row['label']}: {row['status']}" for row in report)
        controls = {"view": ConfirmIntroductionSetup(self.session, draft)} if draft['rows'] else {}
        await interaction.followup.send(
            "Review information pins (existing channels only):\n" + summary,
            file=discord.File(io.BytesIO(batch.encode(report)), filename='information-pin-preview.json'),
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none(), **controls)

    async def export_content(self, interaction):
        await interaction.response.defer(ephemeral=True)
        data = await batch.export(interaction.guild, interaction.user)
        await interaction.followup.send('Edit only the content fields, remove unchanged rows if desired, then upload the JSON using /server pinned-messages. Keep the server, keys and snapshots unchanged.', file=discord.File(io.BytesIO(batch.encode(data)), filename='gamerhq-content.json'), ephemeral=True)

    async def review_notification_controls(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        draft = await service.preview_notification_controls(interaction.guild, interaction.user)
        await interaction.followup.send(
            "Review Interests & Notifications: replace the retired **Stream Updates** button with "
            "**Public Events**. Existing message text, pin, other controls and all member role "
            "assignments are preserved. No new roles or channels are created.",
            view=ConfirmNotificationControls(self.session, draft), ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none())

    async def review_existing_pins(self, interaction):
        from services.server_operations import preview_pin_registration
        await interaction.response.defer(ephemeral=True, thinking=True)
        draft = await preview_pin_registration(interaction.guild, interaction.user, interaction.client)
        counts = {status: sum(row['status'] == status for row in draft['report'])
                  for status in ('READY', 'REGISTERED', 'REVIEW_REQUIRED')}
        controls = {"view": ConfirmPinRegistration(self.session, draft)} if draft['ready'] else {}
        await interaction.followup.send(
            f"Existing pin registration: {counts['READY']} ready · {counts['REGISTERED']} registered · "
            f"{counts['REVIEW_REQUIRED']} need review. "
            "Only verified existing pins can be registered. No Discord messages, buttons or channels will change.",
            file=discord.File(io.BytesIO(batch.encode(draft['report'])), filename='pin-registration-preview.json'),
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none(), **controls)

    async def choose(self, interaction, channel_id):
        states = [s for s in self.states if s['channel_id'] == int(channel_id)]
        if len(states) == 1:
            await open_message(interaction, self.session, states[0]['key'])
        else:
            await show(interaction, 'Select the managed message to edit:', Messages(self.session, states))


async def channels(interaction, session):
    await interaction.response.defer()
    states = await service.available(interaction.guild)
    await show(interaction, 'Select a managed channel.' if states else 'No editable managed pins found. Use Review Existing Pins to check existing mapped messages.', Channels(session, states))


class Messages(EditorView):
    def __init__(self, session, states):
        super().__init__(session)
        self.select('Select managed message', [discord.SelectOption(label=s['label'], value=s['key']) for s in states], self.choose)
        self.button('Back', self.back)
        self.button('Cancel', self.cancel)

    async def choose(self, interaction, key):
        await open_message(interaction, self.session, key)

    async def back(self, interaction):
        await channels(interaction, self.session)


async def open_message(interaction, session, key):
    await interaction.response.defer()
    state = service.load(key)
    if not state:
        raise ServerMessageError('Managed message unavailable. Reopen the editor.')
    await service.inspect(interaction.guild, state)
    await show(interaction, heading(state), Main(session, copy.deepcopy(state)))


def heading(draft):
    return (f"**{draft['label']}** · <#{draft['channel_id']}>\n"
            f"Message ID: `{draft['message_id']}` · Version {draft['version']}\n"
            f"{'Customized' if draft['customized'] else 'Default'} content. Changes remain a draft until Preview → Save Changes.")


class Main(EditorView):
    def __init__(self, session, draft):
        super().__init__(session)
        self.draft = draft
        self.button('Edit Content', self.edit)
        from services import managed_rules as rules
        if draft['key'] != rules.key(session.guild):
            self.button('Manage Buttons', self.buttons)
        self.button('Review Changes', self.preview, style=discord.ButtonStyle.primary)
        self.button('Reset to Default', self.reset)
        self.button('Back', self.back)
        self.button('Cancel', self.cancel)

    async def edit(self, interaction):
        await interaction.response.send_modal(ContentModal(self))

    async def buttons(self, interaction):
        await show(interaction, 'Buttons are ordered from top left to bottom right. Select a button to edit, remove, enable/disable or move it.', Buttons(self.session, self.draft))

    async def preview(self, interaction):
        draft = copy.deepcopy(self.draft)
        service.validate(interaction.guild, draft['key'], draft['content'], draft['buttons'])
        controls = Confirm(self.session, draft)
        await interaction.response.send_message(draft['content'], view=service.render(draft['buttons'], preview=True), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        await interaction.followup.send(heading(draft) + '\nPreview buttons are inert. Confirm to update this existing message.', view=controls, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    async def reset(self, interaction):
        # Reset is a separate confirmation, never an automatic setup operation.
        draft = copy.deepcopy(self.draft)
        draft['content'], draft['buttons'] = draft['default_content'], copy.deepcopy(draft['default_buttons'])
        await interaction.response.send_message(draft['content'], view=service.render(draft['buttons'], preview=True), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        await interaction.followup.send(f"Reset **{draft['label']}** in <#{draft['channel_id']}> to defaults? This overwrites custom text and buttons.", view=Confirm(self.session, self.draft, reset=True), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    async def back(self, interaction):
        await channels(interaction, self.session)


class ContentModal(discord.ui.Modal):
    def __init__(self, parent):
        super().__init__(title='Edit Markdown content', timeout=600)
        self.parent = parent
        self.body = discord.ui.TextInput(label='Discord Markdown (maximum 2000 characters)', style=discord.TextStyle.paragraph, default=parent.draft['content'], max_length=2000)
        self.add_item(self.body)

    async def on_submit(self, interaction):
        if not await self.parent.interaction_check(interaction):
            return
        try:
            service.validate(interaction.guild, self.parent.draft['key'], str(self.body), self.parent.draft['buttons'])
            self.parent.draft['content'] = str(self.body)
            await show(interaction, heading(self.parent.draft), Main(self.parent.session, self.parent.draft))
        except ServerMessageError as exc:
            await error(interaction, str(exc))

    async def on_error(self, interaction, exception):
        await error(interaction, 'Could not update the draft. Reopen the editor.')


class Confirm(EditorView):
    def __init__(self, session, draft, *, reset=False):
        super().__init__(session)
        self.draft, self.reset = copy.deepcopy(draft), reset
        self.button('Confirm Reset' if reset else 'Save Changes', self.save, style=discord.ButtonStyle.danger if reset else discord.ButtonStyle.success)
        self.button('Back', self.back)
        self.button('Cancel', self.cancel)

    async def save(self, interaction):
        await interaction.response.defer()
        try:
            updated = await service.save(interaction.guild, interaction.user, self.draft, reset=self.reset, confirmed=True)
        except ServerMessageError as exc:
            state = service.load(self.draft['key'])
            if state and state.get('pending') and state['version'] != self.draft['version']:
                self.session.finished = True
                await show(interaction, str(exc), None)
                self.stop()
                return
            raise
        self.session.finished = True
        await show(interaction, f"Saved **{updated['label']}** in <#{updated['channel_id']}>. Existing message ID `{updated['message_id']}` and pin preserved.", None)
        self.stop()

    async def back(self, interaction):
        await show(interaction, heading(self.draft), Main(self.session, self.draft))


class Buttons(EditorView):
    def __init__(self, session, draft, selected=None):
        super().__init__(session)
        self.draft, self.selected = draft, selected
        if draft['buttons']:
            options = [discord.SelectOption(label=f"{i+1}. {b['label']}"[:100], value=str(i),
                                            description=f"{b['type']} · {'enabled' if b['enabled'] else 'disabled'}", default=i == selected)
                       for i, b in enumerate(draft['buttons'])]
            self.select('Select button', options, self.choose)
        self.button('Add Link Button', self.add_link, disabled=len(draft['buttons']) >= 25)
        allowed = service.specs(session.guild)[draft['key']][2]
        if allowed:
            self.button('Add Action Button', self.add_action, disabled=len(draft['buttons']) >= 25)
        self.button('Edit Button', self.edit, disabled=selected is None)
        self.button('Remove Button', self.remove, disabled=selected is None)
        self.button('Enable / Disable', self.toggle, disabled=selected is None)
        self.button('Move Up', self.up, disabled=selected is None or selected == 0)
        self.button('Move Down', self.down, disabled=selected is None or selected == len(draft['buttons'])-1)
        self.button('Back', self.back)
        self.button('Cancel', self.cancel)

    async def refresh(self, interaction):
        await show(interaction, 'Manage buttons. Order is shown in the selection menu. Changes are still a draft.', Buttons(self.session, self.draft, self.selected))

    async def choose(self, interaction, selected):
        self.selected = int(selected)
        await self.refresh(interaction)

    async def add_link(self, interaction):
        await interaction.response.send_modal(ButtonModal(self, dict(label='Open link', emoji='', type='LINK', target='', enabled=True)))

    async def add_action(self, interaction):
        await show(interaction, 'Select an existing GamerHQ action. Actions are restricted to their canonical boards.', Actions(self.session, self.draft))

    async def edit(self, interaction):
        await interaction.response.send_modal(ButtonModal(self, self.draft['buttons'][self.selected], self.selected))

    async def remove(self, interaction):
        self.draft['buttons'].pop(self.selected)
        self.selected = None
        await self.refresh(interaction)

    async def toggle(self, interaction):
        b = self.draft['buttons'][self.selected]
        b['enabled'] = not b['enabled']
        await self.refresh(interaction)

    async def move(self, interaction, step):
        other = self.selected + step
        if not 0 <= other < len(self.draft['buttons']):
            raise ServerMessageError('Select a valid button position.')
        buttons = self.draft['buttons']
        buttons[other], buttons[self.selected] = buttons[self.selected], buttons[other]
        self.selected = other
        await self.refresh(interaction)

    async def up(self, interaction):
        await self.move(interaction, -1)

    async def down(self, interaction):
        await self.move(interaction, 1)

    async def back(self, interaction):
        await show(interaction, heading(self.draft), Main(self.session, self.draft))


class Actions(EditorView):
    def __init__(self, session, draft):
        super().__init__(session)
        self.draft = draft
        used = {b['target'] for b in draft['buttons'] if b['type'] == 'ACTION'}
        choices = [key for key in service.specs(session.guild)[draft['key']][2] if key not in used and key != 'HOUSEHOLD_CHECK_REQUEST']
        if choices:
            self.select('Choose action', [discord.SelectOption(label=service.ACTIONS[key][0], value=key) for key in choices], self.choose)
        self.button('Back', self.back)
        self.button('Cancel', self.cancel)

    async def choose(self, interaction, action):
        if action == 'HOUSEHOLD_CHECK_REQUEST':
            raise service.ServerMessageError('This legacy action is retired. Choose Electricity instead.')
        button = dict(label=service.ACTIONS[action][0], emoji='', type='ACTION', target=action, enabled=True)
        buttons = self.draft['buttons'] + [button]
        service.validate(interaction.guild, self.draft['key'], self.draft['content'], buttons)
        self.draft['buttons'] = buttons
        await self.back(interaction)

    async def back(self, interaction):
        await show(interaction, 'Select the action button to edit its label or emoji.', Buttons(self.session, self.draft))


class ButtonModal(discord.ui.Modal):
    def __init__(self, parent, config, index=None):
        super().__init__(title='Edit button', timeout=600)
        self.parent, self.config, self.index = parent, copy.deepcopy(config), index
        self.label_input = discord.ui.TextInput(label='Label', default=config['label'], max_length=80)
        self.emoji_input = discord.ui.TextInput(label='Emoji (optional)', default=config['emoji'], required=False, max_length=100)
        self.add_item(self.label_input)
        self.add_item(self.emoji_input)
        self.url_input = None
        if config['type'] == 'LINK':
            self.url_input = discord.ui.TextInput(label='Public HTTPS URL (no secrets)', default=config['target'], max_length=512)
            self.add_item(self.url_input)

    async def on_submit(self, interaction):
        if not await self.parent.interaction_check(interaction):
            return
        config = self.config
        config['label'], config['emoji'] = str(self.label_input), str(self.emoji_input)
        if self.url_input is not None:
            config['target'] = str(self.url_input)
        buttons = copy.deepcopy(self.parent.draft['buttons'])
        if self.index is None:
            buttons.append(config)
        else:
            buttons[self.index] = config
        try:
            service.validate(interaction.guild, self.parent.draft['key'], self.parent.draft['content'], buttons)
            self.parent.draft['buttons'] = buttons
            await self.parent.refresh(interaction)
        except ServerMessageError as exc:
            await error(interaction, str(exc))

    async def on_error(self, interaction, exception):
        await error(interaction, 'Could not update the button draft. Reopen the editor.')


async def open_editor(interaction):
    try:
        service.require_admin(interaction.guild, interaction.user)
        await interaction.response.defer(ephemeral=True)
        states = await service.available(interaction.guild)
        text = ('**Managed Pinned Messages**\nSelect a channel or upload a portable content pack via /server pinned-messages. Unknown/manual pins are excluded.' if states else
                'No editable managed pins found. Use Review Existing Pins to check existing mapped messages.')
        await interaction.followup.send(text, view=Channels(Session(interaction.guild, interaction.user.id), states), ephemeral=True)
    except (ServerMessageError, discord.HTTPException, sqlite3.Error, ValueError):
        await error(interaction, 'Owner/admin access and healthy managed pins are required. Check /server health and setup Repair.')

class ConfirmVoiceChannel(EditorView):
    def __init__(self, session, draft):
        super().__init__(session)
        self.draft = draft
        self.button('Create Manage Voice Channel', self.apply, style=discord.ButtonStyle.success)
        self.button('Cancel', self.cancel)

    async def apply(self, interaction):
        from services.server_operations import apply_voice_channel
        self.session.finished = True
        self.stop()
        await interaction.response.defer()
        done, skipped = await apply_voice_channel(interaction.guild, interaction.user,
                                                  self.draft, interaction.client, confirmed=True)
        await show(interaction, f"Created: {len(done)} · Skipped: {len(skipped)}. "
                   "Reopen /server pinned-messages → Review Information Pins.", None)


class ConfirmIntroductionSetup(EditorView):
    def __init__(self, session, draft):
        super().__init__(session)
        self.draft = draft
        self.button('Create Verified Information Pins', self.apply, style=discord.ButtonStyle.success)
        self.button('Cancel', self.cancel)

    async def apply(self, interaction):
        from services.server_operations import apply_introduction_setup
        self.session.finished = True
        self.stop()
        await interaction.response.defer()
        done, skipped = await apply_introduction_setup(interaction.guild, interaction.user,
                                                       self.draft, interaction.client, confirmed=True)
        await show(interaction, f"Created: {len(done)} · Skipped: {len(skipped)}. "
                   "Existing messages and channels were retained. Reopen /server pinned-messages.", None)
        await interaction.followup.send(file=discord.File(io.BytesIO(batch.encode(dict(created=done, skipped=skipped))),
            filename='information-pin-result.json'), ephemeral=True)


class ConfirmNotificationControls(EditorView):
    def __init__(self, session, draft):
        super().__init__(session)
        self.draft = copy.deepcopy(draft)
        self.button('Replace Legacy Button', self.apply, style=discord.ButtonStyle.success)
        self.button('Cancel', self.cancel)

    async def apply(self, interaction):
        self.session.finished = True
        self.stop()
        await interaction.response.defer()
        await service.save(interaction.guild, interaction.user, self.draft,
                           notification_repair=True, confirmed=True)
        await show(interaction, 'Notification controls updated. Text and existing role assignments preserved. '
                   'Reopen /server pinned-messages to edit the pin.', None)


class ConfirmCompactSelectors(EditorView):
    def __init__(self, session, drafts):
        super().__init__(session)
        self.drafts = copy.deepcopy(drafts)
        self.button('Apply Compact Selectors', self.apply, style=discord.ButtonStyle.success)
        self.button('Cancel', self.cancel)

    async def apply(self, interaction):
        from services import compact_selector_migration as migration
        self.session.finished = True
        self.stop()
        await interaction.response.defer()
        results = await migration.apply(interaction.guild, interaction.user, self.drafts, confirmed=True)
        counts = {status: sum(r['status'] == status for r in results)
                  for status in ('SAVED', 'SKIPPED', 'PENDING')}
        await show(interaction, f"Saved: {counts['SAVED']} · Skipped: {counts['SKIPPED']} · Pending: {counts['PENDING']}."
                   " Reopen the editor; do not retry pending delivery.", None)
        await interaction.followup.send(file=discord.File(io.BytesIO(batch.encode(results)),
            filename='compact-selectors-result.json'), ephemeral=True)


class ConfirmPinRegistration(EditorView):
    def __init__(self, session, draft):
        super().__init__(session)
        self.draft = copy.deepcopy(draft)
        self.button('Register Verified Pins', self.apply, style=discord.ButtonStyle.success)
        self.button('Cancel', self.cancel)

    async def apply(self, interaction):
        from services.server_operations import apply_pin_registration
        self.session.finished = True
        self.stop()
        await interaction.response.defer()
        results = await apply_pin_registration(interaction.guild, interaction.user, self.draft,
                                               interaction.client, confirmed=True)
        registered = sum(row['status'] == 'REGISTERED' for row in results)
        await show(interaction, f"Registered: {registered} · Skipped: {len(results) - registered}. "
                   "No Discord messages, buttons or channels were changed. Reopen /server pinned-messages.", None)
        await interaction.followup.send(file=discord.File(io.BytesIO(batch.encode(results)),
            filename='pin-registration-result.json'), ephemeral=True)


class ConfirmRules(EditorView):
    def __init__(self, session, draft):
        super().__init__(session)
        self.draft = draft
        self.button('Confirm Rules', self.apply, style=discord.ButtonStyle.success)
        self.button('Cancel', self.cancel)

    async def apply(self, interaction):
        from services import managed_rules as rules
        await interaction.response.defer(ephemeral=True)
        message = await rules.confirm(interaction.guild, interaction.user, self.draft, interaction.client, confirmed=True)
        self.session.finished = True
        self.stop()
        await show(interaction, f'Rules verified and registered: <#{message.channel.id}> · message ID `{message.id}`. All previous messages retained. Reopen Review Rules before any manual cleanup.', None)


class ConfirmContentBatch(EditorView):
    def __init__(self, session, drafts):
        super().__init__(session)
        self.drafts = copy.deepcopy(drafts)
        self.button('Apply Content Update', self.apply, style=discord.ButtonStyle.success)
        self.button('Cancel', self.cancel)

    async def apply(self, interaction):
        self.session.finished = True
        self.stop()
        await interaction.response.defer()
        results = await batch.apply(interaction.guild, interaction.user, self.drafts, confirmed=True)
        counts = {status: sum(r['status'] == status for r in results)
                  for status in ('SAVED', 'SKIPPED', 'PENDING')}
        remaining = len(self.drafts) - len(results)
        await show(interaction, f"Saved: {counts['SAVED']} · Skipped: {counts['SKIPPED']} · Pending: {counts['PENDING']} · Not attempted: {remaining}. "
                   "Existing pins and controls retained. Review pending delivery in /server health before retrying.", None)
        await interaction.followup.send(file=discord.File(io.BytesIO(batch.encode(results)), filename='content-update-result.json'), ephemeral=True)


async def open_batch(interaction, attachment):
    try:
        service.require_admin(interaction.guild, interaction.user)
        if attachment.size > batch.MAX_BYTES:
            raise ServerMessageError('Content update file is too large.')
        await interaction.response.defer(ephemeral=True)
        drafts, report = await batch.preview_upload(interaction.guild, interaction.user, await attachment.read())
        counts = {status: sum(r['status'] == status for r in report)
                  for status in ('READY', 'UNCHANGED', 'CONFLICT', 'REVIEW_REQUIRED')}
        # Webhook.send accepts an omitted view, but rejects an explicit None.
        # An unchanged, conflicted or review-only preview must still return its report.
        controls = {"view": ConfirmContentBatch(Session(interaction.guild, interaction.user.id), drafts)} if drafts else {}
        await interaction.followup.send(
            f"Content update preview: {counts['READY']} ready · {counts['UNCHANGED']} unchanged · "
            f"{counts['CONFLICT']} conflicts · {counts['REVIEW_REQUIRED']} need review. "
            "Review the attached before/after report. Only ready rows will be attempted; buttons remain unchanged.",
            file=discord.File(io.BytesIO(batch.encode(report)), filename='content-update-preview.json'),
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none(), **controls)
    except (ServerMessageError, discord.HTTPException, sqlite3.Error, ValueError, TimeoutError) as exc:
        await error(interaction, str(exc) if isinstance(exc, ServerMessageError) else 'Could not preview the content file. Reopen the editor.')
