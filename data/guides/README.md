# #guide content

Since 2026-12-21 (owner decision) `#guide` holds **one** bot message: the main
**📘 GamerHQ Guide** from `services/community_structure_service.guide_text`. The bot
edits it in place on every start; it never posts feature guides as separate messages.

- Update `guide_text` in the same PR as any feature change it mentions (and the
  feature's own channel text, e.g. `#xp-progression`, `#applications`, `#choose-your-roles`).
- Keep it short (Discord allows 2,000 characters with full channel mentions and all
  minigames; tested in `tests/test_onboarding.py`). Details belong in
  the feature channel; common questions in `#faq` (`data/faq/faq.md`).
- English, member language, no internals. Only features that are live in the release.

`*.md` files placed here would again become separate `#guide` messages: do not add any.
Retired keys are listed in `services/feature_guides.py` (`RETIRED`).
