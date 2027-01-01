# Translator channel

Owner request 2026-12-25: one channel where everybody writes and reads in their own language. All other channels stay English. Off by default.

## For members

- `/say` and a text in any language, only in the translator channel. The bot posts it in English with the name and picture of the member. Normal messages are not possible there.
- **Translate** under a message shows it privately in the member's language. Whoever wrote in that language is shown in the original.
- The first click asks once for the language. **My Language** in the pinned message and under each translation changes it. **Search** in the language list finds a language by its own name, its English name or its code, also without accents; one clear match is taken at once.
- 🗑️ deletes a message, for its author and for members with *Manage Messages*. Moderators see who wrote it.
- If something fails, the private answer contains the member's text, so nothing has to be typed again.

## Who does what

| Part | Responsible for | Where |
| --- | --- | --- |
| Bot (this repository) | Command, buttons, channel, permissions, settings screen | `services/translator.py`, `cogs/translator.py`, `cogs/translator_management.py` |
| Translator Skill | Rules, word filter, pause, language settings, original texts, deletion | [gamerhq-skill-translator](https://github.com/Duy-Phan96/gamerhq-skill-translator) |
| Translation service | Language detection and translation in its own container with its own memory limit | `service/` in the same repository |

The bot only translates through the service on its own server, never through an outside provider. The bot process stays small: no model is loaded into it.

## Setup

1. The Skill package is bundled (`requirements-skills.lock`), so every image from the next release on contains it. It stays off until the owner enables it. Without it, `/say` does not exist.
2. The service runs in the bot's Docker network as `gamerhq-translator`, port 8080, **without a published port**: it has no login. Another address: `GAMERHQ_TRANSLATOR_URL`. The owner installs it with the [script of the Skill repository](https://github.com/Duy-Phan96/gamerhq-skill-translator/blob/main/docs/SERVER.md), for Staging and for Production. Start it before enabling the Skill; without it `/say` answers that the translator is not available.
3. Owner: `/server manage` → **Community Features** → **Skills** → *Translator* → **Review Enable** → **Confirm Enable** → **Configure** → **Create Channel** → **Confirm Channel**. The channel then also becomes a Discord default channel, so members who join later see it in their channel list. Discord does not do that for existing members: they find it under *Channels & Roles* → *Browse Channels*, so announce it with a link.

To turn it off: the same path, **Review Disable**. `/say`, **Translate** and **My Language** then answer privately that the translator is off. Messages and settings stay, and deleting still works. Exact buttons: [ADMIN_MENUS.md](ADMIN_MENUS.md#skills--translator--configure).

## Data

| What | How long |
| --- | --- |
| Original text, its language and its author | 30 days (1 to 90), or until the message is deleted |
| Author and language of a message, without the text | As long as the message exists |
| Chosen language of a member | Until changed, or until the member leaves |

Message texts are never written to logs. Messages that are deleted while the bot is offline lose their original text at the end of the retention time.

## Limits

- Discord's AutoMod does not check messages of apps, so the Skill has its own filter for the original and for the English text. Add words with **Edit Blocked Words**.
- Texts are posted as an embed. Members who turned off embeds in their own Discord settings do not see them.
- Machine translation can be wrong; the pinned message says so. Pictures and files are not supported.

Tests: `tests/test_translator.py`.

## Translate button under #guide and #rules

Owner 2026-12-31: only texts everybody should have read get a **Translate** button, with translations written in advance. It works without the Skill and the translation service.

- Texts: `data/translations/<language>/guide.md` and `rules.md`. German only for now; another language follows when enough members speak it (a folder with both files and a line in `LANGUAGES` in `services/text_translations.py`).
- The answer is private and starts in the language chosen in the translator, else the language of the member's Discord. If neither is available, the member chooses from the list.
- **Whoever changes the English text also changes the translations.** The first line of each file names the English text it belongs to. `tests/test_text_translations.py` fails when they differ and says which file and which new first line.
- If the live text was edited in Discord or is an older one, the answer says that the English text has changed since.
