"""Normal game administration and persistent private candidate decisions."""
import discord
import config
from database import db
from services.response_service import SafeView, check_admin
from services import game_channel_service as service
from cogs.server_management import Menu


class ConfirmChannel(Menu):
    def __init__(self, guild, actor_id, plan):
        super().__init__(guild, actor_id)
        self.plan, self.used = plan, False
        self.override = plan['count'] >= config.GAME_CHANNEL_SOFT_LIMIT
        self.action('Confirm Removal' if plan['action'] == 'remove' else 'Create Anyway' if self.override else 'Confirm Changes', self.confirm)
        self.action('Cancel', self.cancel)

    async def confirm(self, interaction):
        if not await self.interaction_check(interaction): return
        if self.used:
            return await interaction.response.send_message('Already submitted. Reopen Games to review the result.', ephemeral=True)
        self.used = True
        await interaction.response.defer(ephemeral=True)
        try:
            await service.apply(self.guild, interaction.user, self.plan, override=self.override)
            text = '✅ Game channel updated. Game roles and selection are preserved.'
        except (ValueError, discord.HTTPException) as exc:
            text = str(exc) if isinstance(exc, ValueError) else 'Discord could not confirm this operation. Review the stored channel before retrying.'
        await interaction.edit_original_response(content=text, view=None)

    async def cancel(self, interaction):
        await interaction.response.edit_message(content='Cancelled. Nothing was changed.', view=None)


async def review(interaction, game_id, action):
    if not await check_admin(interaction): return
    try:
        plan = service.preview(interaction.guild, interaction.user, game_id, action)
    except ValueError as exc:
        return await interaction.response.send_message(str(exc), ephemeral=True)
    await interaction.response.send_message(service.description(plan),
        view=ConfirmChannel(interaction.guild, interaction.user.id, plan), ephemeral=True)


class CandidateView(SafeView):
    def __init__(self, game_id):
        super().__init__(timeout=None)
        self.game_id = game_id
        for label, action in [('Create Channel', 'create'), ('Ignore', 'ignore')]:
            button = discord.ui.Button(label=label, custom_id=f'gamerhq:game_candidate:{game_id}:{action}')
            async def callback(interaction, action=action):
                if not await check_admin(interaction): return
                if action == 'create':
                    return await review(interaction, self.game_id, action)
                service.ignore(interaction.guild, interaction.user, self.game_id)
                await interaction.response.send_message('Candidate ignored. It will not be posted again automatically.', ephemeral=True)
            button.callback = callback
            self.add_item(button)


class DefaultGameRolesConfirm(Menu):
    def __init__(self, guild, actor_id, draft):
        super().__init__(guild, actor_id)
        self.draft = draft
        self.action('Confirm Initialize Games', self.confirm)
        self.action('Cancel', self.cancel)

    async def confirm(self, interaction):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        from services import game_visibility_service as visibility
        try:
            results = await visibility.apply_default_roles(self.guild, interaction.user, self.draft)
            count = sum(row['ok'] for row in results)
            notice = f'Initialized {count}/{len(self.draft["plans"])} reviewed default games. No text channels created.'
            if count != len(self.draft['plans']) or self.draft['blocked']:
                notice += ' Remaining or blocked games need a fresh review.'
        except (ValueError, discord.HTTPException, TimeoutError) as exc:
            notice = str(exc) if isinstance(exc, ValueError) else 'Could not verify game initialization. Open a fresh review.'
        view = GamesMenu(self.guild, self.admin_id)
        await interaction.edit_original_response(content=notice + '\n\n' + view.text(), view=view,
            allowed_mentions=discord.AllowedMentions.none())

    async def cancel(self, interaction):
        if not await self.interaction_check(interaction):
            return
        view = GamesMenu(self.guild, self.admin_id)
        await interaction.response.edit_message(content='Cancelled. No changes made.\n\n' + view.text(), view=view)


async def open_default_roles(interaction):
    if not await check_admin(interaction):
        return
    await interaction.response.defer(ephemeral=True)
    from services import game_visibility_service as visibility
    try:
        draft = await visibility.preview_default_roles(interaction.guild, interaction.user)
    except (ValueError, discord.HTTPException, TimeoutError) as exc:
        return await interaction.edit_original_response(content=str(exc) if isinstance(exc, ValueError)
            else 'Could not verify the game role inventory. No changes made.', view=None)
    view = DefaultGameRolesConfirm(interaction.guild, interaction.user.id, draft) if draft['plans'] else None
    await interaction.edit_original_response(content=visibility.default_roles_description(draft), view=view,
        allowed_mentions=discord.AllowedMentions.none())


async def open_missing_chats(interaction):
    if not await check_admin(interaction):
        return
    await interaction.response.defer(ephemeral=True)
    from services import game_visibility_service as visibility
    try:
        draft = await visibility.preview_missing_chats(interaction.guild, interaction.user)
    except (ValueError, discord.HTTPException, TimeoutError) as exc:
        notice = str(exc) if isinstance(exc, ValueError) else 'Could not verify Games inventory. Nothing changed.'
        return await interaction.edit_original_response(content=notice, view=None)
    view = MissingChatsConfirm(interaction.guild, interaction.user.id, draft)
    await interaction.edit_original_response(content=view.text(), view=view, allowed_mentions=discord.AllowedMentions.none())


class MissingChatsConfirm(Menu):
    def __init__(self, guild, actor_id, draft):
        super().__init__(guild, actor_id)
        self.draft = draft
        if draft['plans']:
            self.action('Confirm Create Anyway' if draft['override'] else 'Confirm Create Chats', self.confirm)
        self.action('Back to Games', self.cancel)

    def text(self):
        d = self.draft
        lines = ['# Initialize Missing Game Chats',
                 f"Selectable games with mapped chats: {d['ready']}",
                 f"New role-gated chats in this batch: {len(d['plans'])}",
                 'Existing channels, roles and messages are not removed or recreated.']
        if d['plans']:
            plan = d['plans'][0]
            lines.append('Destination: ' + discord.utils.escape_markdown(plan['parent_name']))
            if plan['category_action'] == 'create':
                lines.append('Create one new managed Games category.')
            lines.extend('• ' + discord.utils.escape_markdown(p['game']['name'])[:65] for p in d['plans'])
        if d['override']:
            lines.append('This batch exceeds the configured soft limit; explicit Create Anyway approval is required.')
        if d['blocked']:
            lines.append(f"{len(d['blocked'])} games need individual review.")
            lines.extend('• ' + discord.utils.escape_markdown(row['name'])[:50] + ': ' + row['reason'][:100]
                         for row in d['blocked'][:3])
        return '\n'.join(lines)[:1950]

    async def confirm(self, interaction):
        if not await self.interaction_check(interaction):
            return
        if self.draft['used']:
            return await interaction.response.send_message('This review was already used.', ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        from services import game_visibility_service as visibility
        total = len(self.draft['plans'])

        async def progress(done, _):
            # About ten seconds per chat: without a sign of life the review looks stuck.
            if done % 5 == 0 and done < total:
                await interaction.edit_original_response(
                    content=f'Creating game chats: {done}/{total} done. This takes a few minutes.', view=None)
        try:
            await interaction.edit_original_response(
                content=f'Creating game chats: 0/{total} done. This takes a few minutes.', view=None)
            results = await visibility.apply_missing_chats(self.guild, interaction.user, self.draft, progress=progress)
            count = sum(row['ok'] for row in results)
            notice = f"Verified {count}/{len(self.draft['plans'])} reviewed game chats."
            if count != len(self.draft['plans']):
                failed = next(row for row in results if not row['ok'])
                notice += '\nFirst unresolved: ' + discord.utils.escape_markdown(failed['name']) + ' — ' + failed['reason']
            notice += '\nOpen Initialize Missing Chats again for the next batch.'
        except (ValueError, discord.HTTPException, TimeoutError) as exc:
            notice = str(exc) if isinstance(exc, ValueError) else 'Could not confirm this batch. Reopen a fresh review.'
        self.stop()
        view = GamesMenu(self.guild, self.admin_id)
        await interaction.edit_original_response(content=(notice + '\n\n' + view.text())[:1950], view=view,
                                                 allowed_mentions=discord.AllowedMentions.none())

    async def cancel(self, interaction):
        if not await self.interaction_check(interaction):
            return
        self.draft['used'] = True
        self.stop()
        view = GamesMenu(self.guild, self.admin_id)
        await interaction.response.edit_message(content=view.text(), view=view)


class GamesMenu(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        self.action('Manage Visible Games', self.visible_selector)
        if actor_id == guild.owner_id:
            self.action('Initialize Default Games', self.initialize_defaults)
        self.action('Set up Games Channels', self.visible_setup)
        if actor_id == guild.owner_id:
            self.action('Initialize Missing Chats', self.missing_chats)
            self.action('Review Compact Catalog', self.compact_catalog)
            self.action('Compact Games Layout', self.compact_layout)
            self.action('Split Games by Letter', self.split_layout)
            self.action('Group Game Franchises', self.group_franchises)
        self.action('Game System Migration', self.migration)
        for label, mode in [('Game Library', 'library'), ('Game Channels', 'channels'),
                            ('Channel Candidates', 'candidates'), ('Create Game Channel', 'create'),
                            ('Migrate Legacy Game Chats', 'legacy'), ('Remove Game Channel', 'remove')]:
            async def open_list(interaction, mode=mode):
                view = GamesList(self.guild, self.admin_id, mode)
                await interaction.response.edit_message(content=view.text(), view=view)
            self.action(label, open_list)
        self.action('Suggested Games', self.suggestions)
        self.action('Back', self.back)

    def text(self):
        games = db.get_all_games()
        return ('# 🎮 Game Management\n'
                f'Selectable Games: {sum(bool(g["active"] and g["selectable"]) for g in games)}/{config.GAME_SELECTABLE_LIMIT}\n'
                f'Games with Channels: {sum(bool(g.get("channel_id")) for g in games)}\n'
                f'Channel Candidates: {sum(c["status"] == "PENDING" for c in service.candidates(self.guild))}\n'
                f'Missing chats for selectable games: {sum(bool(g["active"] and g["selectable"] and not g.get("channel_id")) for g in games)}\n'
                'Initialize Default Games sets up roles. Initialize Missing Chats reviews role-gated chats in the primary Games category. Existing overflow is preserved for review; hide games first if above the selection limit. Nothing is deleted.')

    async def visible_selector(self, interaction):
        from cogs.game_visibility_selector import open_selector
        await open_selector(interaction)

    async def initialize_defaults(self, interaction):
        await open_default_roles(interaction)

    async def visible_setup(self, interaction):
        await open_visible_setup(interaction)

    async def missing_chats(self, interaction):
        if await self.interaction_check(interaction):
            await open_missing_chats(interaction)

    async def compact_catalog(self, interaction):
        if not await self.interaction_check(interaction) or interaction.user.id != self.guild.owner_id:
            return
        await interaction.response.defer(ephemeral=True)
        from services import game_visibility_service as visibility, game_readiness_service as readiness
        from cogs.game_visibility_selector import AdminGameSelection, BatchReview
        try:
            report = await readiness.inventory(interaction.guild, interaction.user)
            if report['error']:
                raise ValueError(report['error'])
            requested = visibility.compact_selection_requests(self.guild, report['games'])
            if not requested:
                return await interaction.edit_original_response(content='The game list already follows PatchBot: nothing to show or hide. Review custom games individually if above the limit.', view=self)
            draft = await visibility.preview_batch(interaction.guild, interaction.user, requested,
                expected_games={g['id']: g for g in report['games']})
            draft['owner_only'] = True
            session = AdminGameSelection(self.guild, self.admin_id, report['games'],
                states=report['states'], checked_at=report['checked_at'])
            session.pending = requested.copy()
            session.draft_games = {g['id']: g for g in report['games'] if g['id'] in requested}
            session.phase = 'review'
            panel = BatchReview(session, draft)
            await interaction.edit_original_response(content=panel.content(), view=panel,
                allowed_mentions=discord.AllowedMentions.none())
        except (ValueError, discord.HTTPException, TimeoutError) as exc:
            await interaction.edit_original_response(content=str(exc) if isinstance(exc, ValueError)
                else 'Could not verify the compact catalog. Nothing changed.', view=None)

    async def compact_layout(self, interaction):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        from services import game_visibility_service as visibility
        try:
            draft = await visibility.preview_compact_layout(interaction.guild, interaction.user)
        except (ValueError, discord.HTTPException, TimeoutError) as exc:
            return await interaction.edit_original_response(content=str(exc) if isinstance(exc, ValueError)
                else 'Could not verify the current layout. No changes made.', view=None)
        view = CompactLayoutConfirm(self.guild, self.admin_id, draft)
        await interaction.edit_original_response(content=view.text(), view=view,
            allowed_mentions=discord.AllowedMentions.none())

    async def split_layout(self, interaction):
        if not await self.interaction_check(interaction) or interaction.user.id != self.guild.owner_id:
            return
        await interaction.response.defer(ephemeral=True)
        from services import game_visibility_service as visibility
        try:
            draft = await visibility.preview_split_layout(interaction.guild, interaction.user)
        except (ValueError, discord.HTTPException, TimeoutError) as exc:
            return await interaction.edit_original_response(content=str(exc) if isinstance(exc, ValueError)
                else 'Could not verify the current layout. No changes made.', view=None)
        view = SplitLayoutConfirm(self.guild, self.admin_id, draft)
        await interaction.edit_original_response(content=view.text(), view=view,
            allowed_mentions=discord.AllowedMentions.none())

    async def group_franchises(self, interaction):
        if not await self.interaction_check(interaction) or interaction.user.id != self.guild.owner_id:
            return
        view = FranchiseChoices(self.guild, self.admin_id)
        await interaction.response.edit_message(content=view.text(), view=view)

    async def migration(self, interaction):
        from services import game_system_migration as migration
        try:
            draft = migration.preview(self.guild, interaction.user)
        except ValueError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)
        await interaction.response.send_message(
            migration.render(draft),
            view=GameMigrationConfirm(self.guild, self.admin_id, draft),
            ephemeral=True,
        )

    async def suggestions(self, interaction):
        await interaction.response.send_message('Review game suggestions in the existing staff suggestion inbox. Approve a game using `/game-admin create`, or enable an existing game with `/game-admin set-visible`. Show Game reviews its game role and shared Games text channel together.', ephemeral=True)

    async def back(self, interaction):
        from cogs.server_management import ManagementView, manage_text
        await interaction.response.edit_message(content=manage_text(self.guild), view=ManagementView(self.guild, self.admin_id))


class FranchiseChoices(Menu):
    def __init__(self, guild, actor_id):
        super().__init__(guild, actor_id)
        for source, name, _, _ in db.GAME_FRANCHISES:
            async def choose(interaction, source=source):
                if not await self.interaction_check(interaction):
                    return
                await interaction.response.defer(ephemeral=True)
                from services import game_visibility_service as visibility
                try:
                    draft = await visibility.preview_franchise(interaction.guild, interaction.user, source)
                    view = FranchiseConfirm(self.guild, self.admin_id, draft)
                    await interaction.edit_original_response(content=view.text(), view=view,
                        allowed_mentions=discord.AllowedMentions.none())
                except (ValueError, discord.HTTPException, TimeoutError) as exc:
                    await interaction.edit_original_response(content=str(exc) if isinstance(exc, ValueError)
                        else 'Could not verify the franchise. Nothing changed.', view=self)
            self.action(name, choose)
        self.action('Back to Games', self.back)

    def text(self):
        return ('# Group Game Franchises\nHide secondary variants with Review Compact Catalog first. '
                'Review each shared game name; existing canonical roles and chats are retained.')

    async def back(self, interaction):
        if await self.interaction_check(interaction):
            view = GamesMenu(self.guild, self.admin_id)
            await interaction.response.edit_message(content=view.text(), view=view)


class FranchiseConfirm(Menu):
    def __init__(self, guild, actor_id, draft):
        super().__init__(guild, actor_id)
        self.draft = draft
        if not draft['complete']:
            self.action('Confirm Grouping', self.confirm)
        self.action('Back', self.back)

    def text(self):
        d = self.draft
        variants = ' + '.join(db.franchise_variants(d['secondary']))
        return (f"# {d['name']}\n{d['source']} + {variants} → {d['name']}\n"
                f"Reuse canonical role and chat ID: <#{d['game']['channel_id']}>. "
                f"Chat name: #{d['channel_name']}.\n"
                'Existing game IDs, messages, roles and event references are preserved. '
                'Secondary roles remain assigned but their chats stay hidden; those members can select the shared game. '
                'No automatic membership transfer or history merge.\n'
                + ('Already verified.' if d['complete'] else 'Confirm the reviewed names to apply.'))

    async def confirm(self, interaction):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        from services import game_visibility_service as visibility
        try:
            await visibility.apply_franchise(interaction.guild, interaction.user, self.draft)
            notice = 'Franchise role and chat rename verified; existing IDs preserved.'
        except (ValueError, discord.HTTPException, TimeoutError) as exc:
            notice = str(exc) if isinstance(exc, ValueError) else 'Grouping not fully verified. Reopen review; some steps may be complete.'
        self.stop()
        view = FranchiseChoices(self.guild, self.admin_id)
        await interaction.edit_original_response(content=notice+'\n\n'+view.text(), view=view,
            allowed_mentions=discord.AllowedMentions.none())

    async def back(self, interaction):
        if await self.interaction_check(interaction):
            self.draft['used'] = True
            self.stop()
            view = FranchiseChoices(self.guild, self.admin_id)
            await interaction.response.edit_message(content=view.text(), view=view)


class SplitLayoutConfirm(Menu):
    def __init__(self, guild, actor_id, draft, page=0):
        super().__init__(guild, actor_id)
        from services import game_visibility_service as visibility
        self.draft, self.page = draft, page
        if page > 0:
            self.action('Previous', self.previous)
        if (page + 1) * 15 < len(draft['moves']):
            self.action('Next', self.next)
        if visibility.split_layout_pending(draft):
            self.action('Confirm Split', self.confirm)
        self.action('Back to Games', self.back)

    def text(self):
        from services import game_visibility_service as visibility
        rows = self.draft['moves']
        paged = {**self.draft, 'moves': rows[self.page*15:(self.page+1)*15]}
        return (visibility.split_layout_description(paged)
                + f"\n{len(rows)} chats to move · Page {self.page+1}/{max(1,(len(rows)+14)//15)}")[:1990]

    async def turn(self, interaction, page):
        if await self.interaction_check(interaction):
            view = SplitLayoutConfirm(self.guild, self.admin_id, self.draft, page)
            await interaction.response.edit_message(content=view.text(), view=view,
                allowed_mentions=discord.AllowedMentions.none())

    async def previous(self, interaction):
        await self.turn(interaction, self.page-1)

    async def next(self, interaction):
        await self.turn(interaction, self.page+1)

    async def confirm(self, interaction):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        from services import game_visibility_service as visibility
        try:
            count = await visibility.apply_split_layout(interaction.guild, interaction.user, self.draft)
            notice = f"Games are split by letter: {count} chats moved. History preserved; nothing deleted."
        except (ValueError, discord.HTTPException, TimeoutError) as exc:
            notice = str(exc) if isinstance(exc, ValueError) else 'Split not fully verified. Reopen the review; some steps may be complete.'
        await interaction.edit_original_response(content=notice, view=None)

    async def back(self, interaction):
        if await self.interaction_check(interaction):
            view = GamesMenu(self.guild, self.admin_id)
            await interaction.response.edit_message(content=view.text(), view=view)


class CompactLayoutConfirm(Menu):
    def __init__(self, guild, actor_id, draft, page=0):
        super().__init__(guild, actor_id)
        self.draft, self.page = draft, page
        if page > 0:
            self.action('Previous', self.previous)
        if (page + 1) * 10 < len(draft['moves']):
            self.action('Next', self.next)
        if draft['moves'] or draft['rename']:
            self.action('Confirm Compact Layout', self.confirm)
        self.action('Back to Games', self.back)

    def text(self):
        from services import game_visibility_service as visibility
        rows = self.draft['moves']
        paged = {**self.draft, 'moves': rows[self.page*10:(self.page+1)*10]}
        return visibility.compact_layout_description(paged) + (
            f"\n{len(rows)} reviewed moves · Page {self.page+1}/{max(1,(len(rows)+9)//10)}")

    async def turn(self, interaction, page):
        if await self.interaction_check(interaction):
            view = CompactLayoutConfirm(self.guild, self.admin_id, self.draft, page)
            await interaction.response.edit_message(content=view.text(), view=view,
                allowed_mentions=discord.AllowedMentions.none())

    async def previous(self, interaction):
        await self.turn(interaction, self.page-1)

    async def next(self, interaction):
        await self.turn(interaction, self.page+1)

    async def confirm(self, interaction):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        from services import game_visibility_service as visibility
        try:
            count = await visibility.apply_compact_layout(interaction.guild, interaction.user, self.draft)
            notice = f"Verified compact layout: {count} chats moved. History preserved; no channels deleted."
        except (ValueError, discord.HTTPException, TimeoutError) as exc:
            notice = str(exc) if isinstance(exc, ValueError) else 'Layout not fully verified. Reopen review; some steps may be complete.'
        self.stop()
        view = GamesMenu(self.guild, self.admin_id)
        await interaction.edit_original_response(content=(notice+'\n\n'+view.text())[:1950],
            view=view, allowed_mentions=discord.AllowedMentions.none())

    async def back(self, interaction):
        if not await self.interaction_check(interaction):
            return
        self.draft['used'] = True
        self.stop()
        view = GamesMenu(self.guild, self.admin_id)
        await interaction.response.edit_message(content=view.text(), view=view)


class GamesList(Menu):
    def __init__(self, guild, actor_id, mode, page=0):
        super().__init__(guild, actor_id)
        self.mode, self.page = mode, page
        rows = db.get_all_games() if mode in {'library', 'legacy', 'remove', 'channels'} else db.get_selectable_games()
        pending = {c['game_id'] for c in service.candidates(guild) if c['status'] == 'PENDING'}
        self.rows = sorted([g for g in rows if
            (mode not in {'remove','channels'} or g.get('channel_id')) and
            (mode != 'candidates' or g['id'] in pending) and
            (mode != 'legacy' or service.legacy_hints(g))], key=lambda g: g['name'].casefold())
        if self.rows:
            picker = discord.ui.Select(placeholder='Choose a game', options=[discord.SelectOption(label=g['name'][:100], value=str(g['id'])) for g in self.rows[page*25:(page+1)*25]])
            async def choose(interaction):
                gid = int(picker.values[0])
                if mode == 'library':
                    game = db.get_game_by_id(gid)
                    return await interaction.response.send_message(f'**{discord.utils.escape_markdown(game["name"])}**\nShow this game and its role-gated Games text channel, or hide both without deleting messages. Changes require confirmation.', view=LibraryGame(self.guild, self.admin_id, gid), ephemeral=True)
                if mode == 'candidates':
                    return await interaction.response.send_message('Review this game channel candidate.', view=CandidateView(gid), ephemeral=True)
                if mode == 'channels':
                    game = db.get_game_by_id(gid)
                    return await interaction.response.send_message(f'Game channel: <#{game["channel_id"]}>', ephemeral=True)
                await review(interaction, gid, 'migrate' if mode == 'legacy' else mode)
            picker.callback = choose
            self.add_item(picker)
        for label, delta in [('Previous', -1), ('Next', 1)]:
            if 0 <= page+delta < (len(self.rows)+24)//25:
                async def turn(interaction, delta=delta):
                    view = GamesList(guild, actor_id, mode, page+delta)
                    await interaction.response.edit_message(content=view.text(), view=view)
                self.action(label, turn)
        self.action('Back to Games', self.back)

    def text(self):
        return f'# 🎮 Games — {self.mode.title()}\n{len(self.rows)} games · Page {self.page+1}\n' + ('Preview Migration reuses the stored chat. Remaining category/LFG/create-voice resources require manual review; no automatic deletion.' if self.mode == 'legacy' else 'Choose a game. Changes require a separate review and confirmation.')

    async def back(self, interaction):
        view = GamesMenu(self.guild, self.admin_id)
        await interaction.response.edit_message(content=view.text(), view=view)


class LibraryGame(Menu):
    def __init__(self, guild, actor_id, game_id):
        super().__init__(guild, actor_id)
        self.game_id = game_id
        for label, visible in [('Show Game', True), ('Hide Game', False)]:
            async def update(interaction, visible=visible):
                if not await self.interaction_check(interaction): return
                await open_visibility(interaction, self.game_id, visible)
            self.action(label, update)


class GameMigrationConfirm(Menu):
    def __init__(self, guild, actor_id, draft):
        super().__init__(guild, actor_id)
        self.draft = draft
        self.action('Confirm Chat Migration', self.confirm)
        self.action('Preview Legacy Cleanup', self.cleanup_preview)
        self.action('Cancel', self.cancel)

    async def confirm(self, interaction):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        from services import game_system_migration as migration
        try:
            moved, skipped = await migration.apply(self.guild, interaction.user, self.draft)
            text = f'✅ Migrated {len(moved)} game chat(s).'
            if skipped:
                text += '\n⚠️ ' + '\n⚠️ '.join(skipped[:8])
            text += '\nReopen Game System Migration to preview safe cleanup of obsolete legacy areas.'
            await interaction.edit_original_response(content=text, view=None)
        except (ValueError, discord.HTTPException) as exc:
            await interaction.edit_original_response(content=str(exc), view=None)

    async def cleanup_preview(self, interaction):
        if not await self.interaction_check(interaction):
            return
        from services import game_system_migration as migration
        try:
            draft = migration.cleanup_preview(self.guild, interaction.user)
            await interaction.response.edit_message(
                content=migration.cleanup_text(draft),
                view=GameCleanupConfirm(self.guild, self.admin_id, draft),
            )
        except ValueError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)

    async def cancel(self, interaction):
        await interaction.response.edit_message(content='Cancelled. Nothing changed.', view=None)


class GameCleanupConfirm(Menu):
    def __init__(self, guild, actor_id, draft):
        super().__init__(guild, actor_id)
        self.draft = draft
        self.action('Confirm Legacy Cleanup', self.confirm)
        self.action('Cancel', self.cancel)

    async def confirm(self, interaction):
        if not await self.interaction_check(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        from services import game_system_migration as migration
        try:
            removed = await migration.cleanup(self.guild, interaction.user, self.draft)
            await interaction.edit_original_response(
                content=f'✅ Removed {len(removed)} obsolete legacy game area(s). Unknown or active resources were preserved.',
                view=None,
            )
        except (ValueError, discord.HTTPException) as exc:
            await interaction.edit_original_response(content=str(exc), view=None)

    async def cancel(self, interaction):
        await interaction.response.edit_message(content='Cancelled. Nothing deleted.', view=None)


async def open_visibility(interaction, game_id, visible):
    """Shared slash/library/legacy-setup entry; opening never mutates game state."""
    if not await check_admin(interaction):
        return
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True, thinking=True)
    from services import game_visibility_service as visibility
    try:
        plan = await visibility.preview(interaction.guild, interaction.user, game_id, visible)
        await interaction.edit_original_response(content=visibility.description(plan),
            view=VisibilityConfirmation(interaction.guild, interaction.user.id, plan),
            allowed_mentions=discord.AllowedMentions.none())
    except (ValueError, discord.HTTPException) as exc:
        text = str(exc) if isinstance(exc, ValueError) else 'Discord could not read the current channels/roles. Check bot access and try again.'
        await interaction.edit_original_response(content=text, view=None,
                                                allowed_mentions=discord.AllowedMentions.none())


class VisibilityConfirmation(Menu):
    def __init__(self, guild, actor_id, plan):
        super().__init__(guild, actor_id)
        self.plan, self.used = plan, False
        self.action('Create Anyway' if plan['override'] else 'Confirm Show' if plan['visible'] else 'Confirm Hide', self.confirm)
        self.action('Cancel', self.cancel)

    async def confirm(self, interaction):
        if not await self.interaction_check(interaction):
            return
        if self.used:
            return await interaction.response.send_message('This review was used. Reopen Games for the current result.', ephemeral=True)
        self.used = True
        await interaction.response.defer(ephemeral=True)
        from services import game_visibility_service as visibility
        try:
            room = await visibility.apply(interaction.guild, interaction.user, self.plan,
                                          override=self.plan['override'])
            name = discord.utils.escape_markdown(self.plan['game']['name'])[:100]
            if self.plan['visible']:
                text = f'✅ {name} is selectable. Its Games text channel is ready: {room.mention}'
            else:
                text = f'✅ {name} is hidden from selection and its chat is hidden from game members. Staff can still access it.' if room else f'✅ {name} is hidden. No game chat is linked.'
            text += '\nNo messages or member roles were deleted.'
        except (ValueError, discord.HTTPException) as exc:
            text = str(exc) if isinstance(exc, ValueError) else f'Discord could not complete this change (HTTP {exc.status}). Check bot permissions and reopen the review.'
            text += '\nSome steps may already be saved. The previous channel is never deleted as a rollback.'
        await interaction.edit_original_response(content=text, view=None,
                                                allowed_mentions=discord.AllowedMentions.none())
        self.stop()

    async def cancel(self, interaction):
        if not await self.interaction_check(interaction):
            return
        self.used = True
        await interaction.response.edit_message(content='Cancelled. No visibility or channel changes made.', view=None)
        self.stop()


async def open_visible_setup(interaction):
    if not await check_admin(interaction):
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    from services import game_visibility_service as visibility
    try:
        summary = await visibility.sync_preview(interaction.guild, interaction.user, limit=3)
        view = VisibleSetupChoices(interaction.guild, interaction.user.id, summary)
        await interaction.edit_original_response(content=view.text(), view=view,
                                                allowed_mentions=discord.AllowedMentions.none())
    except (ValueError, discord.HTTPException) as exc:
        text = str(exc) if isinstance(exc, ValueError) else 'Discord could not read the current Games setup. Check the bot access.'
        await interaction.edit_original_response(content=text, view=None)


class VisibleSetupChoices(Menu):
    """Three real visible games per pass, each using the exact same reviewed action.

    Later games get fresh previews after an earlier action creates the category;
    no stale bulk plan silently adopts changes that happened in the meantime.
    """
    def __init__(self, guild, actor_id, summary):
        super().__init__(guild, actor_id)
        self.summary = summary
        for plan in summary['plans']:
            game = plan['game']
            async def choose(interaction, game_id=game['id']):
                if not await self.interaction_check(interaction):
                    return
                await open_visibility(interaction, game_id, True)
            self.action('Set up ' + game['name'][:60], choose)
        self.action('Refresh / Next games', self.refresh)
        self.action('Close', self.close)

    def text(self):
        s = self.summary
        text = f"# 🎮 Set up Games Channels\n{ s['ready'] } already ready. {len(s['plans'])} visible games in this pass.\nChoose a game to review category creation, chat reuse and role access. No old categories or channels are deleted.\n"
        for plan in s['plans']:
            game = discord.utils.escape_markdown(plan['game']['name'])[:80]
            text += f"\n• {game}: " + ('reuse/move saved chat' if plan['channel_id'] else 'create text chat')
        if not s['plans'] and not s['blocked']:
            text += '\nNo pending visible games. Show a hidden game from the library to set up its chat.'
        for warning in s['blocked'][:5]:
            text += '\n⚠️ ' + discord.utils.escape_markdown(warning)[:200]
        if len(s['blocked']) > 5:
            text += f"\n{len(s['blocked'])-5} more blocked games; review them individually in Game Library."
        return text[:1950]

    async def refresh(self, interaction):
        if await self.interaction_check(interaction):
            await open_visible_setup(interaction)

    async def close(self, interaction):
        if await self.interaction_check(interaction):
            await interaction.response.edit_message(content='Closed. No additional changes made.', view=None)
        self.stop()
