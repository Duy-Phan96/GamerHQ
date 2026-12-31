"""Persistent support controls; every action checks current membership and scope."""
import logging
import discord
from discord import app_commands
from discord.ext import commands, tasks
from database import db, tenants
from services import ticket_service as tickets
from services.response_service import SafeView, report_error
from services.tenant_routing import add_shared_entry_view, tenant_cycle

log = logging.getLogger(__name__)

async def reply_error(interaction, error):
    if isinstance(error, (ValueError, tickets.ServerMessageError)):
        await interaction.followup.send(f'⚠️ {error}', ephemeral=True)
    else:
        await report_error(interaction,error,'support ticket')

async def reply_opened_ticket(interaction, item, created, *, request=False):
    """Link the saved private chat; an uncertain creation is not a ready ticket."""
    guild = interaction.guild
    channel_id = item.get('channel_id')
    channel = guild.get_channel(channel_id) if channel_id else None
    if channel is None and channel_id:
        try:
            channel = await guild.fetch_channel(channel_id)
        except (discord.HTTPException, TimeoutError):
            channel = None
    ready = bool(channel and channel.guild.id == guild.id and item.get('opening_message_id'))
    if ready and item.get('ticket_type') == tickets.EVENT_REQUEST:
        ready = (channel.topic == tickets.marker(guild.id, item['id'])
                 and str(channel.category_id) == db.get_setting(f'managed_category:{guild.id}:support-tickets'))
    if ready:
        access = channel.permissions_for(interaction.user)
        ready = bool(access.view_channel and access.read_message_history)
    view = None
    if ready:
        view = discord.ui.View()
        label = ('Open Request' if created else 'Open Existing Request') if request else (
            'Open Ticket' if created else 'Open Existing Ticket')
        view.add_item(discord.ui.Button(label=label,
            url=f'https://discord.com/channels/{guild.id}/{channel.id}'))
        text = ('✅ Your private request has been created.' if created else
                'ℹ️ You already have an open request of this type.') if request else (
                '✅ Your private support chat is ready. Tell us what you need help with in the ticket.' if created else
                'ℹ️ You already have an open support ticket. Continue in your existing chat.')
    else:
        text = ('Your request is saved, but its chat is not confirmed ready. Please ask the GamerHQ team '
                'to check it. No replacement was created.')
    # Webhook.send expects a real View when the view argument is supplied.
    # An unresolved ticket must still receive its private, link-free response.
    kwargs = {'ephemeral': True, 'allowed_mentions': discord.AllowedMentions.none()}
    if view is not None:
        kwargs['view'] = view
    await interaction.followup.send(text, **kwargs)


class TicketModal(discord.ui.Modal, title='Create Support Ticket'):
    """Compatibility for previously opened forms; the public button no longer requires one."""
    subject = discord.ui.TextInput(label='Subject', max_length=100)
    description = discord.ui.TextInput(label='What do you need help with?', style=discord.TextStyle.paragraph, max_length=900)
    feature = discord.ui.TextInput(label='Feature (optional)', placeholder='Bot / LFG / Voice / Roles / Game Areas / Other', required=False, max_length=20)

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            item, created = await tickets.open_ticket(interaction.guild, interaction.user, str(self.subject), str(self.description), str(self.feature))
            await reply_opened_ticket(interaction, item, created)
        except Exception as error:
            await reply_error(interaction,error)

    async def on_error(self, interaction, error):
        await report_error(interaction,error,'ticket form')

class EventKindView(SafeView):
    """The first question of Create an Event; the answer opens the form (Discord allows five fields there)."""

    def __init__(self, source, *, bound_entry=False):
        super().__init__(timeout=300)
        self.source, self.bound_entry = source, bound_entry

    @staticmethod
    def text(member):
        from services import rank_perks
        limit = rank_perks.event_limit(member)
        head = '# 📅 Create an Event\nWhat kind of event is it? Then fill in the short form.\n\n'
        if limit:
            return head + (f'With your rank you can host **{limit}** event{"" if limit == 1 else "s"} at the same time. '
                           'Our event team confirms every event in a private ticket, then you host it.')
        return head + ('A private ticket opens and our event team sets it up with you. '
                       'From **Silver** you can host your own events.')

    @discord.ui.select(placeholder='What kind of event?', options=[
        discord.SelectOption(label=kind, value=kind, emoji=emoji) for kind, emoji in tickets.EVENT_KINDS.items()])
    async def kind(self, interaction, select):
        if interaction.user.id != self.source.user.id or interaction.guild_id != self.source.guild_id:
            return await interaction.response.send_message('This menu belongs to another member.', ephemeral=True)
        await interaction.response.send_modal(
            EventRequestModal(self.source, bound_entry=self.bound_entry, kind=select.values[0]))


async def open_event_form(interaction, *, bound_entry=False):
    """Streamers request their slot; everyone else first says what kind of event it is."""
    if tickets.streamer_member(interaction.guild, interaction.user):
        return await interaction.response.send_modal(EventRequestModal(interaction, bound_entry=bound_entry))
    await interaction.response.send_message(EventKindView.text(interaction.user), ephemeral=True,
                                            view=EventKindView(interaction, bound_entry=bound_entry))


class EventRequestModal(discord.ui.Modal, title='Create an Event'):
    game = discord.ui.TextInput(label='Game', max_length=70)
    event_title = discord.ui.TextInput(label='Event title', max_length=80)
    schedule = discord.ui.TextInput(label='Preferred day, time and timezone', placeholder='Friday, 8 PM, Europe/Berlin', max_length=100)
    rhythm = discord.ui.Label(
        text='How often?', description='Regular events build a group. Weekly is recommended.',
        component=discord.ui.Select(min_values=1, max_values=1, options=[
            discord.SelectOption(label=choice, value=choice, default=choice == 'Weekly')
            for choice in tickets.REPEAT_CHOICES]))
    description = discord.ui.TextInput(label='Event description', style=discord.TextStyle.paragraph, max_length=300)

    def __init__(self, source, *, bound_entry=True, kind=None):
        super().__init__(timeout=300)
        self.source = source
        self.guild_id = source.guild_id
        self.actor_id = source.user.id
        # False only for the private Create Event redirect, which is not a
        # Need Support board button and therefore has no board binding.
        self.bound_entry = bound_entry
        self.kind = kind
        if tickets.streamer_member(source.guild, source.user):
            self.title = 'Request a Streamer Slot'
            self.event_title.placeholder = 'Live with …'

    def repeat(self):
        values = getattr(self.rhythm.component, 'values', None) or ['Weekly']
        value = values[0]
        if value not in tickets.REPEAT_CHOICES:
            raise ValueError('Choose how often the event should happen.')
        return value

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            if interaction.guild_id != self.guild_id or interaction.user.id != self.actor_id:
                raise ValueError('This request form belongs to another member or server.')
            from services.ticket_entry_service import binding_problem
            if self.bound_entry and binding_problem(self.source, 'support', action='EVENT_REQUEST'):
                raise ValueError('Open the current Event Manager button to submit your request.')
            tickets.event_request_member(interaction.guild, interaction.user)
            from services.progression_member_ui import member_call, STATUS
            try:
                status = await member_call(interaction, STATUS)
                level = status['level']
                if type(level) is not int or level < 0:
                    level = None
            except Exception:
                # The level is shown to the team for context only; it never
                # grants or blocks a request or event creation.
                log.info('Event request level unavailable for guild=%s', interaction.guild_id)
                level = None
            from services import rank_perks
            hosted = (await rank_perks.hosted_events(interaction.client, interaction.user)
                      if rank_perks.event_limit(interaction.user) else 0)
            item, created = await tickets.open_event_request(
                interaction.guild, interaction.user, str(self.event_title), str(self.game),
                str(self.schedule), self.repeat(), str(self.description), level=level, kind=self.kind, hosted=hosted)
            await reply_opened_ticket(interaction, item, created, request=True)
        except Exception as error:
            await reply_error(interaction, error)

    async def on_error(self, interaction, error):
        await report_error(interaction, error, 'event request form')


class TeamApplicationModal(discord.ui.Modal):
    def __init__(self, guild_id, actor_id, kind, *, edit_draft=None, answers=None, board_version=None):
        label, question = tickets.TEAM_APPLICATIONS[kind]
        streamer = kind == 'STREAMER_APPLICATION'
        super().__init__(title='Join as a Streamer' if streamer else f'{label} Application', timeout=240)
        self.guild_id, self.actor_id, self.kind = guild_id, actor_id, kind
        self.edit_draft = edit_draft
        self.board_version = board_version
        self.motivation = discord.ui.TextInput(
            label='Why would you like to join GamerHQ?' if streamer else 'Why would you like to join the team?',
            style=discord.TextStyle.paragraph, max_length=250, default=answers[0] if answers else None,
            placeholder='Visible to authorized staff; no sensitive details.')
        form_label, hint = tickets.APPLICATION_FORM.get(kind, (question, None))
        self.contribution = discord.ui.TextInput(label=form_label, placeholder=hint,
            style=discord.TextStyle.paragraph, max_length=250, default=answers[1] if answers else None)
        self.add_item(self.motivation)
        self.add_item(self.contribution)

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            if (interaction.guild_id != self.guild_id or interaction.user.id != self.actor_id
                    or interaction.guild is None):
                raise ValueError('This application belongs to another member or server.')
            if self.edit_draft is not None:
                from services import team_recruitment_decisions as decisions
                synced = await decisions.edit(interaction.guild, interaction.user, self.edit_draft,
                                              str(self.motivation), str(self.contribution))
                await interaction.followup.send('Application updated.' if synced else
                    'Your answers are saved; private ticket delivery needs recovery.', ephemeral=True)
                return
            from services import team_recruitment_board as recruitment, managed_message_service as managed
            state = managed.load(recruitment.key(interaction.guild))
            if not state or self.board_version is None or state['version'] != self.board_version:
                raise ValueError('Applications board changed. Open the current Apply button again.')
            message = await managed.inspect(interaction.guild, state)
            recruitment.source_binding(interaction.guild, message, state['channel_id'], self.kind)
            item, created = await tickets.open_team_application(
                interaction.guild, interaction.user, self.kind, str(self.motivation), str(self.contribution))
            await reply_opened_ticket(interaction, item, created, request=True)
        except Exception as error:
            await reply_error(interaction, error)

    async def on_error(self, interaction, error):
        await report_error(interaction, error, 'team application')


class RecruitmentConfirm(SafeView):
    def __init__(self, guild_id, actor_id, kind, enabled, expected, role_draft=None):
        super().__init__(timeout=120)
        self.guild_id, self.actor_id, self.kind = guild_id, actor_id, kind
        self.enabled, self.expected = enabled, expected
        self.role_draft = role_draft
        self.used = False

    @discord.ui.button(label='Confirm recruitment settings', style=discord.ButtonStyle.primary)
    async def confirm(self, interaction, button):
        if (self.used or interaction.guild_id != self.guild_id
                or interaction.user.id != self.actor_id or interaction.guild is None):
            return await interaction.response.send_message(
                'This recruitment confirmation is no longer available. Run `/applications configure` again.',
                ephemeral=True)
        self.used = True
        self.stop()
        # Owner 2026-12-21: "nothing happens" after the click. Saving re-checks the
        # role and refreshes event request access, which can take a while; show it.
        await interaction.response.edit_message(
            content='⏳ Saving recruitment settings… this can take up to a minute.', view=None)
        try:
            if tickets.recruitment_enabled(interaction.guild, self.kind) != self.expected:
                raise ValueError('Recruitment settings changed. Open a fresh preview.')
            from services import team_recruitment_roles as roles
            if self.role_draft is not None:
                await roles.confirm_mapping(interaction.guild, interaction.user, self.role_draft,
                                            enabled=self.enabled, expected=self.expected,
                                            runtime=getattr(getattr(interaction, 'client', None), 'skill_runtime', None))
            else:
                tickets.set_recruitment(interaction.guild, interaction.user, self.kind,
                                        self.enabled, expected=self.expected, confirmed=True)
            label = tickets.TEAM_APPLICATIONS[self.kind][0]
            role = (f" Role linked: {discord.utils.escape_markdown(self.role_draft['label'])}."
                    if self.role_draft else '')
            await interaction.edit_original_response(
                content=f'✅ {label} recruitment saved: {"Open" if self.enabled else "Paused"}.{role}'
                        + (' Event request access refreshed; ticket history retained.'
                           if self.role_draft and self.kind == roles.EVENT else ' Existing tickets are unchanged.'))
        except Exception as error:
            try:
                await interaction.edit_original_response(
                    content='❌ Recruitment settings were not saved. Run `/applications configure` again.')
            except discord.HTTPException:
                pass
            await reply_error(interaction, error)

    @discord.ui.button(label='Cancel', style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if interaction.guild_id != self.guild_id or interaction.user.id != self.actor_id:
            return await interaction.response.send_message('This confirmation belongs to another session.',
                                                           ephemeral=True)
        self.used = True
        self.stop()
        await interaction.response.edit_message(content='Recruitment settings unchanged.', view=None)


class TeamDecisionConfirm(SafeView):
    def __init__(self, draft):
        super().__init__(timeout=120)
        self.draft = draft
        self.used = False

    @discord.ui.button(label='Confirm decision', style=discord.ButtonStyle.primary)
    async def confirm(self, interaction, button):
        from services import team_recruitment_decisions as decisions
        await interaction.response.defer(ephemeral=True)
        try:
            if self.used or interaction.guild_id != self.draft['guild_id'] or interaction.user.id != self.draft['actor_id']:
                raise ValueError('This decision confirmation belongs to another session or expired.')
            result = await decisions.confirm(interaction.guild, interaction.user, self.draft, confirmed=True)
            self.used = True
            self.stop()
            text = 'Application decision recorded. ' + decisions.LABELS[result['outcome']]
            if not result['synced']:
                text += ' Private ticket delivery needs recovery; do not repeat the decision.'
            await interaction.followup.send(text, ephemeral=True)
        except Exception as error:
            await reply_error(interaction, error)

    @discord.ui.button(label='Cancel', style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if interaction.guild_id != self.draft['guild_id'] or interaction.user.id != self.draft['actor_id']:
            return await interaction.response.send_message('This confirmation belongs to another session.', ephemeral=True)
        self.used = True
        self.stop()
        await interaction.response.edit_message(content='No decision was recorded.', view=None)


async def review_team_decision(interaction, ticket_id, outcome):
    from services import team_recruitment_decisions as decisions
    await interaction.response.defer(ephemeral=True)
    try:
        draft = await decisions.review(interaction.guild, interaction.user, ticket_id, outcome)
        await interaction.followup.send(
            f'Application #{ticket_id:04d} — review decision\n' +
            (f'Confirm assigning role <@&{draft["role"]["role_id"]}> to the applicant? The private ticket and history remain.'
             if outcome == 'ACCEPTED' else 'Record this final decision? The private ticket and its history remain.'),
            view=TeamDecisionConfirm(draft), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
    except Exception as error:
        await reply_error(interaction, error)


class TeamRecruitmentBoard(SafeView):
    def __init__(self):
        super().__init__(timeout=None)

    async def open(self, interaction, kind):
        from services import team_recruitment_board as recruitment
        try:
            state = recruitment.source_binding(interaction.guild, interaction.message, interaction.channel_id, kind)
            tickets.recruitment_applicant(interaction.guild, interaction.user, kind)
            await interaction.response.send_modal(
                TeamApplicationModal(interaction.guild_id, interaction.user.id, kind, board_version=state['version']))
        except (ValueError, PermissionError, tickets.ServerMessageError) as error:
            await interaction.response.send_message(f'⚠️ {error}', ephemeral=True)
        except Exception as error:
            await report_error(interaction, error, 'team application')

    @discord.ui.button(label='Apply as Moderator', style=discord.ButtonStyle.primary,
                       custom_id='gamerhq:recruitment:moderator', emoji='🛡️')
    async def moderator(self, interaction, button):
        await self.open(interaction, 'MODERATOR_APPLICATION')

    @discord.ui.button(label='Apply as Event Manager', style=discord.ButtonStyle.primary,
                       custom_id='gamerhq:recruitment:event-manager', emoji='🎮')
    async def event_manager(self, interaction, button):
        await self.open(interaction, 'EVENT_MANAGER_APPLICATION')

    @discord.ui.button(label='Apply as Commentator', style=discord.ButtonStyle.primary,
                       custom_id='gamerhq:recruitment:commentator', emoji='🎙️')
    async def commentator(self, interaction, button):
        await self.open(interaction, 'COMMENTATOR_APPLICATION')

    @discord.ui.button(label='Join as a Streamer', style=discord.ButtonStyle.primary,
                       custom_id='gamerhq:recruitment:streamer', emoji='🎥')
    async def streamer(self, interaction, button):
        # Owner 2026-12-31: no application any more, the channel link gives the role at once.
        from cogs.streamer_join import open_join
        from services import team_recruitment_board as recruitment
        try:
            recruitment.source_binding(interaction.guild, interaction.message, interaction.channel_id,
                                       'STREAMER_APPLICATION')
        except (ValueError, PermissionError, tickets.ServerMessageError) as error:
            return await interaction.response.send_message(f'⚠️ {error}', ephemeral=True)
        await open_join(interaction)


class TicketEntry(SafeView):
    def __init__(self, guild=None):
        super().__init__(timeout=None)
        # No guild is used only for the globally registered persistent callbacks.
        if guild is not None and tickets.event_request_role(guild) is None:
            self.remove_item(self.event_request)

    @discord.ui.button(label='Create Support Ticket', style=discord.ButtonStyle.primary, custom_id='gamerhq:tickets:create')
    async def create(self, interaction, button):
        from services.ticket_entry_service import binding_problem
        from cogs.ticket_entry_repair import reject
        await interaction.response.defer(ephemeral=True)
        try:
            problem = binding_problem(interaction, 'support')
            if problem:
                await reject(interaction, 'support', problem, deferred=True)
                return
            item, created = await tickets.open_support_chat(interaction.guild, interaction.user)
            await reply_opened_ticket(interaction, item, created)
        except Exception as error:
            await reply_error(interaction, error)

    @discord.ui.button(label='Create an Event', style=discord.ButtonStyle.secondary,
                       custom_id='gamerhq:tickets:event-request')
    async def event_request(self, interaction, button):
        from services.ticket_entry_service import binding_problem
        try:
            if binding_problem(interaction, 'support', action='EVENT_REQUEST'):
                raise ValueError('Open the current Event Manager button in Need Support.')
            tickets.event_request_member(interaction.guild, interaction.user)
            if tickets.event_request_role(interaction.guild) is None:
                raise ValueError('Event requests are unavailable until the owner configures the Event Manager role.')
            await open_event_form(interaction, bound_entry=True)
        except (ValueError, tickets.ServerMessageError) as error:
            await interaction.response.send_message(f'⚠️ {error}', ephemeral=True)


def bound_ticket(interaction):
    with db.connect() as conn:
        row=conn.execute('SELECT id FROM support_tickets WHERE guild_id=? AND channel_id=? AND opening_message_id=?',(interaction.guild_id,interaction.channel_id,interaction.message.id)).fetchone()
    if not row: raise ValueError('Open the current ticket message to use its controls.')
    return tickets.get(row['id'])

class CloseConfirmation(SafeView):
    def __init__(self, actor_id, ticket_id):
        super().__init__(timeout=120)
        self.actor_id,self.ticket_id,self.used=actor_id,ticket_id,False

    @discord.ui.button(label='Confirm Close',style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        if interaction.user.id!=self.actor_id or self.used:
            await interaction.followup.send('⚠️ This confirmation is no longer available.',ephemeral=True)
            return
        self.used=True
        try:
            await tickets.change(interaction.guild,interaction.user,self.ticket_id,'close')
            await interaction.followup.send('✅ Ticket closed. You can still read its history.',ephemeral=True)
            self.stop()
        except Exception as error:
            self.used=False
            await reply_error(interaction,error)

    @discord.ui.button(label='Cancel',style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if interaction.user.id!=self.actor_id:
            await interaction.response.send_message('⚠️ This confirmation belongs to another user.',ephemeral=True)
            return
        self.used=True
        self.stop()
        await interaction.response.edit_message(content='ℹ️ Ticket remains open.',view=None)

class TeamDeclineModal(discord.ui.Modal, title='Decline Application'):
    note = discord.ui.TextInput(label='Message to applicant', style=discord.TextStyle.paragraph,
                                max_length=180)

    def __init__(self, draft):
        super().__init__(timeout=120)
        self.draft = draft

    async def on_submit(self, interaction):
        from services import team_recruitment_decisions as decisions
        await interaction.response.defer(ephemeral=True)
        try:
            result = await decisions.confirm(interaction.guild, interaction.user, self.draft,
                                             confirmed=True, note=str(self.note))
            await interaction.followup.send(
                'Application declined. The ticket closes 24 hours after the message is delivered.' if result['synced'] else
                'Decline saved. Delivery needs recovery; the 24-hour timer has not been confirmed.',
                ephemeral=True)
        except Exception as error:
            await reply_error(interaction, error)


class TeamApplicationActions(SafeView):
    def __init__(self, *, status=None, decided=False):
        super().__init__(timeout=None)
        if status == 'CLOSED':
            self.clear_items()
        elif decided:
            self.clear_items()

    def application(self, interaction):
        item = bound_ticket(interaction)
        if item['ticket_type'] not in tickets.TEAM_APPLICATIONS:
            raise ValueError('Use the current application ticket.')
        return item

    @discord.ui.button(label='Edit Application', style=discord.ButtonStyle.secondary,
                       custom_id='gamerhq:recruitment:edit')
    async def edit_application(self, interaction, button):
        from services import team_recruitment_decisions as decisions
        try:
            item = self.application(interaction)
            draft = decisions.modal_preview(interaction.guild, interaction.user, item, interaction.message)
            await interaction.response.send_modal(TeamApplicationModal(
                interaction.guild_id, interaction.user.id, item['ticket_type'],
                edit_draft=draft, answers=tickets.application_answers(item)))
        except (ValueError, PermissionError, tickets.ServerMessageError) as error:
            await interaction.response.send_message(f'⚠️ {error}', ephemeral=True)
        except Exception as error:
            await report_error(interaction, error, 'application edit')

    @discord.ui.button(label='Accept', style=discord.ButtonStyle.success,
                       custom_id='gamerhq:recruitment:accept')
    async def accept(self, interaction, button):
        try:
            item = self.application(interaction)
        except ValueError as error:
            return await interaction.response.send_message(f'⚠️ {error}', ephemeral=True)
        await review_team_decision(interaction, item['id'], 'ACCEPTED')

    @discord.ui.button(label='Decline', style=discord.ButtonStyle.danger,
                       custom_id='gamerhq:recruitment:decline')
    async def decline(self, interaction, button):
        from services import team_recruitment_decisions as decisions
        try:
            item = self.application(interaction)
            draft = decisions.modal_preview(interaction.guild, interaction.user, item, interaction.message, outcome='DECLINED')
            await interaction.response.send_modal(TeamDeclineModal(draft))
        except (ValueError, PermissionError, tickets.ServerMessageError) as error:
            await interaction.response.send_message(f'⚠️ {error}', ephemeral=True)
        except Exception as error:
            await report_error(interaction, error, 'application decline')


class TicketActions(SafeView):
    def __init__(self, *, status=None, event_request=False, feature=False):
        super().__init__(timeout=None)
        if event_request:
            self.take.label = 'Claim Request'
            self.wait.label = 'Request Changes'
            self.close.label = 'Close Request'
        if status is not None and (feature or not event_request):
            # Rendered support tickets; the status-less registry view keeps
            # every persistent callback.
            self.remove_item(self.create_event)
        if status == 'CLOSED':
            self.clear_items()  # Old persistent callbacks still check the stored closed state.
        elif status is not None:
            self.wait.disabled = status != 'IN_PROGRESS'

    async def act(self,interaction,action):
        await interaction.response.defer(ephemeral=True)
        try:
            item=bound_ticket(interaction)
            tickets.authorize(interaction.guild,interaction.user,item,staff_only=action!='close',event_request_actions=True)
            if action=='close':
                if item['status']=='CLOSED': raise ValueError('This ticket is already closed.')
                label = 'event request' if item['ticket_type'] == tickets.EVENT_REQUEST else 'support ticket'
                await interaction.followup.send(f'Close this {label}? Its history will be kept.',view=CloseConfirmation(interaction.user.id,item['id']),ephemeral=True)
            else:
                updated=await tickets.change(interaction.guild,interaction.user,item['id'],action)
                await interaction.followup.send(f'✅ Ticket status: {updated["status"]}.',ephemeral=True)
        except Exception as error:
            await reply_error(interaction,error)

    @discord.ui.button(label='Take Ticket',style=discord.ButtonStyle.primary,custom_id='gamerhq:tickets:take')
    async def take(self,interaction,button): await self.act(interaction,'take')

    @discord.ui.button(label='Waiting for User',style=discord.ButtonStyle.secondary,custom_id='gamerhq:tickets:wait')
    async def wait(self,interaction,button): await self.act(interaction,'wait')

    @discord.ui.button(label='Close Ticket',style=discord.ButtonStyle.danger,custom_id='gamerhq:tickets:close')
    async def close(self,interaction,button): await self.act(interaction,'close')

    @discord.ui.button(label='Create Event', emoji='📅', style=discord.ButtonStyle.success,
                       custom_id='gamerhq:tickets:event-create')
    async def create_event(self, interaction, button):
        """Event team hand-off: open the event builder prefilled from the request."""
        await interaction.response.defer(ephemeral=True)
        try:
            item = bound_ticket(interaction)
            if not item or item['ticket_type'] != tickets.EVENT_REQUEST:
                raise ValueError('Create Event is only available in event requests.')
            if tickets.feature_request_data(item):
                raise ValueError('This request is about being featured, not about an event.')
            if item['status'] == 'CLOSED':
                raise ValueError('This request is closed.')
            tickets.authorize(interaction.guild, interaction.user, item, staff_only=True, event_request_actions=True)
            from cogs.event_manager import can_create_events, open_editor
            if not can_create_events(interaction.user):
                raise ValueError('Only administrators and Event Managers can create events.')
            data = tickets.event_request_data(item['description'])
            streamer = data.get('streamer') is True
            hosts = streamer or data.get('host') is True
            prefill = {'name': item['subject'], 'game': data['game'], 'description': data['description'],
                       'members': [item['creator_discord_id']], 'official': True}
            if data['rhythm'] == 'Weekly':
                prefill['weekdays'] = tickets.requested_weekdays(data['schedule'])
            prefill['request_id'] = item['id']
            if hosts:
                prefill['host'] = item['creator_discord_id']
                # A private slot would appear neither in #events nor in the streamer schedule.
                prefill['visibility'] = 'public'
            await open_editor(interaction, prefill=prefill)
            requested = discord.utils.escape_markdown(f"{data['schedule']} · {data['rhythm']}")
            await interaction.followup.send(
                f'**Requested:** {requested}\nPlease check day and time before you create the event. '
                + (f"<@{item['creator_discord_id']}> becomes the host as soon as you create it."
                   if hosts else 'Requester added as event member.'),
                ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        except Exception as error:
            await reply_error(interaction, error)

class SupportOffers(SafeView):
    """Persistent, canonical-board-bound routes into the existing ticket service."""
    def __init__(self, section=None):
        super().__init__(timeout=None)
        if section not in (None, 'household'):
            self.clear_items()

    async def request(self, interaction, kind):
        from services import support_service as support
        await interaction.response.defer(ephemeral=True)
        try:
            guild = interaction.guild
            section = {'ELECTRICITY_REQUEST': 'household'}.get(kind)
            if section is None:
                raise ValueError('Please use the current Electricity request button.')
            from services.ticket_entry_service import binding_problem
            from cogs.ticket_entry_repair import reject
            from services import electricity_offer
            problem = None if electricity_offer.is_current(interaction) else binding_problem(interaction, 'electricity')
            if problem:
                await reject(interaction, 'electricity', problem, deferred=True)
                return
            title,description=tickets.REQUEST_COPY[kind]
            item,created=await tickets.open_ticket(guild,interaction.user,title,description,ticket_type=kind)
            await reply_opened_ticket(interaction, item, created, request=True)
        except Exception as error:
            await reply_error(interaction,error)

    @discord.ui.button(label='⚡ Compare Electricity Tariffs', style=discord.ButtonStyle.primary,
                       custom_id='gamerhq:offers:electricity')
    async def electricity(self, interaction, button):
        await self.request(interaction, 'ELECTRICITY_REQUEST')


def _current_staff(guild, user):
    member = guild.get_member(user.id) if guild and user else None
    return member if member and tickets.staff(member) else None


def _overview_text(guild, rows, *, closed=False, page=0):
    counts = {
        'OPEN': sum(row['status'] == 'OPEN' for row in rows),
        'IN_PROGRESS': sum(row['status'] == 'IN_PROGRESS' for row in rows),
        'WAITING_FOR_USER': sum(row['status'] == 'WAITING_FOR_USER' for row in rows),
    }
    lines = ['# 🎫 Ticket Overview',
             'Staff only. Changes require explicit confirmation.', '']
    if closed:
        lines.append(f'Closed tickets: **{len(rows)}**')
    else:
        lines.append(f"Open / unassigned: **{counts['OPEN']}** · In progress: **{counts['IN_PROGRESS']}** · Waiting: **{counts['WAITING_FOR_USER']}**")
    if not rows:
        return '\n'.join(lines + ['', 'No closed tickets.' if closed else 'No active tickets.'])
    pages = (len(rows) + 24) // 25
    lines += ['', f'Page {page + 1} of {pages}. Select a ticket to review it.']
    return '\n'.join(lines)


def _ticket_detail(guild, row):
    type_label = tickets.TICKET_TYPES.get(row['ticket_type'], 'Support Ticket')
    assigned = discord.utils.escape_markdown(row['assigned_name']) if row['assigned_name'] else 'Unassigned'
    creator = discord.utils.escape_markdown(row['creator_name']) if row['creator_name'] else 'Left / unavailable'
    channel = f"<#{row['channel_id']}>" if row['channel_ready'] else 'Channel unavailable — staff review required'
    status = {
        'OPEN': 'Open',
        'IN_PROGRESS': 'In progress',
        'WAITING_FOR_USER': 'Waiting for user',
    }.get(row['status'], row['status'])
    return (
        f"# 🎫 Ticket #{row['id']:04d}\n"
        f"**Type:** {discord.utils.escape_markdown(type_label)}\n"
        f"**Status:** {status}\n"
        f"**Assigned to:** {assigned}\n"
        f"**Creator:** {creator}\n"
        f"**Opened:** <t:{row['created_at']}:f>\n"
        + (f"**Closed:** <t:{row['closed_at']}:f>\n" if row['closed_at'] else '')
        + f"**Channel:** {channel}\n\n"
        + ("View History opens the original private chat. Permanent deletion requires confirmation."
           if row['status'] == 'CLOSED' else
           "Use Close Ticket to review closure, or the private chat controls to take or wait.")
    )


class TicketOverviewSelect(discord.ui.Select):
    def __init__(self, rows):
        self.rows = {str(row['id']): row for row in rows[:25]}
        options = []
        for row in rows[:25]:
            assigned = row['assigned_name'] or 'Unassigned'
            status = {
                'OPEN': 'Open',
                'IN_PROGRESS': 'In progress',
                'WAITING_FOR_USER': 'Waiting',
            }.get(row['status'], row['status'])
            options.append(discord.SelectOption(
                label=f"Ticket #{row['id']:04d} · {status}"[:100],
                description=f"{assigned} · {tickets.TICKET_TYPES.get(row['ticket_type'], 'Support')}"[:100],
                value=str(row['id']),
            ))
        super().__init__(placeholder='Select ticket', min_values=1, max_values=1, options=options, row=0)

    async def callback(self, interaction):
        view = self.view
        if not await view.authorized(interaction):
            return
        item = tickets.get(int(self.values[0]))
        if (not item or item['guild_id'] != view.guild_id
                or (item['status'] == 'CLOSED') != view.closed):
            return await view.show(interaction)
        rows = tickets.closed_overview(interaction.guild) if view.closed else tickets.active_overview(interaction.guild)
        current = next((row for row in rows if row['id'] == item['id']), None)
        if current is None:
            return await view.show(interaction)
        detail_view = TicketOverviewDetailView(interaction.guild, interaction.user.id, current, page=view.page)
        await interaction.response.edit_message(
            content=_ticket_detail(interaction.guild, current),
            view=detail_view,
            allowed_mentions=discord.AllowedMentions.none(),
        )


class TicketOverviewView(SafeView):
    def __init__(self, guild, actor_id, *, closed=False, page=0):
        super().__init__(timeout=180)
        self.guild_id, self.actor_id = guild.id, actor_id
        self.closed = closed
        self.rows = tickets.closed_overview(guild) if closed else tickets.active_overview(guild)
        self.page = max(0, min(page, (len(self.rows) - 1) // 25))
        page_rows = self.rows[self.page * 25:(self.page + 1) * 25]
        if page_rows:
            self.add_item(TicketOverviewSelect(page_rows))
        self.switch.label = 'Active Tickets' if closed else 'Closed Tickets'
        self.previous.disabled = self.page == 0
        self.next_page.disabled = (self.page + 1) * 25 >= len(self.rows)

    def content(self, guild):
        return _overview_text(guild, self.rows, closed=self.closed, page=self.page)

    async def authorized(self, interaction):
        if not interaction.guild or interaction.guild.id != self.guild_id or interaction.user.id != self.actor_id:
            await interaction.response.send_message('This staff view belongs to another session.', ephemeral=True)
            return False
        if _current_staff(interaction.guild, interaction.user) is None:
            await interaction.response.send_message('Staff access is no longer available.', ephemeral=True)
            return False
        return True

    async def show(self, interaction, *, closed=None, page=None):
        if not await self.authorized(interaction):
            return
        view = TicketOverviewView(interaction.guild, interaction.user.id,
                                  closed=self.closed if closed is None else closed,
                                  page=self.page if page is None else page)
        await interaction.response.edit_message(content=view.content(interaction.guild), view=view,
                                                allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label='Refresh', style=discord.ButtonStyle.secondary, row=1)
    async def refresh(self, interaction, button):
        await self.show(interaction)

    @discord.ui.button(label='Closed Tickets', style=discord.ButtonStyle.primary, row=1)
    async def switch(self, interaction, button):
        await self.show(interaction, closed=not self.closed, page=0)

    @discord.ui.button(label='Previous', style=discord.ButtonStyle.secondary, row=1)
    async def previous(self, interaction, button):
        await self.show(interaction, page=self.page - 1)

    @discord.ui.button(label='Next', style=discord.ButtonStyle.secondary, row=1)
    async def next_page(self, interaction, button):
        await self.show(interaction, page=self.page + 1)

    @discord.ui.button(label='Close', style=discord.ButtonStyle.secondary, row=1)
    async def close(self, interaction, button):
        if not await self.authorized(interaction):
            return
        await interaction.response.edit_message(content='Ticket overview closed.', view=None)
        self.stop()


class TicketOverviewDetailView(SafeView):
    authorized = TicketOverviewView.authorized

    def __init__(self, guild, actor_id, row, *, page=0):
        super().__init__(timeout=180)
        self.guild_id, self.actor_id = guild.id, actor_id
        self.ticket_id = row['id']
        self.closed, self.page = row['status'] == 'CLOSED', page
        if self.closed:
            if row['channel_ready']:
                self.add_item(discord.ui.Button(label='View History',
                    url=f"https://discord.com/channels/{guild.id}/{row['channel_id']}"))
            delete = discord.ui.Button(label='Permanently Delete Ticket', style=discord.ButtonStyle.danger)
            delete.callback = self.review_delete
            self.add_item(delete)
            return
        if not row['channel_ready'] and actor_id == guild.owner_id:
            button = discord.ui.Button(label='Review Recovery', style=discord.ButtonStyle.primary)
            button.callback = self.review_recovery
            self.add_item(button)
        close = discord.ui.Button(label='Close Ticket', style=discord.ButtonStyle.danger)
        close.callback = self.review_close
        self.add_item(close)
        if row['channel_ready']:
            self.add_item(discord.ui.Button(
                label='Open Ticket',
                url=f"https://discord.com/channels/{guild.id}/{row['channel_id']}",
            ))

    async def review_delete(self, interaction):
        if not await self.authorized(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            reviewed = await tickets.review_delete(interaction.guild, interaction.user, self.ticket_id)
        except (discord.HTTPException, TimeoutError):
            return await interaction.followup.send('Could not verify ticket inventory. No changes made.', ephemeral=True)
        except (ValueError, tickets.ServerMessageError) as error:
            return await reply_error(interaction, error)
        await interaction.edit_original_response(
            content=f"# Permanently delete ticket #{self.ticket_id:04d}?\n"
                    "This removes the private Discord chat and saved ticket record. The conversation cannot be restored by GamerHQ. "
                    "Operational audit metadata and existing backups may remain. Nothing changes until you confirm.",
            view=TicketDeleteConfirmView(interaction.guild, interaction.user.id, reviewed),
            allowed_mentions=discord.AllowedMentions.none())

    async def review_close(self, interaction):
        if not await self.authorized(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            reviewed = await tickets.review_staff_close(interaction.guild, interaction.user, self.ticket_id)
        except (discord.HTTPException, TimeoutError):
            return await interaction.followup.send('Could not verify ticket inventory. No changes made.', ephemeral=True)
        except (ValueError, tickets.ServerMessageError) as error:
            return await reply_error(interaction, error)
        detail = ('Close the verified private chat and retain its history.'
                  if reviewed['mode'] == 'close-chat' else
                  'No matching chat found. Close the saved request without creating or deleting a channel.')
        await interaction.edit_original_response(
            content=f"# Close ticket #{self.ticket_id:04d}?\n{detail}\nTicket history and recovery evidence are retained.",
            view=TicketStaffCloseConfirmView(interaction.guild, interaction.user.id, reviewed),
            allowed_mentions=discord.AllowedMentions.none())

    async def review_recovery(self, interaction):
        if not await self.authorized(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            reviewed = await tickets.review_recovery(interaction.guild, interaction.user, self.ticket_id)
        except (discord.HTTPException, TimeoutError):
            return await interaction.followup.send('Could not verify recovery inventory. No changes made.', ephemeral=True)
        except (ValueError, tickets.ServerMessageError) as error:
            return await reply_error(interaction, error)
        operation = ('Create one private channel for the existing reservation' if reviewed['mode'] == 'create'
                     else 'Reuse the verified private channel and restore its opening message')
        await interaction.edit_original_response(
            content=f"# Review ticket #{self.ticket_id:04d} recovery\n{operation}.\nTicket identity and history are retained. Deleted Discord messages cannot be restored. Nothing changes until you confirm.",
            view=TicketRecoveryConfirmView(interaction.guild, interaction.user.id, reviewed),
            allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label='Back to Overview', style=discord.ButtonStyle.secondary)
    async def back(self, interaction, button):
        if not await self.authorized(interaction):
            return
        view = TicketOverviewView(interaction.guild, interaction.user.id, closed=self.closed, page=self.page)
        await interaction.response.edit_message(content=view.content(interaction.guild), view=view,
                                                allowed_mentions=discord.AllowedMentions.none())


class TicketDeleteConfirmView(SafeView):
    def __init__(self, guild, actor_id, reviewed):
        super().__init__(timeout=120)
        self.guild_id, self.actor_id, self.reviewed = guild.id, actor_id, reviewed
        self.used = False

    authorized = TicketOverviewView.authorized

    @discord.ui.button(label='Confirm Permanent Delete', style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        if not await self.authorized(interaction):
            return
        if self.used:
            return await interaction.response.send_message('Review this ticket again.', ephemeral=True)
        self.used = True
        await interaction.response.defer(ephemeral=True)
        try:
            ticket_id = await tickets.confirm_delete(interaction.guild, interaction.user, self.reviewed)
        except (discord.HTTPException, TimeoutError):
            await interaction.followup.send('Deletion outcome unconfirmed. Reopen the closed overview and review before retrying.', ephemeral=True)
            return
        except (ValueError, tickets.ServerMessageError) as error:
            return await reply_error(interaction, error)
        view = TicketOverviewView(interaction.guild, interaction.user.id, closed=True)
        await interaction.edit_original_response(
            content=f'Ticket #{ticket_id:04d} permanently deleted.\n\n' + view.content(interaction.guild),
            view=view, allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label='Cancel', style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if not await self.authorized(interaction):
            return
        if self.used:
            return await interaction.response.send_message('Review this ticket again.', ephemeral=True)
        self.used = True
        view = TicketOverviewView(interaction.guild, interaction.user.id, closed=True)
        await interaction.response.edit_message(content=view.content(interaction.guild), view=view,
                                                allowed_mentions=discord.AllowedMentions.none())
        self.stop()


class TicketStaffCloseConfirmView(SafeView):
    def __init__(self, guild, actor_id, reviewed):
        super().__init__(timeout=180)
        self.guild_id, self.actor_id, self.reviewed = guild.id, actor_id, reviewed

    async def authorized(self, interaction):
        if (interaction.guild is None or interaction.guild.id != self.guild_id
                or interaction.user.id != self.actor_id
                or _current_staff(interaction.guild, interaction.user) is None):
            await interaction.response.send_message('Current staff access is required.', ephemeral=True)
            return False
        return True

    @discord.ui.button(label='Confirm Close', style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        if not await self.authorized(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            item, synced = await tickets.confirm_staff_close(interaction.guild, interaction.user, self.reviewed)
        except (discord.HTTPException, TimeoutError):
            return await interaction.followup.send('Closure could not be verified. Refresh the overview before retrying.', ephemeral=True)
        except (ValueError, tickets.ServerMessageError) as error:
            return await reply_error(interaction, error)
        result = f"Ticket #{item['id']:04d} closed."
        if not synced:
            result += " Chat synchronization needs staff review."
        rows = tickets.active_overview(interaction.guild)
        await interaction.edit_original_response(content=result + '\n\n' + _overview_text(interaction.guild, rows),
            view=TicketOverviewView(interaction.guild, interaction.user.id),
            allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label='Cancel', style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if not await self.authorized(interaction):
            return
        rows = tickets.active_overview(interaction.guild)
        await interaction.response.edit_message(content='Closure cancelled.\n\n' + _overview_text(interaction.guild, rows),
            view=TicketOverviewView(interaction.guild, interaction.user.id))
        self.stop()


class TicketRecoveryConfirmView(SafeView):
    def __init__(self, guild, actor_id, reviewed):
        super().__init__(timeout=180)
        self.guild_id, self.actor_id, self.reviewed = guild.id, actor_id, reviewed

    async def authorized(self, interaction):
        if (interaction.guild is None or interaction.guild.id != self.guild_id or
                interaction.user.id != self.actor_id or interaction.user.id != interaction.guild.owner_id or
                _current_staff(interaction.guild, interaction.user) is None):
            await interaction.response.send_message('Only this server owner can confirm recovery.', ephemeral=True)
            return False
        return True

    @discord.ui.button(label='Confirm Recovery', style=discord.ButtonStyle.primary)
    async def confirm(self, interaction, button):
        if not await self.authorized(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            item = await tickets.confirm_recovery(interaction.guild, interaction.user, self.reviewed)
        except discord.Forbidden as error:
            log.warning('Ticket recovery forbidden guild=%s ticket=%s status=%s code=%s',
                        interaction.guild.id, self.reviewed['ticket_id'], error.status, error.code)
            return await interaction.followup.send('Discord denied ticket recovery. Review the Host role and private ticket permissions before another owner review.', ephemeral=True)
        except (discord.HTTPException, TimeoutError) as error:
            log.warning('Ticket recovery outcome unconfirmed guild=%s ticket=%s error=%s',
                        interaction.guild.id, self.reviewed['ticket_id'], type(error).__name__)
            return await interaction.followup.send('Recovery could not be confirmed. Review the saved ticket before retrying.', ephemeral=True)
        except (ValueError, tickets.ServerMessageError) as error:
            return await reply_error(interaction, error)
        rows = tickets.active_overview(interaction.guild)
        await interaction.edit_original_response(
            content=f"✅ Ticket #{item['id']:04d} recovered.\n\n" + _overview_text(interaction.guild, rows),
            view=TicketOverviewView(interaction.guild, interaction.user.id),
            allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    @discord.ui.button(label='Cancel', style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if not await self.authorized(interaction):
            return
        await interaction.response.edit_message(content='Recovery cancelled. No changes made.',
            view=TicketOverviewView(interaction.guild, interaction.user.id))
        self.stop()


# What each team role may do, shown before the owner links a role.
ROLE_SCOPE = {
    'MODERATOR_APPLICATION': ('\n**Moderator:** counts as Staff and handles support tickets. '
                              'The role needs Manage Messages and no Administrator.'),
    'EVENT_MANAGER_APPLICATION': ('\n**Event Manager:** creates events and manages all events and event requests. '
                                  'Not Staff: no Staff, Mod or support channels. The role itself needs no permissions. '
                                  'If an Event Manager still sees Staff channels, another role of theirs grants it.'),
    'COMMENTATOR_APPLICATION': '\n**Commentator:** not Staff. No Staff, Mod or support channels.',
    'STREAMER_APPLICATION': ('\n**Streamer:** not Staff. Sees the streamer area and hosts assigned events.'),
}


class Tickets(commands.Cog):
    ticket_tools = app_commands.Group(name='tickets', description='Support ticket tools for GamerHQ staff.')
    applications = app_commands.Group(name='applications', description='Owner setup for community team recruitment.',
                                      default_permissions=discord.Permissions(administrator=True))

    def __init__(self,bot): self.bot=bot

    @applications.command(name='configure', description='Owner: review opening or pausing team recruitment.')
    @app_commands.choices(position=[app_commands.Choice(name='Moderator', value='MODERATOR_APPLICATION'),
                                    app_commands.Choice(name='Event Manager', value='EVENT_MANAGER_APPLICATION'),
                                    app_commands.Choice(name='Commentator', value='COMMENTATOR_APPLICATION'),
                                    app_commands.Choice(name='Streamer', value='STREAMER_APPLICATION')])
    async def configure_recruitment(self, interaction: discord.Interaction, position: str, enabled: bool,
                                    role: discord.Role | None = None):
        from services import team_recruitment_roles as roles
        await interaction.response.defer(ephemeral=True)
        try:
            tickets.recruitment_owner(interaction.guild, interaction.user)
            expected = tickets.recruitment_enabled(interaction.guild, position)
            label = tickets.TEAM_APPLICATIONS[position][0]
            role_draft = await roles.preview_mapping(
                interaction.guild, interaction.user, position, role.id,
                runtime=getattr(getattr(interaction, 'client', None), 'skill_runtime', None)) if role else None
            if enabled and not role_draft and not roles.mapping(interaction.guild, position):
                raise ValueError('Select the dedicated team role before opening recruitment.')
            role_label = discord.utils.escape_markdown(role_draft['label']) if role_draft else 'Keep current mapping'
            await interaction.followup.send(
                f'{label} recruitment: {"Open" if expected else "Paused"} → '
                f'{"Open" if enabled else "Paused"}.\nRole: {role_label}.\n'
                + ROLE_SCOPE.get(position, '')
                + '\nConfirming only links this role to the position. Nobody receives a role now; '
                'the role is given when you accept an application.'
                + ('\nChanging the Event Manager role first revokes the previous role’s request access. Ticket history is retained.'
                   if position == roles.EVENT and role_draft else ''),
                view=RecruitmentConfirm(interaction.guild_id, interaction.user.id, position, enabled, expected, role_draft),
                ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        except Exception as error:
            await reply_error(interaction, error)

    @applications.command(name='website', description='Owner: accept website applications from people who are not on the server.')
    @app_commands.describe(enabled='Accept these applications', keep_days='Delete each application after this many days')
    async def configure_website(self, interaction: discord.Interaction, enabled: bool,
                                keep_days: app_commands.Range[int, 1, 184]):
        from cogs.website_applications import show_switch
        await show_switch(interaction, enabled, keep_days)

    @ticket_tools.command(name='overview', description='Review active and closed support tickets.')
    async def overview(self, interaction: discord.Interaction):
        member = _current_staff(interaction.guild, interaction.user)
        if member is None:
            return await interaction.response.send_message('Staff only.', ephemeral=True)
        rows = tickets.active_overview(interaction.guild)
        await interaction.response.send_message(
            _overview_text(interaction.guild, rows),
            view=TicketOverviewView(interaction.guild, interaction.user.id),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    async def cog_load(self):
        add_shared_entry_view(self.bot, TicketEntry())
        add_shared_entry_view(self.bot, TicketActions())
        add_shared_entry_view(self.bot, SupportOffers())
        add_shared_entry_view(self.bot, TeamRecruitmentBoard())
        add_shared_entry_view(self.bot, TeamApplicationActions())

    def cog_unload(self):
        self.application_closures.cancel()

    @tasks.loop(seconds=60)
    @tenant_cycle
    async def application_closures(self):
        from services import team_recruitment_decisions as decisions
        binding = tenants.current()
        for guild in self.bot.guilds:
            if binding is not None and binding.guild_id != guild.id:
                continue
            try:
                await decisions.close_due(guild)
            except Exception:
                log.exception('Application closure needs review guild=%s', guild.id)

    async def reconcile(self,guild,member_id=None):
        try:
            await tickets.recover(guild,member_id)
        except Exception:
            log.exception('Ticket recovery needs review guild=%s',guild.id)
        if member_id is None:
            # A private ticket failure must not prevent healthy public entries
            # from refreshing. Each phase has independent errors and no setup.
            from services.support_service import refresh_electricity_entry
            for kind, refresh in [('support', tickets.refresh_entry), ('electricity', refresh_electricity_entry)]:
                try:
                    await refresh(guild)
                except Exception:
                    log.exception('Ticket entry refresh needs review guild=%s kind=%s',guild.id,kind)

    @commands.Cog.listener()
    async def on_ready(self):
        for guild in self.bot.guilds: await self.reconcile(guild)
        if not self.application_closures.is_running():
            self.application_closures.start()

    @commands.Cog.listener()
    async def on_member_remove(self,member): await self.reconcile(member.guild,member.id)

    @commands.Cog.listener()
    async def on_member_update(self,before,after):
        if before.roles!=after.roles: await self.reconcile(after.guild,after.id)

    @commands.Cog.listener()
    async def on_guild_role_update(self,before,after):
        if before.permissions != after.permissions or before.position != after.position:
            await self.reconcile(after.guild)

    @commands.Cog.listener()
    async def on_guild_role_delete(self,role): await self.reconcile(role.guild)

    @commands.Cog.listener()
    async def on_member_join(self,member): await self.reconcile(member.guild,member.id)

async def setup(bot): await bot.add_cog(Tickets(bot))
