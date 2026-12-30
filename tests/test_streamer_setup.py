"""Streamer Card step by step: links, times, next lives, drafts and the private pages (owner 2026-12-29)."""
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import discord

from database import db
from services import streamer_area as area, streamer_profile as profile, streamer_setup as setup
from tests import test_onboarding as fixtures

BERLIN = ZoneInfo('Europe/Berlin')
NOW = datetime(2026, 12, 29, 15, 0, tzinfo=BERLIN).timestamp()  # Tuesday


def at(day, hour, month=12, year=2026):
    return int(datetime(year, month, day, hour, tzinfo=BERLIN).timestamp())


def items(view, kind):
    return [item for item in view.walk_children() if isinstance(item, kind)]


def texts(view):
    return '\n'.join(item.content for item in items(view, discord.ui.TextDisplay))


class ProfileTests(unittest.TestCase):
    def test_links_accept_names_and_only_the_own_platform(self):
        for platform, typed, expected in (
                ('twitch', 'dave', 'https://www.twitch.tv/dave'), ('tiktok', '@dave', 'https://www.tiktok.com/@dave'),
                ('instagram', 'instagram.com/dave', 'https://instagram.com/dave'),
                ('bluesky', 'dave.bsky.social', 'https://bsky.app/profile/dave.bsky.social'),
                ('x', 'http://twitter.com/dave', 'https://twitter.com/dave'),
                ('discord', 'discord.gg/abc', 'https://discord.gg/abc'),
                ('discord', 'https://discord.com/invite/abc', 'https://discord.com/invite/abc')):
            self.assertEqual(profile.parse_link(platform, typed), expected)
        for platform, typed in (('twitch', 'https://kick.com/dave'), ('twitch', 'twitch.tv'), ('twitch', 'twitch.tv/'),
                                ('instagram', 'https://instagram.com.evil.example/x'), ('discord', 'dave'),
                                ('discord', 'https://discord.com/channels/1/2'), ('x', 'javascript:alert(1)'),
                                ('kick', 'https://someone@kick.com/x'), ('youtube', 'two words')):
            with self.assertRaises(ValueError, msg=typed):
                profile.parse_link(platform, typed)

    def test_every_platform_name_gives_its_own_link(self):
        for key, (_, _, _, template) in profile.PLATFORMS.items():
            if template:
                self.assertEqual(profile.platform_of(profile.parse_link(key, 'dave')), key)

    def test_times(self):
        for typed, expected in (('20:00', '20:00'), ('8 PM', '20:00'), ('8:30pm', '20:30'), ('12 am', '00:00'),
                                ('12pm', '12:00'), ('20', '20:00'), ('20 Uhr', '20:00'), ('24:00', '00:00')):
            self.assertEqual(profile.parse_time(typed), expected)
        for typed in ('', 'evening', '25:00', '13 pm', '20:60'):
            with self.assertRaises(ValueError):
                profile.parse_time(typed)
        with self.assertRaises(ValueError):
            profile.live_time([], '20:00')

    def test_next_lives_merge_weekly_times_single_dates_and_cancellations(self):
        data = profile.finish({'times': [profile.live_time(['2', '6'], '20', '23')], 'zone': 'Europe/Berlin'}, NOW)
        self.assertEqual([live['at'] for live in profile.upcoming(data, NOW)],
                         [at(30, 20), at(3, 20, 1, 2027), at(6, 20, 1, 2027), at(10, 20, 1, 2027)])
        data['lives'] = [profile.one_live('2026-12-31', '22:00', '02:00', 'New Year', 'Europe/Berlin', NOW)]
        data['cancelled'] = [at(30, 20)]
        lives = profile.upcoming(data, NOW)
        self.assertEqual((lives[0]['title'], lives[0]['at'], lives[0]['end']), ('New Year', at(31, 22), at(1, 2, 1, 2027)))
        self.assertNotIn(at(30, 20), [live['at'] for live in lives])
        # Still listed while it runs past midnight, gone afterwards.
        self.assertEqual(profile.upcoming(data, at(1, 1, 1, 2027))[0]['title'], 'New Year')
        self.assertEqual(profile.finish(data, at(1, 3, 1, 2027))['lives'], [])
        with self.assertRaises(ValueError):
            profile.one_live('2026-12-29', '10:00', '', '', 'Europe/Berlin', NOW)

    def test_old_cards_keep_their_content(self):
        old = {'link': 'https://kick.com/x', 'games': 'Rust, Valorant', 'when': 'Wed 8 PM', 'about': 'Hi', 'message_id': 5}
        data = profile.finish(old, NOW)
        self.assertEqual({key: data[key] for key in old}, old)
        self.assertEqual((data['links'], data['game_list']), ({'kick': 'https://kick.com/x'}, ['Rust', 'Valorant']))
        self.assertIn('Wed 8 PM', texts(profile.render(SimpleNamespace(display_name='S'), data, NOW)))

    def test_card_shows_only_the_next_two_lives(self):
        data = profile.finish({'times': [profile.live_time(range(7), '20')], 'lives': [
            {'at': at(30, 10), 'end': None, 'title': 'Morning run'}]}, NOW)
        lives = texts(profile.render(SimpleNamespace(display_name='S'), data, NOW)).split('Next planned lives')[1]
        self.assertEqual(lives.count('<t:'), 2)
        self.assertIn('Morning run', lives)
        self.assertEqual(len(profile.website_fields(data, NOW)['nextStreams']), 5)

    def test_plain_fields_stay_within_the_website_limits(self):
        data = profile.finish({'game_list': [f'{index} ' + 'x' * 50 for index in range(6)],
                               'times': [profile.live_time([day], '20:00', '23:00') for day in range(7)]}, NOW)
        for field in ('games', 'when'):
            self.assertLessEqual(len(data[field]), area.CARD_LIMITS[field])
        again = profile.from_website(data, {**{key: data[key] for key in ('games', 'when')}, 'link': '', 'about': 'A',
                                            'languages': []})
        self.assertEqual((again['game_list'], again['times']), (data['game_list'], data['times']))


class SetupTests(unittest.IsolatedAsyncioTestCase):
    setUp = fixtures.OnboardingTests.setUp

    async def asyncSetUp(self):
        db.set_setting('managed_role:1:streamer', '95')
        self.member = SimpleNamespace(id=8, guild=self.guild, roles=[SimpleNamespace(id=95)], display_name='Dave',
                                      display_avatar=SimpleNamespace(url='https://cdn.example/a.png'))
        self.message = SimpleNamespace(id=555, author=self.guild.me, edit=AsyncMock())
        self.target = MagicMock(spec=discord.TextChannel)
        self.target.id = 50
        self.target.send = AsyncMock(return_value=self.message)
        self.target.fetch_message = AsyncMock(return_value=self.message)
        found = patch.object(area, 'channel', lambda guild, name: self.target if name == 'streamer-cards' else None)
        found.start()
        self.addCleanup(found.stop)

    def interaction(self, member=None):
        return SimpleNamespace(guild=self.guild, user=member or self.member, edit_original_response=AsyncMock(),
                               response=SimpleNamespace(send_message=AsyncMock(), send_modal=AsyncMock(),
                                                        edit_message=AsyncMock(), defer=AsyncMock()))

    async def fill(self):
        def change(data):
            data['links'].update(twitch='https://twitch.tv/dave', tiktok='https://tiktok.com/@dave')
            data['game_list'], data['about'] = ['Rust'], 'Hi @everyone'
        return await area.change_card(self.guild, self.member, change)

    async def test_draft_is_private_until_published_then_changes_are_live(self):
        with self.assertRaisesRegex(ValueError, 'stream link'):
            await area.publish_card(self.guild, self.member)
        self.assertFalse(await self.fill())
        self.target.send.assert_not_awaited()
        self.assertIsNone(area.load_card(1, 8))
        await area.publish_card(self.guild, self.member)
        self.target.send.assert_awaited_once()
        self.assertEqual(db.get_setting(area.draft_key(1, 8)), '')
        self.assertTrue(await area.change_card(self.guild, self.member, lambda data: data.update(about='New')))
        self.message.edit.assert_awaited_once()
        with self.assertRaisesRegex(ValueError, 'at least one game'):
            await area.change_card(self.guild, self.member, lambda data: data.update(game_list=[]))
        self.assertEqual(area.load_card(1, 8)['game_list'], ['Rust'])

    async def test_card_has_picture_and_one_button_per_link(self):
        await self.fill()
        data, _ = area.load_setup(1, 8)
        card = profile.render(self.member, data)
        self.assertEqual([button.label for button in items(card, discord.ui.Button)], ['Watch on Twitch', 'Follow on TikTok'])
        self.assertEqual(len(items(card, discord.ui.Thumbnail)), 1)
        self.assertNotIn('@everyone', texts(card))
        full = dict(data, links={key: f'https://{hosts[0]}/invite/x' for key, (_, _, hosts, _) in profile.PLATFORMS.items()},
                    times=[profile.live_time(range(7), '20')], clips=True, languages=['en'])
        self.assertEqual(len(items(profile.render(self.member, full), discord.ui.Button)), len(profile.PLATFORMS))

    async def test_follow_button_needs_the_server_switch_and_the_streamers_consent(self):
        from services import contact_switch, member_follows
        await self.fill()
        data, _ = area.load_setup(1, 8)
        self.member.guild = self.guild
        self.guild.name = 'GamerHQ'

        def buttons():
            return [getattr(item, 'custom_id', None) for item in
                    area.render_card(self.member, data).walk_children()
                    if str(getattr(item, 'custom_id', '')).startswith(member_follows.CUSTOM_ID)]
        self.assertNotIn('Followers', texts(setup.Panel(self.guild, self.member, 'settings')))
        self.assertNotIn('Followers', area.guide_text(self.guild))
        contact_switch.set_available(1, True)
        self.assertIn('**Followers:**', area.guide_text(self.guild))
        panel = setup.Panel(self.guild, self.member, 'settings')
        self.assertIn('**Now:** Off', texts(panel))
        self.assertEqual(buttons(), [])
        click = SimpleNamespace(guild=self.guild, user=self.member, response=SimpleNamespace(edit_message=AsyncMock()))
        await next(b for b in items(panel, discord.ui.Button) if b.label == 'Let Members Follow Me').callback(click)
        self.assertEqual(buttons(), ['gamerhq:follow:8'])
        self.assertIn('0 followers', texts(click.response.edit_message.await_args.kwargs['view']))
        self.assertIn('gamerhq:follow:8', str(area.render_card(self.member, data).to_components()))

    async def test_past_streams_leave_the_card_without_the_streamer(self):
        await self.fill()
        await area.publish_card(self.guild, self.member)
        self.message.edit.reset_mock()
        with patch.object(area, 'role', return_value=SimpleNamespace(members=[self.member])):
            self.assertEqual(await area.refresh_cards(self.guild), 0)
            self.member.display_name = 'Dave 2'
            self.assertEqual(await area.refresh_cards(self.guild), 1)
            self.assertEqual(await area.refresh_cards(self.guild), 0)
        self.message.edit.assert_awaited_once()

    async def test_every_page_fits_discord(self):
        games = [{'id': index, 'name': f'Game {index:03d}', 'aliases_json': '[]'} for index in range(60)]
        with patch.object(db, 'get_all_games', return_value=games):
            for full in (False, True):
                if full:
                    await self.fill()
                    await area.change_card(self.guild, self.member, lambda data: data.update(
                        links={key: f'https://{value[2][0]}/' + 'x' * 170 for key, value in profile.PLATFORMS.items()},
                        times=[profile.live_time([day], '20', '23') for day in range(7)], about='x' * 300,
                        game_list=['Game 001', 'Other'], languages=['en', 'de']))
                for page in ('home', *setup.STEPS):
                    if page == 'bio':
                        continue
                    panel = setup.Panel(self.guild, self.member, page, note='✅ Saved.')
                    self.assertLessEqual(len(list(panel.walk_children())), 40, page)
                    self.assertLess(len(texts(panel)), 4000, page)
                    for select in items(panel, discord.ui.Select):
                        self.assertLessEqual(len(select.options), 25, page)
                        self.assertLessEqual(len(select.placeholder), 150, page)
                    panel.to_components()
        data, _ = area.load_setup(1, 8)
        for modal in (setup.LinksModal(data, list(profile.PLATFORMS)[:5]), setup.BioModal(data), setup.TimeModal(data),
                      setup.LiveModal(data), setup.OtherGameModal(None), setup.SearchModal(None)):
            payload = modal.to_dict()
            self.assertLessEqual(len(payload['components']), 5)
            for field in payload['components']:
                self.assertLessEqual(len(field['label']), 45)

    async def test_entry_buttons_open_their_step_only_for_streamers(self):
        entry = setup.SetupEntry()
        self.assertTrue(entry.is_persistent())
        buttons = {button.custom_id.rsplit(':', 1)[1]: button for button in items(entry, discord.ui.Button)}
        self.assertEqual(set(buttons), {*setup.STEPS, 'home'})
        for page, button in buttons.items():
            asked = self.interaction()
            await button.callback(asked)
            (asked.response.send_modal if page == 'bio' else asked.response.send_message).assert_awaited_once()
            refused = self.interaction(SimpleNamespace(id=9, guild=self.guild, roles=[]))
            await button.callback(refused)
            self.assertNotIn('view', refused.response.send_message.await_args.kwargs)

    async def test_wrong_time_keeps_what_was_typed(self):
        modal = setup.TimeModal(area.load_setup(1, 8)[0])
        modal.days.component._values, modal.start.component._value, modal.end.component._value = ['2'], 'late', ''
        asked = self.interaction()
        await modal.on_submit(asked)
        panel = asked.edit_original_response.await_args.kwargs['view']
        self.assertIn('not a time', texts(panel))
        self.assertEqual(panel.typed['start'], 'late')
        modal.start.component._value = '8 PM'
        await modal.on_submit(self.interaction())
        self.assertEqual(area.load_setup(1, 8)[0]['times'], [{'days': [2], 'start': '20:00', 'end': None}])

    async def test_one_wrong_link_keeps_the_others(self):
        modal = setup.LinksModal(area.load_setup(1, 8)[0], ['youtube', 'tiktok'])
        modal.fields['youtube'].component._value = 'https://example.com/bad'
        modal.fields['tiktok'].component._value = '@dave'
        asked = self.interaction()
        await modal.on_submit(asked)
        shown = texts(asked.edit_original_response.await_args.kwargs['view'])
        self.assertIn('Saved', shown)
        self.assertIn('not a YouTube link', shown)
        self.assertEqual(area.load_setup(1, 8)[0]['links'], {'tiktok': 'https://www.tiktok.com/@dave'})
        modal.fields['tiktok'].component._value = '@dave'
        asked = self.interaction()
        await modal.on_submit(asked)
        self.assertNotIn('Saved', texts(asked.edit_original_response.await_args.kwargs['view']))

    async def test_platforms_are_chosen_before_the_form_opens(self):
        def edit(panel):
            return next(button for button in items(panel, discord.ui.Button) if button.label == 'Edit Links')
        panel = setup.Panel(self.guild, self.member, 'links')
        self.assertTrue(edit(panel).disabled)
        select, asked = items(panel, discord.ui.Select)[0], self.interaction()
        select._values = ['twitch', 'kick']
        await select.callback(asked)
        asked.response.send_modal.assert_not_awaited()
        chosen = asked.response.edit_message.await_args.kwargs['view']
        self.assertFalse(edit(chosen).disabled)
        await edit(chosen).callback(asked)
        self.assertEqual(list(asked.response.send_modal.await_args.args[0].fields), ['twitch', 'kick'])

    async def test_card_links_the_next_public_event_and_keeps_the_clip_choice_private(self):
        from services import public_event_cards as cards
        await self.fill()
        await area.change_card(self.guild, self.member, lambda data: data.update(clips=True))
        data, _ = area.load_setup(1, 8)
        self.assertNotIn('clips', texts(area.render_card(self.member, data)))
        later = at(29, 20, year=2099)
        events = [cards.PublicCard('b', 'Later', '', '', '8', later + 9, 0, 5, True),
                  cards.PublicCard('a', 'Rust Night', '', '', '9', later, 0, 5, True, cohost_ids=(8,))]
        for event_id in 'ab':
            cards.save(1, event_id, {'eventId': event_id, 'channelId': 60, 'messageId': 70})
        guild = SimpleNamespace(id=1, get_member=lambda uid: self.member if uid == 8 else None)
        area.remember_events(guild, events, cards.records(1))
        card = area.render_card(self.member, data)
        self.assertIn(f'**Rust Night** · <t:{later}:f>', texts(card))
        self.assertIn('https://discord.com/channels/1/60/70', [button.url for button in items(card, discord.ui.Button)])
        cards.save(1, 'a', None)
        self.assertNotIn('Rust Night', texts(area.render_card(self.member, data)))
        cards.save(1, 'a', {'eventId': 'a', 'channelId': 60, 'messageId': 70})
        area.remember_events(guild, (), {})
        self.assertNotIn('Rust Night', texts(area.render_card(self.member, data)))

    async def test_clips_need_the_streamers_own_choice(self):
        self.assertFalse(area.load_setup(1, 8)[0]['clips'])
        for allowed in (True, False):
            panel = setup.Panel(self.guild, self.member, 'settings')
            await items(panel, discord.ui.Button)[0].callback(self.interaction())
            self.assertIs(area.load_setup(1, 8)[0]['clips'], allowed)

    async def test_games_from_other_pages_stay_and_the_limit_holds(self):
        games = [{'id': index, 'name': f'Game {index:03d}', 'aliases_json': '[]'} for index in range(60)]
        with patch.object(db, 'get_all_games', return_value=games):
            await area.change_card(self.guild, self.member, lambda data: data.update(game_list=['Game 001', 'Other']))
            select = items(setup.Panel(self.guild, self.member, 'games', position=1), discord.ui.Select)[0]
            select._values = ['0', '1']
            await select.callback(self.interaction())
            self.assertEqual(area.load_setup(1, 8)[0]['game_list'], ['Game 001', 'Other', 'Game 025', 'Game 026'])
            select._values = [str(index) for index in range(6)]
            asked = self.interaction()
            await select.callback(asked)
        self.assertIn('up to 6 games', texts(asked.edit_original_response.await_args.kwargs['view']))
        self.assertEqual(len(area.load_setup(1, 8)[0]['game_list']), 4)


if __name__ == '__main__':
    unittest.main()
