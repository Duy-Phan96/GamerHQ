# RC17 dedicated Manage Voice — release candidate

## Accepted baseline and scope
- RC16 exact source f5ec1811eb8858b71310a3a068d225b2f5516aa1; active Staging sealed image sha256:a4e4c77191884440f3cc91b4d613d66e17cefb7eeb76a6978a78c56a816d6463, protected cutover 48338555906 PASS.
- Production remains RC14. RC16 import (0 ready / 8 unchanged / 0 conflicts / 0 review), existing Choose Your Games pin registration and repaired Public Events notification control accepted. Personal selection updates in place; preserve.
- RC16 information pin preview: Public Events REVIEW_REQUIRED (ambiguous existing messages); preserve. Temporary Voice in Guide rejected by owner as duplicate explanation; do not confirm old preview. No evidence that it was created.
- Owner requested dedicated manage-voice text channel in existing Voice Channels category, managed Temporary Voice pin with persistent Manage Voice action, and a short link from existing Guide. Preserve customized Guide; owner may explicitly edit its Voice section, not overwrite the entire customized text.
- PR #436 exact head aa9f22ac9f41a765fb44784e08b30d0319c895cc / tree 049e295003450c61aa3d7eca9107feaf91bf4511; offline 48345051723 PASS on Python 3.12 (2284 passed, 35 skipped), Python 3.14 (2282 passed, 37 skipped), Staging Access/RHEL/Web PASS. New candidate changes VERSION, CHANGELOG and this evidence record only.

## Gates
- Require exact RC17 source CI and protected public image export; sealed offline overlay using verified existing SDK 0.3.2 and Event Manager 0.1.5, unchanged package inventory. No new Skill release or migrations.
- New immutable controller generation must bind exact RC17 candidate and RC16 active fallback. Fresh capacity, backup, restore, rollback and separately protected prepare/cutover; never reuse RC16 authorization.
- Existing Staging is the fallback; no changes to Production until final focused acceptance and reviewed host-only update.

## Focused acceptance after protected activation
1. As server owner, /server pinned-messages → Review Voice Channel. Confirm only the verified existing Voice Channels parent and one new manage-voice text child. Reopen to confirm EXISTS; no duplicate, no category/generator/Skill room edits.
2. Review Information Pins → confirm only Temporary Voice if READY in new manage-voice. Public Events remains REVIEW_REQUIRED if ambiguous. Check exact managed pin and persistent Manage Voice button; Mavik opens existing authorized panel in a temporary room. No unrelated voice-function retest.
3. Existing Guide: edit only the Voice section through the managed editor if customized, preserving all other copy, button and message identity; use real channel mention. Verify fresh export includes the board and health has no newly introduced pending entries.
4. Record any intentionally skipped boards; no blanket setup, reconfiguration, or baseline retest. Production promotion only after acceptance.

Status: candidate preparation. No live operations authorized by this record.
