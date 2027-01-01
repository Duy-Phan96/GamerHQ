# Managed pinned message editor

`/server pinned-messages` is available to the server owner and administrators. Moderator permissions alone do not grant access. All menus, modal submissions and saves recheck access. Menus expire after ten minutes; reopen the command after a restart or expiry.

## Supported boards

The editor uses existing GamerHQ message/channel mappings, bot ownership and a stored content fingerprint. It never lists arbitrary user/admin pins or private ticket messages. Confirmed setup/repair registers supported canonical boards using existing managed-message keys; reconciliation links existing IDs.

| Channel | Managed messages |
| --- | --- |
| support-gamerhq | Benefits Overview |
| amazon (shown as headset-deals) | Headset Deals |
| anime-deals | Anime Deals |
| tech-deals (shown as pc-parts-deals) | PC Parts Deals |
| setup-deals (shown as mouse-keyboard-deals) | Mouse & Keyboard Deals |
| controller-deals | Controller Deals |
| monitor-deals | Monitor Deals |
| electricity (shown as random-coupons) | Random Coupons |
| gaming-deals | Gaming Deals |
| gaming-news | Gaming News |
| free-games | Free Games |
| ai-tools (shown as ai-news) | AI News |
| welcome | Welcome |
| choose-your-roles | Profile Settings, Gaming Setup, Interests & Notifications, Missing something? |
| guide | Guide, with **Translate** |
| suggestions | Suggestions |
| need-support | Need Support |

Dynamic game selectors, generated command inventories, LFG dashboards and private tickets retain their existing feature-specific management flows. This command edits existing healthy pins; it does not create arbitrary channel messages.

## Edit and save

1. Open `/server pinned-messages` and select a channel.
2. Select a message if the channel has several. A single managed message opens automatically. Each board has its own stable key and draft; the UI also supports multiple registered boards sharing a channel.
3. Choose **Edit Content** for ordinary Discord Markdown. Newlines, headings, emphasis, lists, code, mentions and URLs are preserved verbatim. No placeholder markup is interpreted. The limit is 2000 Discord characters; emoji can consume two character units. Empty or oversized content is rejected before saving.
4. Choose **Manage Buttons** to add a Link or an allowlisted Action, select a button, edit its label/emoji, remove it, toggle enabled/disabled, or move it up/down. To change type, remove it and add the desired type. Button order is row-major, with at most 25 buttons (five per row). Labels have at most 80 Discord characters.
5. Choose **Preview** or **Save**. Both show the complete draft and inert buttons, followed by the target channel, board label and **Save Changes / Back / Cancel**. Preview buttons do not open URLs or trigger tickets. Link destinations can be reviewed in the button edit modal.
6. Choose **Save Changes** to edit the existing message in place. Its channel, message ID and current pin are preserved. Mentions render without notifying members. **Back** returns to editing; **Cancel** discards the unsaved session. Returning to channel selection also discards that draft.

Link buttons require a valid HTTPS URL, at most 512 characters, with no embedded login credentials or secret query/fragment parameters. Do not paste tokens or private data into public content or URLs. Buttons are separate structured configuration, never callback code embedded in Markdown. Use Unicode emoji or custom emoji from this server that the bot can use.

Action choices are limited to the board's existing registered handler:

| Board | Action |
| --- | --- |
| Electricity | `ELECTRICITY_REQUEST` |
| Need Support | `CREATE_SUPPORT_TICKET` |
| Suggestions | `SUBMIT_SUGGESTION` |

Each action can occur once on its board. Other boards support Link buttons. Existing ticket-source checks and persistent callback IDs continue to apply, including after restart. Removing/disabling an action removes/disables that public entry point until restored.

## Defaults, repair and recovery

Saving marks the complete body/button configuration customized in private SQLite. Startup, sync-support and confirmed `/server repair` preserve it. Default boards continue to receive generated changes. Customized navigation links must be reviewed after channels change; automatic refresh intentionally preserves the saved body.

**Reset to Default** shows generated defaults and asks for **Confirm Reset**. Only confirmation replaces the customized body/buttons with the latest defaults and returns the board to normal generated updates. Cancel does not reset anything.

Concurrent edits use versions: when another admin or a default refresh changes the record, saving an older draft is rejected. Reopen the editor and apply the intended changes to the latest version. Earlier menus/previews in the same session stop accepting actions when you move to a newer screen.

If Discord delivery fails after confirmation, canonical changes and metadata audit are already saved; the error explicitly reports unconfirmed delivery. Check permissions, run `/server health`, then inspect pending delivery before using the existing editor/recovery path. Generic repair preserves pending or uncertain messages for manual review. Do not repeatedly confirm an old draft. Pending/invalid/unpinned boards are excluded from editing. Unknown fingerprints or conflicting mappings require manual review and are not overwritten by the editor. A pending partner migration must be completed before editing partner boards.

If Discord definitively rejects the payload as invalid (HTTP 400), the previous canonical configuration is restored and a rejection audit entry is recorded. Reopen the editor to correct the draft; the rejected version cannot be saved again from the old confirmation.

Health reads registry state without changing it. Default health uses fast DB/config/cache checks; **Details** adds message ownership, fingerprints, pins, button configuration/action IDs and duplicate inspection. Customized headings are healthy. Mapped-message reconciliation uses exact IDs; missing mappings and explicit duplicate checks share a bounded channel snapshot. Incomplete discovery requires review. Only confirmed setup may create a genuinely missing message after candidate inspection; repair, editor saves and resets never recreate messages. See [scan limits and diagnostics](PRODUCTION_OPERATIONS.md#responsive-scans-and-performance-diagnostics).

The private audit table records actor, channel, stable key, content/buttons changed flags, time and before/after hashes. It does not store full edited content or URLs in audit entries. Keep the runtime database and backups out of Git; run only one bot instance against a guild/database.

Retired energy/course/finance boards are excluded from editing after migration. Historical custom content and audit records remain stored. Custom legacy messages are left untouched for MANUAL_REVIEW; their old ticket actions cannot create new requests. See [partner migration](PARTNERS.md).

Current default partner copy is English, including Electricity. Repair refreshes generated defaults in place and preserves customized text/buttons. To adopt the English wording on a customized board, preview and confirm Reset to Default; the existing message ID stays unchanged.

The support-gamerhq overview explains direct support and support through partner/deal links; the separate direct-support board is retired. Existing custom copy stays saved until an explicit Reset to Default. The old overview heading can be recovered in place if its registry is missing.

## Developer contract: adding or changing a managed pin

This is the canonical pin architecture document; there is no separate PINNED_MESSAGES.md.
Start in [server_service.py](../services/server_service.py), then the feature service
that supplies its default text and existing setting key.

1. Resolve/persist the owning channel using the feature's ID mapping. Keep canonical
   default copy in that feature service; do not copy it into the command callback.
2. Reuse upsert_fixed_message with a stable setting_key, pin=True, the feature view
   and a narrow recover_match for known bot-owned content. It fetches the stored
   message, can search pins/recent history for recovery, updates in place and stores
   a replacement ID for a genuinely deleted message. API failures are not proof
   that the message is absent. Unrelated user/moderator/bot pins must survive.
3. For an editable public board, add its label, channel-setting key and allowed
   actions to managed_message_service.specs. That layers canonical content/buttons,
   versions, hashes, customized/pending state and audit onto the same message ID.
   Fixed private notices may use the shared helper without entering the public editor.
   Register canonical non-editor boards in `managed_message_service.canonical_boards`,
   reusing the feature renderer and expected channel/key. Both global duplicate
   audit and health consume this registry; active editor records enter automatically.
   Do not register per-event posts, user content or private ticket transcripts.
4. Hook the feature's authorized setup/repair/sync and existing startup refresh as
   appropriate; health only inspects. Repeated execution must not create duplicate
   managed pins. Use the feature lock for non-editor fixed-message concurrency;
   registered editor boards share per-key locks with saves.
5. Test repeat sync, missing/deleted message, failed fetch, custom content, concurrent
   edits and preservation of unrelated pins. Reuse test_managed_messages.py and the
   affected feature tests; do not connect to Discord for routine validation.

Instant Gaming reuses partner_message:<guild>:instant_gaming for Deals and uses
instant_gaming_message:<guild>:<name> for its other feeds. Purchases/Buyer Ranking
are private fixed notices, not public editor boards. See [IG](INSTANT_GAMING.md).
The requested Deals feed default differs from the older affiliate copy; its existing
affiliate button remains. Unknown duplicate-looking pins are reported for manual
review rather than blindly removed.

Game selectors and LFG dashboards have specialized message lifecycles; reuse those
feature renderers instead of registering every generated message in the pin editor.

Free Games uses `partner_message:<guild>:free_games` with Markdown/buttons/preview/save/reset and custom-content persistence. Its default has no affiliate text. Private purchases/buyer-ranking retain their old internal IG keys but now live in AFFILIATE STATS.

## Lost runtime mappings and duplicates

The shared helper now performs exact-body recovery even without a feature-specific recovery filter. Multiple matching messages require manual review; it no longer picks the first. `/server message-duplicates` scans the complete canonical registry; optional `managed_key` limits the scan. Review shows candidate metadata and recommends the valid stored mapping before age. Every pair needs an explicit keep/remove choice; Skip/Cancel preserve unresolved groups. LFG, game selectors and generated guides participate in the audit without becoming editable in the pin editor. See [reconciliation and migration](DATABASE_MIGRATION.md) for scan limits, reference checks and whole-DB recovery.

## Managed Rules

The existing mapped read-only Rules channel is a managed board with its text and
the fixed **Translate** button, which the bot adds at the start. The
owner uses **Review Rules** under `/server pinned-messages` to preview a new
publication, safe registration or interrupted delivery. A manual Rules message
is preserved until the owner verifies the official Host pin and independently
removes the obsolete message in Discord. Owner/admin edits and guild-bound JSON
export/import reuse the standard editor. New Gaming Community templates include
Rules; no native Discord screening or onboarding settings are changed. See the
[Phase 2 lifecycle and acceptance guide](development/MANAGED_RULES_PHASE_2.md).

Applications boards registered before **Join as a Streamer** existed keep their stored buttons. Opening **Managed Messages** upgrades only the stored defaults (database, no Discord edit); **Reset to Default** → **Confirm Reset** then adds the Streamer button and text to the existing message. The same applies to a newer default text (2026-12-24: benefits for streamers).
