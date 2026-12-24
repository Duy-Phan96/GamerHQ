# Discord setup

## Install GamerHQ on your server

Use the GamerHQ application’s **Add App** link. Choose **Add to Server**,
select your server in Discord, and review the requested permissions. GamerHQ
uses the server where you open its commands. You do not need to copy a server
ID, create a bot token, or configure a database.

1. Open **`/server setup`** in the server you selected. The setup panel shows
   the available template and a separate **Skills** action.
2. For the **Gaming Community** starter layout, choose **Use Template** or
   **Resume Setup**. Check the preview and Full Report, then choose **Apply
   Template** to approve the listed changes. The completion summary shows
   progress and any items that need review. Reopen the preview to continue.
   After Core setup, choose **Review System Messages** in Server Templates.
   GamerHQ recommends the mapped public COMMUNITY/introductions channel and shows
   the current destination. Confirm to change only that native Discord setting;
   notification flags, Community rules/updates and existing messages are preserved.
3. To keep your existing layout or start with an individual Skill, choose
   **Skills** instead. Select an available Skill, review its status and
   choose **Review Enable**. Confirm to enable it for this server. Some Skills
   need additional permissions or configuration before they can run.
4. Return to **`/server manage`** for ongoing changes. **Optional Modules** has
   separate previews. Returning owners can reopen their current setup or
   manage Skills without applying a template.

Before applying the template, use **Host Permission Check** in `/server setup` or `/server manage`. It groups current server grants by core feature and offers a guild-bound Discord authorization link when required permissions are missing. Recheck after reviewing authorization; no role is modified by the check. If a permission check fails, read the preview or Skill status. For missing
server permissions, open **Server Settings → Roles**, select the GamerHQ
bot role and grant the named permission. For hierarchy, move the bot role
above the roles it manages. For channel overrides, review the affected channel
or its parent first. Where the preview offers a repair, review its scope and
confirm it. Reopen the preview or Skill status to recheck. Pin Messages, Manage Messages, Manage Server, Connect, Speak and Move Members are included in the Core permission contract. Administrator is excluded from the request.

This customer path applies where the shared application is available. Staging
pilot enrollment and deployment use the separate
[operations runbook](../deploy/staging/HOST_PROMOTION.md).

## Native Community Onboarding (optional)

After completing the Gaming Community template, enable Community once in Discord
**Server Settings → Enable Community → Get Started**. Select the existing
`rules` channel as the Rules channel and a private `staff-chat` (or equivalent)
as Community Updates. Review Discord's required safety settings and finish setup.
Do not grant Administrator to the bot simply for this step.

Then use **`/server manage` → Member Onboarding → Preview Native Setup →
Review Recommended Channels**. GamerHQ resolves public managed Core boards,
reviews the default channels and questions, and publishes them only after the
owner confirms. If Discord's minimum channel requirements are not met, review
the existing channel inventory; the bot does not widen permissions to qualify.
See [Member Onboarding](MEMBER_ONBOARDING.md) for manual fallback and recovery.

## Developer and self-hosted setup

1. Create a separate application/bot for development in the [Discord Developer Portal](https://discord.com/developers/applications). Keep its token private in `.env`; an OAuth client secret is not used by GamerHQ.
2. Enable **Server Members Intent** in the bot settings. The code uses default intents plus members and voice states; it does not enable the privileged Presence intent. **Message Content Intent** is optional and only needed for [#counting](MINIGAMES.md): the bot uses it when it is switched on here at startup, and runs without it otherwise.
3. Run `python -m tools.discord_install_link YOUR_APPLICATION_ID` and open the resulting Guild Install URL. This requests the reviewed Core permissions, including **Pin Messages, Manage Messages, Manage Server and temporary voice permissions**, and uses the bot and application-command scopes. Hosts that distribute the Developer Portal's default link should configure Guild Install with the same [Core permission list](PERMISSIONS.md#discord-install-and-capability-matrix). See [Discord bot authorization](https://docs.discord.com/developers/topics/oauth2#bot-authorization-flow).
4. Keep the Host bot role above the roles it manages. Open the Gaming Community preview in `/server setup` to see missing guild permissions, role hierarchy and effective destination access. Review channel-specific overrides and grant only the permission needed for an enabled feature. Existing installations can grant missing permissions to the actual bot role without deleting or reinstalling the bot. Granting it at role level also lets synced channels retain category sync, subject to their effective overwrites.
5. Set `DISCORD_TOKEN`, positive `GUILD_ID`, `CHOOSE_GAMES_CHANNEL_ID` and a separate `GAMERHQ_DB_PATH`. IDs are configuration, not example content; no live IDs are included in these docs.
6. Follow [local setup](SETUP.md). Starting `bot.py` is a real connection and command/resource reconciliation, not a dry run. Never run two copies against the same guild/database.
7. Run `/server health` and inspect missing resources. Reconcile existing resources first; owner setup creates only missing blueprint resources, and repair fixes known resources. See [production operations](PRODUCTION_OPERATIONS.md).
8. Verify that each support-gamerhq bullet opens its DEALS & SHOPPING channel. If a destination is missing, inspect health and run reconciliation and confirmed repair; do not manually paste raw IDs.
9. Verify role assignment, public/private LFG, voice ownership, suggestions and two-user ticket isolation using the [release checklist](../RELEASE_CHECKLIST.md). Check that ordinary users cannot see other tickets or Staff logs.

The shared GamerHQ application is the customer installation target. The
current Host still syncs slash commands only to its configured `GUILD_ID` and
owns a single database. Protected Staging verification requires exclusive
membership until the [multi-guild pilot](architecture/decisions/ADR-001-guild-tenancy.md)
is approved. An extra membership can block a subsequent promotion preflight.
A separate app, token and database are an option for a temporary isolated
rehearsal of the old Host. The template discovers and persists its game selector
on a fresh guild. Leave `CHOOSE_GAMES_CHANNEL_ID` unset for that setup.

Slash-command permissions restrict who can operate maintenance commands; they are separate from the bot's own Discord permissions. Missing hierarchy/permissions should be corrected explicitly instead of granting everyone broad access.

For `/server pinned-messages`, verify an owner/admin can select and preview a managed pin, while ordinary members and moderators without Administrator cannot edit it. Access is rechecked on components, modal submission and save. The editor only lists registered, bot-authored public boards with matching IDs/fingerprints and an existing pin; arbitrary pins and private tickets are excluded. See [managed message editing](MANAGED_MESSAGES.md).

## Partner feeds and bot groups

Owner Repair preserves News, Deals, Amazon, AI Tools and Germany-only Electricity, inserting **🎁・free-games** directly below Deals. Each public feed is read-only for normal members. Free Games is for free/free-to-keep offers (DealGecko); Gaming Deals is for discounted/commercial offers (Instant Gaming); Gaming News remains separate. Existing channel history, IDs, pins, buttons and customized content are preserved.

The Free Games adjacency rule takes precedence over older adopted absolute positions. If health reports an adopted-position conflict after repair, review the resulting order and adopt the intended positions again; unrelated channels retain their relative order.

Select installed bots through `/server manage` → Integrations. Confirmed guild
assignments in SQLite take precedence over environment/bootstrap values; the
legacy Instant Gaming identity remains a final fallback. DealGecko, Jockie Music and Pancake retain public
defaults in `config.THIRD_PARTY_BOTS`. Without a stored assignment, a positive
environment value overrides the default. Bootstrap configuration keys:

- `INSTANT_GAMING_BOT_ID`
- `DEALGECKO_BOT_ID`
- `JOCKIE_MUSIC_BOT_ID`
- `PANCAKE_BOT_ID`

Missing optional bots are warnings. GamerHQ uses exact configured/stored bot IDs, never a bot name. Reconciliation and generic repair use known member state; absent/uncached identities require owner review. Existing specialized integration repair can fetch an exact uncached identity. Health remains read-only.

Use `/server reconcile` to link existing **🎵 Music Bots** and **🤖 Gaming Bots** roles, owner setup if genuinely missing, then confirmed repair to enable hoist and assign known cached bot members. Health reports absent/uncached bots and unsafe permissions/hierarchy for owner review. Position groups below Staff/Admin and the bot ceiling; unrelated roles and their permissions stay unchanged.

Gaming Bots is a grouping role with no global permissions; it grants neither bot blanket private access. DealGecko gets explicit View, Send, Read History, Embed Links and Attach Files in Free Games and Gaming Deals. Gaming Bots also gets these rights specifically in Gaming Deals; the public category grants visibility without category-wide posting. Configure its external posting target manually; GamerHQ does not control its campaigns.

## Private Affiliate Stats

Reconcile existing **🔒 AFFILIATE STATS** and its purchases/buyer-ranking channels; owner setup creates genuinely missing resources. Repair moves known channels to the recorded category and restores private permissions without replacing IDs or touching unrelated STAFF channels. Repair uses the configured display names while preserving channel IDs.

Category permissions deny @everyone and unauthorized identities visibility, allow authorized Staff to view/read, and grant the verified Instant Gaming member the five posting/read/embed/attachment rights. GamerHQ retains the access needed for managed pins and health. Matching children inherit the category policy; legacy child-specific restrictions remain explicit where necessary. Gaming Bots and DealGecko receive no shared private grants.

Check `/server health`, repeat Repair to verify idempotency, then inspect using an ordinary member. Re-open Instant Gaming configuration and select **Purchase Notification → purchases**, **Buyer Ranking → buyer-ranking**. Until privacy/access acceptance, leave these external features disabled. Existing server-level Administrator permissions bypass channel denies: remove unnecessary broad permissions manually instead of making the channels public.

Repository audit found no runtime/config dependency on Carl-bot. It is not in the intended bot stack. A cached name match produces only a health warning; no code kicks any bot. After checking any live manual automations not represented in this repository, remove it manually: **right-click Carl-bot → Kick Carl-bot → Confirm**.

See [partner migration](PARTNERS.md), [Instant Gaming](INSTANT_GAMING.md) and [managed pin editing](MANAGED_MESSAGES.md).

## Streamer Hub beta

Keep both streamer flags false initially. Owner repair preserves existing channels/data and hides managed legacy choose-streamers. In an enabled Dev guild, manually assign the safe 🎥 Streamer role; stream-updates is the fixed read-only public target, while guide/commands are restricted to approved Streamers/staff. Public profiles, follower roles and custom notices are inactive. See [beta guide](STREAMER_HUB.md).

## Marketplace upgrade

Restart reviewed code, run `/server health`, then `/server reconcile`, then `/server repair` (preview and confirm). Existing category/channel IDs are reused for 🛍️ DEALS & SHOPPING and 🇩🇪・electricity. Verify the English Electricity pin and private ⚡ Compare Electricity Tariffs action; repeat Repair to confirm stable IDs. Customized legacy pins require owner editor review or Reset to Default. See [Marketplace migration](PARTNERS.md).
