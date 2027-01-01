"""Short welcome post when someone joins (owner 2026-12-23)."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import test_onboarding as fixtures

from services import start_buttons, welcome_post as welcome
from services.server_service import ServerMessageError


class WelcomePostTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp

    async def asyncSetUp(self):
        welcome._recent.clear()
        self.guild.name, self.guild.owner_id = 'GamerHQ', 1
        self.guild.system_channel = self.intro
        self.intro.send = AsyncMock()

    def member(self, mid=50, *, bot=False):
        member = MagicMock(spec=discord.Member)
        member.id, member.bot, member.guild, member.mention = mid, bot, self.guild, f'<@{mid}>'
        member.display_avatar.url = f'https://cdn.example/{mid}.png'
        return member

    async def test_off_by_default(self):
        self.assertIsNone(await welcome.on_join(self.member()))
        self.intro.send.assert_not_awaited()

    async def test_posts_links_and_pings_only_the_new_member(self):
        welcome.set_enabled(self.guild, True)
        welcome.set_text(self.guild, '@everyone {member} {server} {rules}')
        member = self.member()
        await welcome.on_join(member)
        sent = self.intro.send.await_args.kwargs
        rules = next(c for c in self.guild.text_channels if welcome.link(self.guild, 'rules') == c.mention)
        self.assertEqual(self.texts(sent), [f'@everyone <@50> GamerHQ {rules.mention}'])
        self.assertNotIn('content', sent)
        self.assertEqual(sent['allowed_mentions'].to_dict(), {'parse': [], 'users': [50]})

    def texts(self, sent):
        return [item.content for item in sent['view'].walk_children() if isinstance(item, discord.ui.TextDisplay)]

    async def test_card_has_banner_profile_picture_and_start_buttons(self):
        shown = welcome.message(self.guild, self.member(), discord.Permissions.all())
        kinds = [type(item).__name__ for item in shown['view'].children[0].children]
        self.assertEqual(kinds[:4], ['MediaGallery', 'Section', 'Separator', 'TextDisplay'])
        self.assertEqual(shown['file'].filename, welcome.PICTURE.name)
        section = shown['view'].children[0].children[1]
        self.assertEqual(section.accessory.media.url, 'https://cdn.example/50.png')
        head, rest = self.texts(shown)
        self.assertIn('<@50>', head)
        self.assertIn(welcome.link(self.guild, 'guide'), rest)
        links = [item.url for item in shown['view'].walk_children() if isinstance(item, discord.ui.Button)]
        self.assertEqual(links, [button.url for button in
                                 start_buttons.buttons(self.guild, start_buttons.WELCOME_BUTTONS)])
        self.assertTrue(links)
        labels = [label for _, label, _ in start_buttons.WELCOME_BUTTONS]
        self.assertEqual(labels[-1], 'FAQ')
        self.assertNotIn('Create an Event', labels)
        self.assertIn('create-event', [name for name, _, _ in start_buttons.BUTTONS])

    async def test_no_banner_without_the_right_and_on_other_servers(self):
        rights = discord.Permissions.all()
        rights.update(attach_files=False)
        self.assertNotIn('file', welcome.message(self.guild, self.member(), rights))
        self.guild.name = 'Other Server'
        shown = welcome.message(self.guild, self.member(), discord.Permissions.all())
        self.assertNotIn('file', shown)
        self.assertIn('Other Server', self.texts(shown)[0])

    async def test_no_post_for_bots_rejoins_and_bursts(self):
        welcome.set_enabled(self.guild, True)
        await welcome.on_join(self.member(1, bot=True), now=0)
        self.intro.send.assert_not_awaited()
        for mid in range(10, 10 + welcome.BURST + 3):
            await welcome.on_join(self.member(mid), now=0)
        self.assertEqual(self.intro.send.await_count, welcome.BURST)
        later = welcome.BURST_SECONDS + 1
        await welcome.on_join(self.member(10), now=later)
        self.assertEqual(self.intro.send.await_count, welcome.BURST)
        await welcome.on_join(self.member(99), now=later)
        self.assertEqual(self.intro.send.await_count, welcome.BURST + 1)

    async def test_private_system_channel_falls_back_to_introductions(self):
        private = self.guild.add_channel('mod-notes', self.staff)
        private.overwrites[self.guild.default_role] = discord.PermissionOverwrite(view_channel=False)
        self.guild.system_channel = private
        self.assertIs(welcome.destination(self.guild), self.intro)

    async def test_cannot_turn_on_without_a_channel(self):
        with patch.object(welcome, 'destination', return_value=None):
            with self.assertRaises(ServerMessageError):
                welcome.set_enabled(self.guild, True)
        self.assertFalse(welcome.is_enabled(self.guild))

    async def test_text_validation_and_reset(self):
        with self.assertRaises(ServerMessageError):
            welcome.set_text(self.guild, 'Hi {nobody}')
        with self.assertRaises(ServerMessageError):
            welcome.set_text(self.guild, 'x' * (welcome.MAX_TEXT + 1))
        welcome.set_text(self.guild, 'Hi {member}')
        self.assertEqual(welcome.template(self.guild), 'Hi {member}')
        welcome.set_text(self.guild, ' ')
        self.assertEqual(welcome.template(self.guild), welcome.DEFAULT_TEXT)

    async def test_status_always_fits_into_one_message(self):
        welcome.set_text(self.guild, 'x' * welcome.MAX_TEXT)
        self.assertLess(len(welcome.status_text(self.guild)), 1900)

    async def test_discord_error_does_not_break_the_join_listener(self):
        from cogs.welcome import Welcome
        welcome.set_enabled(self.guild, True)
        self.intro.send.side_effect = discord.Forbidden(SimpleNamespace(status=403, reason='no'), 'no')
        with self.assertLogs('cogs.welcome', 'WARNING'):
            await Welcome(SimpleNamespace()).on_member_join(self.member())

    async def test_menu_turns_on_and_saves_text(self):
        from cogs import server_management as ui
        interaction = SimpleNamespace(user=self.member(), guild=self.guild,
                                      response=SimpleNamespace(edit_message=AsyncMock()))
        with patch.object(ui, 'check_admin', AsyncMock(return_value=True)):
            view = ui.WelcomePostView(self.guild, 50)
            self.assertEqual([b.label for b in view.children], ['Turn On', 'Show Card', 'Edit Text', 'Back to Management'])
            await view.turn_on(interaction)
            self.assertTrue(welcome.is_enabled(self.guild))
            shown = interaction.response.edit_message.await_args.kwargs
            self.assertEqual(shown['view'].children[0].label, 'Turn Off')
            interaction.response.defer = AsyncMock()
            interaction.followup = SimpleNamespace(send=AsyncMock())
            await view.show_card(interaction)
            shown = interaction.followup.send.await_args.kwargs
            self.assertTrue(shown['ephemeral'])
            self.assertEqual(shown['allowed_mentions'].to_dict(), {'parse': []})
            self.assertIn('<@50>', self.texts(shown)[0])
            modal = ui.WelcomePostModal(self.guild, 50)
            modal.text._value = 'Hello {member}'
            await modal.on_submit(interaction)
            self.assertEqual(welcome.template(self.guild), 'Hello {member}')
        with patch.object(ui, 'check_admin', AsyncMock(return_value=False)):
            await view.turn_off(interaction)
        self.assertTrue(welcome.is_enabled(self.guild))
