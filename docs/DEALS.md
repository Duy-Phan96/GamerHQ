# Curated Partner Promotions

`/deals create` extends the existing deal group. Only the configured server's owner
or a member with Administrator may create/confirm. Moderator, helper, Streamer
and voice-owner roles alone do not qualify. Authorization is checked at the
command, modal and every button, including immediately before posting.

1. Choose Amazon, Instant Gaming, GoCDKeys or Other. Optionally supply a public
   HTTPS image URL in the command (attachments are not part of this phase).
2. Enter title/product, current EUR price, optional regular EUR price, verified
   affiliate/product HTTPS URL and optional note.
   Two more optional command fields for deals: `category` decides the channel (Games → `#gaming-deals`, the default;
   Anime, Headsets, Mouse & Keyboard, Controllers, Monitors and PC Parts → their own channels) and `ends` is the last day
   as `YYYY-MM-DD`, shown on the card. Both also decide what the app shows: see [below](#deals-in-the-app).
3. Review the private preview and its destination, then choose
   **Post Deal**, **Edit** or **Cancel**. No public post or DB write occurs on preview.
   Edit opens a new modal and invalidates the old confirmation. If that modal is
   dismissed or validation fails, start `/deals create` again. Sessions expire
   after five minutes; unfinished drafts do not survive a restart.

Prices accept decimal dots/commas with up to two decimal places, without currency
symbols or thousands separators. Current price may be zero. Optional regular price
must be positive and at least the current price. A rounded approximate percentage
is shown only for a genuine reduction; equal/missing regular prices show no discount.
GamerHQ does not invent/verify market prices or scrape Amazon, Instant Gaming or
GoCDKeys. The admin verifies supplied information and image usage before posting.

Public cards include partner-specific link buttons and neutral affiliate disclosure.
Amazon's existing general affiliate link remains unchanged; curated deals require
the actual product/affiliate link. Amazon regional domains and amzn.to/amzn.eu are
accepted, Instant Gaming and GoCDKeys require their respective domains. Other may
use a public HTTPS domain. Credentials, secret query parameters, local addresses,
IP literals, malformed/non-HTTPS URLs are rejected using the managed URL validator
plus partner restrictions. URLs are at most 512 characters. Links are not fetched
or redirect-verified; preview must be reviewed. See [GoCDKeys referral rules](GOCDKEYS.md).

The target uses only the persisted managed ID of the category's channel and is rechecked at
confirmation. No arbitrary destination, new channels, pins or changes to official
Instant Gaming posts. Free Games routing is unaffected. Public users cannot invoke
the editor or reuse another admin's session.

## Persistence and scope

The additive `curated_deals` table uses the existing DB and affiliate helper. Each
confirmed draft records its unique ID, guild/channel, actor, time, supplied metadata,
status and delivered message ID. Price metadata is stored as decimal strings;
discount is derived rather than duplicated. An atomic claim is written before send.
Double clicks, concurrent confirmation and replay of the same draft cannot send
twice, including after restart. A send timeout remains uncertain and is not retried
automatically: inspect Discord before making another draft. For DEAL, different new drafts are separate intentional posts. GIVEAWAY uses
a durable guild/normalized-URL claim shared with imports, even across new drafts.

`/deals manage`, post-publication edit/removal/expiry and analytics are deferred.
The Discord post stays after its last day. Stored message IDs provide a future
management foundation; this phase changes only unpublished drafts. Clicks and
conversions are not tracked. Runtime deal data stays private in the normal DB backup.

The Staff Command Guide includes `/deals` and uses managed pages under Discord's
2000-character limit. The original first-page mapping is retained. Repeated refresh
reuses page IDs; only confidently owned, mapped surplus pages can be retired.


## Deals in the app

`GET /public/v1/deals` ([public API](public-api.md)) lists what was posted with `/deals create` or `/deals import-gocdkeys`,
without giveaways and, for now, without Amazon links (owner 2026-12-29). A deal ends after its `ends` day (Berlin time), without
one after 14 days. Deleting the post in Discord removes it there too, if the bot is running at that moment. Deals from
before this change count as Games. Nothing is posted twice because of it: the delivery claim stays.

**18+** (owner 2026-12-31): the app is rated 12 and may only show matching ads. Set `adults_only` to True in `/deals create` or
`/deals import-gocdkeys` (there for all pasted links) for games and products rated 18. The deal is posted in Discord as usual, but the
interface leaves it out. The preview says which of the two applies; the bot cannot know the rating itself. Deals posted before
this option existed are left out too, because nobody decided about them. A posted deal cannot be marked afterwards: delete its post,
then the interface drops it.

## GoCDKeys link batches

For partner-dashboard links without manually entered prices, use
`/deals import-gocdkeys`. It shares authorization, managed target, URL validation,
SQLite table and at-most-once send helper with this editor. Its deterministic URL
claim additionally prevents duplicate imports across sessions/restarts. Import
metadata identifies `workflow=import-gocdkeys`; Amazon/Instant Gaming curated
cards and official bot posts are unaffected. Prior GoCDKeys curated records are
also checked before importing. For DEAL, `/deals create` remains an intentional per-draft
posting flow: it does not become a global URL deduplicator, so simultaneously
creating a separate curated draft for the same product is outside import dedupe.
See [manual import](GOCDKEYS.md#manual-batch-import) for exact URL/referral rules,
preview/title editing and Codex-assisted paste preparation.

## Giveaways (shared editor)

Use `/deals create partner:gocdkeys promotion_type:GIVEAWAY` (or Amazon,
Instant Gaming, Other). The existing `/deals` entry point is retained for compatibility;
`promotion_type` selects DEAL (default) or GIVEAWAY. This is one shared promotion
editor/delivery system, not an automatic giveaway engine.

The giveaway modal asks for title, optional prize, optional end date (include the
timezone), verified HTTPS URL and optional note. An image remains an optional command
argument. Empty prize/end date are omitted. No values are scraped or invented.
Review the private preview → **Post Giveaway**, **Edit**, or **Cancel**.
Confirmed giveaways contain a short announcement, **🎁 Enter Giveaway** link and
neutral referral disclosure; no automatic entry, winner selection or expiry.

Targets are fixed persisted IDs: DEAL → the channel of its category (gaming-deals by default); GIVEAWAY → giveaways.
Missing mappings/permissions stop publication; neither flow creates or modifies
channels, pins, existing posts, permissions or notification roles. Existing giveaway
board functionality remains intact. Giveaways require only their own target channel.
GoCDKeys giveaway links retain all supplied referral/creator/unknown parameters
exactly after outer whitespace trimming. Domain/HTTPS/credential safety checks still
apply; unlike product links, giveaway referrals are not rewritten or forced to match
the configured product referral. The owner must verify the supplied legitimate link.
Giveaway URL claims survive restart and block duplicate/uncertain sends across
manual creation and imports. Do not clear records to force another attempt.
