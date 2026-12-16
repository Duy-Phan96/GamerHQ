# Release announcements

Every Production release gets one post in the public `#announcements` channel so the
community knows what changed. The post has two parts:

- **Community**: plain language, what members notice and whether they need to do
  anything. No issue numbers, no internals.
- **Technical**: short, for interested members and contributors: version, fixed
  issues, Skill versions, link to the changelog.

Both parts are sent as one message with two embeds (community first, technical
second). Nobody is pinged (`@everyone` and role mentions are disabled).

## How it works

1. The release PR adds `data/release_announcements/<VERSION>.md` (exact `VERSION`,
   for example `1.0.0-beta.2-rc35.md`). The file ships in the image.
2. After the release starts on a server, the bot posts the usual "GamerHQ Updated"
   notice to the private Staff `server-log` and, below it, a **preview** of the
   announcement exactly as members will see it. Nothing is public yet.
3. Only the **server owner** can press **Send to announcements** or **Skip**.
   - Send posts once to the managed announcements channel and replaces the buttons
     with a link to the post.
   - Skip closes the preview; nothing is posted.
   - If sending fails or is uncertain, the bot does not resend. Check the channel and
     post manually if needed.
4. Each version is offered and sent at most once per server. A preview of an older
   version cannot send after a newer one was offered.

Staging and Servertest show the same preview for release candidates, so the owner
can test the text and the buttons there before Production.

Code: `services/release_announcement.py`, tests: `tests/test_release_announcement.py`.

## Template

Copy into `data/release_announcements/<VERSION>.md`. Keep the headings exactly.
Community part at most ~3,500 characters, technical part at most ~1,800 (Discord
embed limits; longer text is cut).

```markdown
# 🚀 GamerHQ Update: RCxx

## Community

One sentence: what this update is about.

🎮 **Area 1**
• What changed, in members' words.

🏆 **Area 2**
• What changed.

Anything members need to do? Otherwise: "Nothing to do on your side."
Found a bug or have an idea? Tell us in **need-support** or **suggestions**. 💜

## Technical

Version `x.y.z-rcN` · Host-only / with Skill update
• Fix or feature (#issue)
• Skills: Progression a.b.c, Event Manager a.b.c (or "unchanged")
• Database/permissions: unchanged / what changed
• Changelog: https://github.com/Duy-Phan96/GamerHQ/blob/main/CHANGELOG.md
```

## Writing rules

- English (the server language), friendly, short lines with bullets.
- Only things that are live in this release. Nothing about future plans unless the
  owner wants a teaser.
- No private data, member names, Discord IDs, server internals or security details.
- Release PR author writes it; the owner approves it in the preview before sending.

## Earlier releases

RC34 was live before this feature existed. Its text is in
[`1.0.0-beta.2-rc34.md`](../../data/release_announcements/1.0.0-beta.2-rc34.md) and
is posted manually by the owner once.
