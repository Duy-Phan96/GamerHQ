import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from services import feature_guides


class GuideRenderTests(unittest.IsolatedAsyncioTestCase):
    def test_missing_channel_reads_as_plain_name_never_raw_placeholder(self):
        guild = SimpleNamespace(channels=[], id=1)
        with patch('services.bot_posts.resolve', side_effect=lambda guild, text: text.replace('{known}', '<#5>')):
            text = feature_guides.render(guild, 'See {known} and {streamer-calendar}.')
        self.assertEqual(text, 'See <#5> and #streamer-calendar.')

    async def test_refresh_only_edits_posted_guides(self):
        with patch.object(feature_guides, 'sync', new=AsyncMock(return_value=[])) as sync:
            await feature_guides.refresh(SimpleNamespace(id=1))
        sync.assert_awaited_once()
        self.assertEqual(sync.await_args.kwargs, {'create': False})

    async def test_refresh_never_raises(self):
        with patch.object(feature_guides, 'sync', new=AsyncMock(side_effect=RuntimeError('x'))):
            self.assertEqual(await feature_guides.refresh(SimpleNamespace(id=1)), [])


if __name__ == '__main__':
    unittest.main()


class _Message:
    def __init__(self, mid, author, content):
        self.id, self.author, self.content, self.deleted = mid, SimpleNamespace(id=author), content, False

    async def delete(self):
        self.deleted = True


class _Channel:
    def __init__(self, messages):
        self.messages = messages

    async def history(self, limit=100):
        for message in self.messages[:limit]:
            yield message


class LegacyCleanupTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_the_main_guide_stays_once(self):
        # Owner 2026-12-21: #guide is one bot message; every other bot post goes once.
        from database import db
        settings = {'central_guide:1': '11', 'feature_guide:1:hobbies': '15'}
        guild = SimpleNamespace(id=1, me=SimpleNamespace(id=99))
        new_main = _Message(11, 99, '# 📘 GamerHQ Guide\nnew')
        old_main = _Message(10, 99, "# 📘 GamerHQ Guide\nHere's an overview")
        voice = _Message(12, 99, '# 🔊 Temporary Voice\nold')
        hub = _Message(13, 99, '# 🎥 Streamer Hub\n{stream-schedule}')
        member = _Message(14, 5, '# 🔊 Temporary Voice\nby a member')
        feature = _Message(15, 99, '# 🎨 Hobbies\n')
        channel = _Channel([feature, hub, voice, new_main, old_main, member])
        with patch.object(db, 'get_setting', side_effect=lambda key: settings.get(key)), \
                patch.object(db, 'set_setting', side_effect=lambda key, value: settings.__setitem__(key, value)), \
                patch('services.managed_message_service.load', return_value=None):
            await feature_guides.retire_legacy(guild, channel)
            self.assertTrue(old_main.deleted and voice.deleted and hub.deleted and feature.deleted)
            self.assertFalse(new_main.deleted or member.deleted)
            self.assertEqual(settings['feature_guide:1:hobbies'], '')
            channel.messages.append(_Message(16, 99, '# ❓ FAQ'))
            await feature_guides.retire_legacy(guild, channel)
            self.assertFalse(channel.messages[-1].deleted)
        self.assertEqual(feature_guides.guides(), [])

    async def test_old_customized_main_guide_returns_to_default_once(self):
        from services import managed_message_service as managed
        state = {'key': 'central_guide:1', 'guild_id': 1, 'customized': True, 'content': 'old',
                 'default_content': 'new', 'version': 3}
        with patch.object(managed, 'load', return_value=state), patch.object(managed, 'store') as store:
            feature_guides._reset_main_guide(SimpleNamespace(id=1))
        saved = store.call_args.args[0]
        self.assertEqual((saved['customized'], saved['content'], saved['version']), (False, 'new', 4))

    def test_faq_lives_in_its_own_file_not_in_guide(self):
        from services import faq_channel
        self.assertNotIn('faq', [key for key, _ in feature_guides.guides()])
        self.assertTrue(faq_channel.text().startswith(faq_channel.TITLE))
        self.assertLess(len(faq_channel.text()), feature_guides.MESSAGE_LIMIT)


class FaqMissingFileTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_faq_text_never_breaks_apply_template(self):
        # RC41 Production: data/faq was not in the image (FileNotFoundError).
        from pathlib import Path
        from types import SimpleNamespace
        from unittest import mock
        import discord
        from database import db
        from services import faq_channel
        db.init_db()
        channel = mock.MagicMock(spec=discord.TextChannel)
        guild = SimpleNamespace(id=777, get_channel=lambda _id: channel)
        db.set_setting(faq_channel.channel_key(guild), '123')
        with mock.patch.object(faq_channel, 'SOURCE', Path('/nonexistent/faq.md')), \
             mock.patch('services.channel_change_service.removed', return_value=False):
            self.assertIsNone(await faq_channel.publish(guild))
