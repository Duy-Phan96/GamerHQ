# Feature guides

Each `NN-key.md` file here is one bot-owned message in the public `#guide` channel
(after the main GamerHQ Guide). On every start the bot creates missing guides and
edits changed ones in place; it never posts a duplicate. See
[release announcements and guides](../../docs/development/RELEASE_ANNOUNCEMENTS.md).

- The first line `# <emoji> <Title>` identifies the message: keep it stable.
- At most 1,900 characters (Discord limit is 2,000).
- `{channel-name}` becomes a channel link, `{progression-board}` the Progression board. A channel that does not exist yet shows as plain `#channel-name`; the guides refresh when the channel is created.
- English, member language, no internals. Only features that are live in the release.

The FAQ is not a guide: it lives in its own `#faq` channel (`data/faq/faq.md`, owner 2026-12-20).
Retired guide keys are listed in `services/feature_guides.py` (`RETIRED`); their old message is deleted once.
