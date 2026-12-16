# Bot posts

One-off posts (for example a feature launch) that the bot offers to the server
owner after the next deployment. The owner sees a preview in the private Staff
`server-log` and presses **Send** or **Skip**. Nothing is posted without that.

```markdown
---
channel: announcements
expires: 2027-01-31
---
# 🎉 Title

## Community
Text for members. {guide} becomes a channel link.

## Technical
Optional short technical part.
```

- `channel`: `announcements`, `general`, `guide` or `community-events`.
- `expires` (required): after this date the post is no longer offered.
- File name without spaces, for example `2026-12-xp-launch.md`.
- Release announcements live in `data/release_announcements/<VERSION>.md` instead.
