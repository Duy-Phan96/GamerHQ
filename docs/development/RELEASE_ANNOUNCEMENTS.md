# Announcements, bot posts and feature guides

Owner request 2026-12-16: members should learn about every change in plain words,
every feature needs a guide they can read in Discord, and Claude/developers should
be able to publish through the bot without holding a token. Everything is a
reviewed file in this repository; the bot does the posting.

| What | File | Where it appears | Owner action |
| --- | --- | --- | --- |
| Release announcement | `data/release_announcements/<VERSION>.md` | `#announcements` | Preview in `server-log`, **Send** or **Skip** |
| One-off post (feature launch, event, notice) | `data/bot_posts/<name>.md` with `channel` and `expires` | `#announcements`, `#general`, `#guide` or `#community-events` | Preview in `server-log`, **Send** or **Skip** |
| Guide | `services/community_structure_service.guide_text` | `#guide`, **one** message the bot edits (owner 2026-12-21) | None: refreshed on every start |

## How it works

1. A PR adds or changes the file. It ships with the next image (Staging updates from
   `develop`, Production with the next release).
2. On start the bot
   - edits the single `#guide` message in place (no separate feature guide posts since 2026-12-21),
   - posts a private **preview** for the release announcement and every unexpired,
     not yet handled bot post to the Staff `server-log`.
3. Only the **server owner** can press **Send** or **Skip**. Send posts once to the
   managed channel and links to it. If a send fails or is uncertain the bot does
   not retry; check the channel and post manually if needed.
4. Each post is offered and sent at most once per server. Nobody is pinged.

Staging shows the same previews and guides, so the owner can test text and buttons
there before Production.

Code: `services/bot_posts.py`, `services/feature_guides.py`; tests:
`tests/test_bot_posts.py`.

## Writing rules (most important)

Write for members, not for developers. Lead with what they can **do now** and
**where to go**, like: “GamerHQ now has an XP system! Read the XP & Ranks guide in
{guide} and check {progression-board}.”

- One headline about the benefit, then 2–4 short blocks with an emoji each.
- Always point to a channel or guide (`{channel-name}` becomes a link,
  `{progression-board}` the Progression board). Every new feature updates the `#guide`
  message, `#faq` and its own channel text in the same release.
- Say whether members need to do anything. No issue numbers, no internals in the
  Community part; those go in the short Technical part.
- English (the server language). Only what the owner accepted as working; never repeat an earlier announcement. Announce after acceptance (owner 2026-12-21).
- No private data, member names, Discord IDs or security details.
- A release text marked `Draft:` fails the tests once `VERSION` reaches that
  release, so finalize it in the release PR.

## Templates

Release announcement or bot post:

```markdown
---
channel: announcements
expires: 2027-01-31
new_channels: discussions, hobbies
---
# 🏆 New: <benefit in a few words>

## Community

One sentence: what members can do now.

🔊 / 🎯 / 🎮 short line per highlight.

👉 **Where to start**
• Read the **<Feature>** guide in {guide}.
• Try it in {channel-name}.

Nothing to do on your side / what to do. 💜

## Technical

Version `x.y.z-rcN` · Skills unchanged / new versions
• Change (#issue)
• Changelog: https://github.com/Duy-Phan96/GamerHQ/blob/main/CHANGELOG.md
```

Front matter is optional for release announcements (channel defaults to
`announcements`, no expiry) and required for bot posts.

Feature guide (`data/guides/NN-key.md`, at most 1,900 characters, keep the first
line stable because it identifies the message):

```markdown
# 🏆 <Feature>

One sentence what it is.

## How it works
...

## Where to find it
...
```

## Existing texts

- RC34 (`1.0.0-beta.2-rc34`) was live before this feature existed; the owner posts
  it once by hand.
- RC35 (`1.0.0-beta.2-rc35`) is a draft for the big update (XP and ranks, achievements and Say Thanks, member cards, hobbies and forums, member list); the release PR finalizes it and drops anything that does not ship.
- Guides: `10-xp-and-ranks`. Forums and Say Thanks guides follow with their releases.

## New channels in a release

Discord does not add new channels to existing members' channel list. When a
release adds channels, list them in the front matter as `new_channels:` (logical
names, comma-separated, at most 10). The bot appends **🆕 New channels** with
links and a short hint about **Browse Channels** and **Show All Channels** to the
community text. Leave it out when a release adds no channels.

## No repeats (owner 2026-12-21)

Before writing an announcement, get a screenshot of the latest posts in `#announcements` from the owner and remove every point that was already announced. A posted message can be corrected in place with **Edit Posted Message** in the Staff preview.
