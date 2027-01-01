# GamerHQ roadmap and live status

_Last updated: 2027-01-01 · Production `1.0.0-beta.2-rc75` (release) · develop `1.0.0-beta.2-dev`_

**Read this first.** This is the short, current view of the project: what is live,
what is being built and what comes next. Detailed history, evidence and the launch
register live in the [product roadmap](development/GAMERHQ_PRODUCT_ROADMAP.md);
individual work lives in GitHub issues and PRs. When this file and GitHub disagree,
GitHub (code, PRs, tags) wins: fix this file.

**Keep it current** (rule in [AGENTS.md](../AGENTS.md#documentation-and-release-communication)):
update this file in the same PR that starts, finishes, merges, releases or drops a
feature, and on every Production release. Change only the affected rows; move
released items to *Live*.

## Live in Production

| Release | Date | What members got | Notes |
| --- | --- | --- | --- |
| RC75 `1.0.0-beta.2-rc75` | 2026-12-31 | New Streamer Card, `#streamer-setup`, `#streamer-clips`; event voice visible, entry only for players; Delete Member Data and 14-day backups; `Anzeige · Ad` on partner posts; hidden achievements only on the server; First Game for earlier picks; shorter way home in the Monster Hunt; past events, monster and deals for website and app; built but off: private messages by topic | Progression 0.8.1 on RC74; **Apply Template** and **Private Achievements** done 2026-12-31; [snapshot](development/RC75_RELEASE_SNAPSHOT.md) |
| RC74 `1.0.0-beta.2-rc74` | 2026-12-29 | Weekly electricity offer with a 10 € voucher in `#random-coupons`, posting rights for the Awin bot, pinned rules in `#counting` follow new texts again | Host-only on RC73; needs **Apply Template**; [snapshot](development/RC74_RELEASE_SNAPSHOT.md) |
| RC73 `1.0.0-beta.2-rc73` | 2026-12-29 | Monster Hunt adventures, potions and nets; the bot joins `#counting` more often; new daily; gaming-specific deal channels; **Message** on member cards; game links on event cards; faster website answers; built but off: **Say Hi**, **Follow**, translator Skill | Translator Skill 0.1.0 new on RC72, off; needs **Apply Template**; [snapshot](development/RC73_RELEASE_SNAPSHOT.md) |
| RC72 `1.0.0-beta.2-rc72` | 2026-12-29 | **Last Date** for recurring events; **Join** and **Apply** wait instead of failing; staff: game chats in bulk finish and stay in order; built but off: invite link per streamer, weekly team report, translator channel | Skill upgrade Event Manager 0.1.17 on RC71; [snapshot](development/RC72_RELEASE_SNAPSHOT.md) |
| RC71 `1.0.0-beta.2-rc71` | 2026-12-28 | New applications ping the owner; event applications are sent with one click less; `#streamer-schedule` names the right weekday; staff: **Move Conversation** by right-click; website applications without membership are built but off | Host-only on RC70; [snapshot](development/RC71_RELEASE_SNAPSHOT.md) |
| RC70 `1.0.0-beta.2-rc70` | 2026-12-28 | **Add Player** puts players into an event directly, without an invitation; **Apply as Streamer** opens its form again; staff: status per area in `/server manage`, Self-Test covers the feature channels | Skill upgrade Event Manager 0.1.16 on RC69; [snapshot](development/RC70_RELEASE_SNAPSHOT.md) |
| RC69 `1.0.0-beta.2-rc69` | 2026-12-28 | Texts in all DEALS & SHOPPING channels also with a long history, archived PatchBot games come back, Say Thanks achievements in their own group without XP, boost goals with their reason | Host-only on RC68, **Apply Template** and **Review Compact Catalog** needed; [snapshot](development/RC69_RELEASE_SNAPSHOT.md) |
| RC68 `1.0.0-beta.2-rc68` | 2026-12-26 | DEALS & SHOPPING by topic, **Get Link** and `/roll` for Coin & Dice, a monster hit every hour, number of hidden achievements and a private message for a find, readable event chat descriptions, achievement list for the website | Host-only on RC67, **Apply Template** needed; [snapshot](development/RC68_RELEASE_SNAPSHOT.md) |
| RC67 `1.0.0-beta.2-rc67` | 2026-12-25 | Clearer `#event-calendar` with a **Details** button per event; event chats accept a readable description (written by the next release) | Host-only on RC66; [snapshot](development/RC67_RELEASE_SNAPSHOT.md) |
| RC66 `1.0.0-beta.2-rc66` | 2026-12-25 | Website: My GamerHQ loads faster, Top 100 for signed-in members, event hosts and players; clearer `#donations` text | Host-only on RC65; [snapshot](development/RC66_RELEASE_SNAPSHOT.md) |
| RC65 `1.0.0-beta.2-rc65` | 2026-12-25 | 🗳️ Game Night Vote in `#discussions`, **Follow us** buttons, monsters leave after 2 to 3 hours with a countdown, 15 minigame achievements, `#guide` explains each chat | Host-only on RC64; [snapshot](development/RC65_RELEASE_SNAPSHOT.md) |
| RC64 `1.0.0-beta.2-rc64` | 2026-12-24 | 🎮 Every library game selectable for events with search, **Other Games** and **Party & Chill**; own `#streamer-guide`, welcome for new streamers and streamer voice; event buttons answer at once | Host-only on RC63; [snapshot](development/RC64_RELEASE_SNAPSHOT.md) |
| RC63 `1.0.0-beta.2-rc63` | 2026-12-24 | 🎲 Coin & Dice in `#coin-and-dice`, streamers can edit their own Streamer Card on the website (Web API) | Host-only on RC62; [snapshot](development/RC63_RELEASE_SNAPSHOT.md) |
| RC62 `1.0.0-beta.2-rc62` | 2026-12-24 | 🐲 Monster Hunt in `#monster-hunt`, **Make Private** / **Make Public** for temporary voice rooms, members who left the server leave their events, Top 100 Legends and news in the Web API | Host-only on RC61; [snapshot](development/RC62_RELEASE_SNAPSHOT.md) |
| RC61 `1.0.0-beta.2-rc61` | 2026-12-24 | Every event gives 50 XP, hidden achievements are not posted publicly, collab search cards in `#streamer-lounge`, new channels become default channels again, languages, Dailies and XP history in the Web API | Host-only on RC60; [snapshot](development/RC61_RELEASE_SNAPSHOT.md) |
| RC60 `1.0.0-beta.2-rc60` | 2026-12-24 | Counting follows the owner's feedback (no fixed end, same number twice is a mistake, rules posted daily); old LFG roles removed, rank steps IV–I | Host-only on RC59; [snapshot](development/RC60_RELEASE_SNAPSHOT.md) |
| RC59 `1.0.0-beta.2-rc59` | 2026-12-24 | No daily XP limits, Say Thanks on member cards and profiles, languages and game on events, 🎲 MINIGAMES with Counting, Top 100 Legends | Host-only on RC58; [snapshot](development/RC59_RELEASE_SNAPSHOT.md) |
| RC58 `1.0.0-beta.2-rc58` | 2026-12-24 | For the website gamerhq.app: own achievement collection, links to game channels, weekly game night vote with the result in `#staff-suggestions` | Host-only on RC57; [snapshot](development/RC58_RELEASE_SNAPSHOT.md) |
| RC57 `1.0.0-beta.2-rc57` | 2026-12-24 | Welcome post for new members (owner switch), no level cap, buttons in the pinned posts of #discussions and #hobbies | Skill upgrade Progression 0.8.0 on RC56; [snapshot](development/RC57_RELEASE_SNAPSHOT.md) |
| RC56 `1.0.0-beta.2-rc56` | 2026-12 | Connection for the public website gamerhq.app: sign-in, profile, events, requests, member cards, looking for players; off until the owner switches it on. Many choices saved together are faster | Host-only on RC55; [snapshot](development/RC56_RELEASE_SNAPSHOT.md); [server steps](WEBSITE_SERVER.md) |
| RC55 `1.0.0-beta.2-rc55` | 2026-12-23 | Fix: Event Manager health no longer stuck on a deleted event whose chat channel is gone | Host-only on RC54; [snapshot](development/RC55_RELEASE_SNAPSHOT.md) |
| RC54 `1.0.0-beta.2-rc54` | 2026-12-23 | Fix: events no longer stuck after a bot restart; no private #my-events channels (the My Events button stays); `/server manage` opens reliably; #bot-log works with the Staff role | Host-only on RC53; [snapshot](development/RC54_RELEASE_SNAPSHOT.md) |
| RC53 `1.0.0-beta.2-rc53` | 2026-12-23 | Fix: channel checks work again with Discord's new channel types; event cards work again while one event is out of sync and show why an action failed | Host-only on RC52; [snapshot](development/RC53_RELEASE_SNAPSHOT.md) |
| RC52 `1.0.0-beta.2-rc52` | 2026-12-22 | Clearer channel layout (one #events), Join once for recurring events, Say Thanks in fixed meeting places and event chats, release by approval | Skill upgrade Event Manager 0.1.15 on RC51; [snapshot](development/RC52_RELEASE_SNAPSHOT.md) |
| RC51 `1.0.0-beta.2-rc51` | 2026-12-22 | XP tuning, rank steps IV–I, role sorting fixed, old LFG roles removed | Host-only on RC50; [snapshot](development/RC51_RELEASE_SNAPSHOT.md) |
| RC50 `1.0.0-beta.2-rc50` | 2026-12-21 | Team and Rank headings in the profile, Other Games under Games | Host-only on RC49; [snapshot](development/RC50_RELEASE_SNAPSHOT.md) |
| RC49 `1.0.0-beta.2-rc49` | 2026-12-21 | Longer profile dividers (one row each) | Host-only on RC48; [snapshot](development/RC49_RELEASE_SNAPSHOT.md) |
| RC48 `1.0.0-beta.2-rc48` | 2026-12-21 | Apply Template clickable for profile role colours/order | Host-only on RC47; [snapshot](development/RC48_RELEASE_SNAPSHOT.md) |
| RC47 `1.0.0-beta.2-rc47` | 2026-12-21 | Profile role groups fixed (no group colours, dividers sorted), Cleanup Roles for old LFG and archived-game roles | Host-only on RC46; [snapshot](development/RC47_RELEASE_SNAPSHOT.md) |
| RC46 `1.0.0-beta.2-rc46` | 2026-12-21 | Rules with small headings (no gap); owner: **Update Server** shortcut, Back buttons, consistent button words | Host-only on RC45; [snapshot](development/RC46_RELEASE_SNAPSHOT.md) |
| RC45 `1.0.0-beta.2-rc45` | 2026-12-21 | `#📅・event-calendar` and public events in Discord's event list; roles grouped under divider roles in the profile; Rules **Reset to Default** brings the new rules | Host-only on RC44; [snapshot](development/RC45_RELEASE_SNAPSHOT.md) |
| RC44 `1.0.0-beta.2-rc44` | 2026-12-21 | `#guide` links to SUPPORT/Marketplace channels; `#server-promotion` created; thank-you post for every boost; friendlier default rules | Host-only on RC43; [snapshot](development/RC44_RELEASE_SNAPSHOT.md) |
| RC43 `1.0.0-beta.2-rc43` | 2026-12-21 | `#guide` is one message; 💜 SUPPORT GAMERHQ (boosters, votes, donations later); boosters get 2,500 XP + VIP; all achievements in `#xp-progression`; Warhammer 40,000 grouped; recruitment confirm shows progress | Host-only on RC42; without #688; [snapshot](development/RC43_RELEASE_SNAPSHOT.md) |
| RC42 `1.0.0-beta.2-rc42` | 2026-12-21 | Same as RC41; `#faq` gets its FAQ text (the RC41 image lacked it) | Host-only fix on RC41; [snapshot](development/RC42_RELEASE_SNAPSHOT.md) |
| RC41 `1.0.0-beta.2-rc41` | 2026-12-21 | Own read-only `#faq` in START HERE, cleaner `#guide`, `#looking-for-group` retired (ask in `#gaming-chat`), Event Managers look after all events; staff: hidden game chats move to a staff-only 📁 Game Archive, Cleanup Roles preview fixed | Host-only on RC40; [snapshot](development/RC41_RELEASE_SNAPSHOT.md) |
| RC40 `1.0.0-beta.2-rc40` | 2026-12-20 | 144 PatchBot games in 🎮 Games A–D / E–L / M–R / S–Z, event co-hosts, sent announcements editable with real @mentions, event cards without ID footer, `#streamer-lounge` welcome post; staff: Cleanup Roles for hidden games and duplicate moderator roles. Includes RC39 (`#guide` cleanup, FAQ) | Host-only release on RC38 (RC39 never activated); [snapshot](development/RC40_RELEASE_SNAPSHOT.md); [announcement](../data/release_announcements/1.0.0-beta.2-rc40.md) |
| RC39 `1.0.0-beta.2-rc39` | 2026-12-20 | Tidy `#guide`: real channel links instead of `{placeholders}`, short main guide, ❓ FAQ; LFG/Create Event texts explain that Event Managers run events | Prepared, never activated; shipped in RC40; [snapshot](development/RC39_RELEASE_SNAPSHOT.md) |
| RC38 `1.0.0-beta.2-rc38` | 2026-12-20 | Events run by the team (Suggest an Event), event cards in local time with description and informative Details, Join Voice for players, reminder DMs with on/off, voice channel per event, `#event-announcements`, event copy in the game channel; Streamer area (calendar, events, cards, lounge, Apply as Streamer); Dailies; more achievements | Host-only release on RC37; [snapshot](development/RC38_RELEASE_SNAPSHOT.md); [announcement](../data/release_announcements/1.0.0-beta.2-rc38.md) |
| RC37 `1.0.0-beta.2-rc37` | 2026-12-18 | My Progression without grey buttons, complete Recent XP, `/profile member` shows the member card | Progression 0.7.0; [snapshot](development/RC37_RELEASE_SNAPSHOT.md) |
| RC36 `1.0.0-beta.2-rc36` | 2026-12-17 | Member cards without footer, other bots grouped as 🛠️ Server Bots, one Moderator role, `#gaming-chat` reminder post, `#suggestions` in START HERE, distinct channel emojis; staff: Edit before Send for post previews (technical part staff-only), Progression board in private `#leaderboard` | Host-only release on RC35; [snapshot](development/RC36_RELEASE_SNAPSHOT.md); [announcement](../data/release_announcements/1.0.0-beta.2-rc36.md) (includes RC35 text) |
| RC35 `1.0.0-beta.2-rc35` | 2026-12-17 | XP for voice/chat/events, ranks Bronze … Legend for everyone, `#xp-progression`, My Progression (rank, XP by source, recent XP, achievements), Say Thanks, automatic member cards, hobby roles, forums `discussions`/`hobbies`, `#gaming-chat` with daily find-teammates post, grouped member list, clearer rules/welcome/guide texts | Progression 0.5.0, Event Manager 0.1.13 via reviewed Skill upgrade; [snapshot](development/RC35_RELEASE_SNAPSHOT.md); [announcement](../data/release_announcements/1.0.0-beta.2-rc35.md) |
| RC34 `1.0.0-beta.2-rc34` | 2026-12-16 | Event deletion without 10003 error, Unicode game initials, clear invitation DM feedback, Server Health dashboard, Awin connect fix | Host-only release on RC33; [snapshot](development/RC34_RELEASE_SNAPSHOT.md); [announcement](../data/release_announcements/1.0.0-beta.2-rc34.md) |
| RC33 `1.0.0-beta.2-rc33` | 2026-12-13 | Event Voice join and lifecycle, private profile, game range navigation, Manage Voice guidance | Event Manager 0.1.12 |

Also live: games and role selector, per-game channels, LFG/events with Event Manager
Skill, temporary voice, onboarding, support tickets, marketplace, Applications,
Official Events, Rules board, XP & Progression Skill 0.3.0 (enabled; XP for voice
with others, events/LFG, first game, boosting).

## Product focus (owner 2026-12-17)

- **Events are run by the team.** Owner, admins and event managers create events.
  Members no longer create public events themselves; they are nudged to **suggest**
  an event (ideally a recurring one). No "unlock event creation by level".
- **Streamer Hub is one of GamerHQ's main marketing points.** Every partner streamer
  gets a recurring slot to play and talk with the community. Streamers do not create
  events directly: they fill in a template, admins review it, an event manager
  creates the event and the streamer then owns it. Event voice works as today: no
  voice channel while nobody is there, a temporary voice on the first join.
- **Target:** Events V2 + Streamer Hub finished and tested on Staging before
  2026-12-21; the owner starts contacting smaller streamers that week.

## In progress

| Package | Feature | Issue / PR | State | Next step |
| --- | --- | --- | --- | --- |
| UX | **Admin UX simplification** steps 3 and 4: status per area in `/server manage`, old repair panel removed ([plan](#admin-ux-simplification), [menus](ADMIN_MENUS.md)) | #899, #904 | Live with RC70 | Owner feedback |

### In develop (next release)

- **Looking for players in the game's channel** (owner 2026-12-30), [rules](public-api.md#looking-for-players-in-discord): the bot side is built, Staging check open. Visible once the website tells members about it and sends `discord`; `#guide` and `#faq` get a line then.
- **`/looking-for`** (owner 2027-01-01): start the search in Discord, also for every game on Steam without its own role, [rules](public-api.md#looking-for-players-in-discord). Staging check open. Next: the same Steam games on the website.
- **Messages on the phone about searches**, for the app, straight through Google (owner 2026-12-31), [rules](public-api.md#messages-on-the-phone): the bot side is built and off. Before Production: privacy text, Firebase project and key on the server, one test with a real phone.
- **Leaderboards frozen** (owner 2026-12-30), [details](#top-100-legends). Staging check passed 2026-12-30, ready for the release.
- **Dailies: 2 messages instead of 10** (owner 2026-12-30), [details](skills/progression.md#dailies-host-2026-12-17). Staging check passed 2026-12-31, ready for the release.
- **Monster Hunt**: trips of 1 to 12 hours, throwing knives, separate **Bag**, 8 more monsters (#968) and **History** (#977). Staging check passed 2026-12-31, ready for the release.
- **Event length, repetition and streamer events for the website** (#964) and **follows end when a member leaves** (#965). Ready for the release.
- **Translator**: only display name and picture (#969), search in the language list (#972). Staging check passed; the translator stays off in Production.
- **No own role per streamer, Follow on the Streamer Card** (#970, #973). Staging check passed 2026-12-30; needs **Apply Template**.
- **Say Hi and Follow frozen on normal member cards** (#975). Staging check passed 2026-12-31, ready for the release; **Follow Streamers** stays off in Production.
- **More hobbies and hobby text channels** (#978). Staging check passed 2026-12-31, ready for the release; needs **Apply Template**.
- **Translate button under #guide and #rules** (#980), German only. Staging check passed 2026-12-31, ready for the release.
- **Friend links** (#989, owner 2026-12-30), [details](FRIEND_LINKS.md): every member gets an own invite link and sees how many friends joined and stayed. The bot side is built and off. Staging check passed 2027-01-01 (switch, own link, achievement list); a real join needs an account that was never on the server and is covered by automated tests. Before it is turned on in Production: the area and the privacy text on the website. `#guide` and `#faq` get a line when it is turned on.
- **Month in review and link to the event card for the website**, [rules](public-api.md#month-in-review): the bot side is built, Staging check open.

Everything up to #961 is in RC75.

Bot side live, open in the website and app projects: Top 100 Legends in the app.

### Shipped in RC38 (2026-12-20)

Events V2, Events V2 polish, Streamer area, Dailies, more achievements, new channels as
onboarding defaults and `#support-gamerhq` retirement shipped in RC38 (Host-only on
RC37, which already brought Progression 0.7.0, Recent XP and the My Progression fix).
After activation the owner maps the Event Manager role, runs `/lfg streamer-hub-setup`,
opens Streamer applications and resets the Applications board once (see the
[RC38 snapshot](development/RC38_RELEASE_SNAPSHOT.md)). Reminder DMs are tested on
Production with a private test event (the Staging pilot blocks all bot DMs).

## Next

| Order | Feature | Issue / PR | State | Notes |
| --- | --- | --- | --- | --- |
| 1 | **Applications that reach the team** (owner 2026-12-28): one ping per new application; website applications without membership, with e-mail or Discord as contact | #913 | Live with RC71; applications without membership are on in Production since 2026-12-28, 23:33 Berlin | Wanted before the first streamer post on 2026-12-30, 20:00. The privacy text is published and applications are deleted after 90 days, both confirmed by the owner |
| 2 | **Own invite link per streamer** (owner 2026-12-28): the team sees per streamer how many members joined through the link and how many are still there after 7 days | [details](STREAMER_HUB.md#invite-link-per-streamer), #920 | Live with RC72, turned on in Production since 2026-12-29, 9:31 Berlin; link, button and team overview passed on Staging 2026-12-28 | Open: a real join through two links (needs accounts that were never on Staging; covered by automated tests). Numbers only, team only, no new permission. The owner confirmed the sentence for the privacy policy on 2026-12-28 |
| 3 | **Weekly team report** (owner 2026-12-28): new members, how many stay, voice hours and event participation, each compared with the week before | [details](WEEKLY_REPORT.md), #920 | Live with RC72, off by default; settings and preview passed on Staging 2026-12-28 | Open: look at the first scheduled report on Staging, Monday 2027-01-04 from 10:00 Berlin. Totals only, private team channel, channel and weekday adjustable |
| Later | **Staging like the real server** (owner 2026-12-23, not urgent): create the current games, channels and roles in the Staging Discord | #762 (startup fix) | In progress since 2026-12-28: 140 games selectable, chats split by letter, all game chats exist | Owner clicks: [steps](SERVER_CONFIGURATION_PARITY.md#bring-staging-closer-to-production). Done when the Staging games, channels and roles match the current template |
| Next | Event applications without the extra **Preview** click, clear errors in **Assign Organizer** | #905, #909 | Live with RC71 | Open: check that an Event Manager who loses the role can no longer manage an official event |
| 2 | **Move Conversation** (#658, owner concept 2026-12-17): moderators move messages to another public channel or forum topic by right-click | #658, #912 | Live with RC71 | Copies are bot posts with the writer's name; originals are deleted only after all copies are checked |
| Next | Recurring events with an optional **last date** | #152, #914 | Live with RC72 | Needs Event Manager 0.1.17. Weekdays, time zones and the compact event builder are live |
| Later | Events V2 E2+: Skill-level creation authority/series quotas, calendar beyond the weekly schedule | #638 | Idea | Only if real demand appears |
| Later | **Streamer collaborations** (owner 2026-12-23): streamers of similar size find each other for joint projects of 1–4 weeks; German streaming area | — | Search cards live with RC61; German area later | [Notes](#streamer-collaborations) |
| 1 | **Streamer Card with its own setup channel** (owner 2026-12-29): `#streamer-setup` with one button per step (all social links, games, weekly live times, next lives, language dropdown, bio) and **Follow on …** buttons under every card | [details](STREAMER_HUB.md#streamer-card) | First version passed on Staging 2026-12-29; owner feedback of the same day built in (settings page, **Edit Links** button, title first, only the next two lives, next GamerHQ event) | Accepted by the owner 2026-12-29, live with RC75 since 2026-12-31; no streamer has published a card yet |
| 1 | **Streamer clips** (owner 2026-12-29): **Allow Clips** setting per streamer and the channel `#streamer-clips` | [details](STREAMER_HUB.md#streamer-card) | Live with RC75; the permission also covers YouTube and TikTok (*Streamers on GamerHQ*) | The team posts clips by hand; fetching them from Twitch automatically is a later idea and needs the Twitch client ID |
| 1 | **No own role per streamer, Follow on the Streamer Card instead** (owner 2026-12-30): **Apply Template** deletes `🔴 Streamer • Name`; followers get a private message when the streamer hosts or joins a public event | [details](STREAMER_HUB.md#streamer-card) | In develop; Staging check passed 2026-12-30 | Follow needs the switch **Follow Streamers**, off in Production; #965 must be live first, the privacy text names joining, hosting still has to be added |
| Later | **Streamer calendar** (owner 2026-12-29): a button like **Show Streamer Calendar** on the Streamer Card lists this streamer's GamerHQ events, and members join right there. Streamers also set in their own setup when their GamerHQ event is | — | Planned, not started; first the new Streamer Card goes live | Uses the event cards, `#streamer-schedule` and **Request a Streamer Slot**. **Ask the owner** first: does a date the streamer enters count at once, or after the team confirms it? Until then streamers request events and the team creates them |
| Idea | **TikTok channel with profile cards** (owner 2026-12-29) and **subscribe on YouTube from Discord** | — | Set aside by the owner on 2026-12-29: first only the social buttons under the streamer cards | Real following by button is only possible on YouTube, after a Google sign-in and Google's app review |
| Later | **Live notices for streamers** (owner 2026-12-29): a post when a GamerHQ streamer goes live, by our own bot or Streamcord | — | Planned; Twitch notices already exist in the bot, switched off | [Notes](#streamer-links-and-live-notices). Test on Staging first, **ask the owner** before turning it on in Production |
| Later | **Where members come from** (owner 2026-12-29): region as an onboarding question and on the member card | — | Planned, not started | [Notes](#where-members-come-from) |
| Next | **Ranks with real perks, Create Event form, start buttons, Join as a Streamer** (owner 2026-12-31) | [details](skills/progression.md#rank-perks), #982 | Built, Staging check open | Afterwards **Apply Template** for the streamer texts. Perks for Grandmaster and Legend are open |
| Next | **Join as a Streamer without a review** (owner 2026-12-31): channel link, then the role at once | [details](STREAMER_HUB.md#flow) | Built, Staging check open | The website form has to switch to the new request |
| Next | **More hobbies** (owner 2026-12-29): extend the hobby list, for example with pets and memes | #978 | Staging check passed 2026-12-31, ready for release | [Notes](#more-hobbies-and-hobby-text-channels) |
| Next | **Hobby text channels** (owner 2026-12-29): `#pets`, `#food` and `#memes-and-clips` next to the `#hobbies` forum | #978 | Staging check passed 2026-12-31, ready for release | [Notes](#more-hobbies-and-hobby-text-channels) |
| Dropped | **Onboarding like a game**: rules confirmation, tutorial for new members (owner 2026-12-20/21) | #688, #700 | Dropped by the owner 2026-12-23, code removed | None |
| Later | **Donations** (owner 2026-12-21): PayPal / credit card (or another provider) as buttons in `#donations`. Channel exists and says "not open yet" | — | Planned, **ask owner first** | Owner chooses provider and account; then add URLs to `data/support/links.json` |
| Frozen | **Member list by main game** (owner 2026-12-23): built, then frozen the same day before any release; the member list stays grouped by rank | #777, #778 | Built, removed from develop | [Notes](#member-list-by-main-game) |
| Planned | **The server grows with the rank** (concept from the website project, owner agreed to plan it 2026-12-28): areas open with the ranks and each step has its own benefits | — | Planned, not started; next step: settle the open details with the owner, after the streamer post on 2026-12-30 | Order: Staging first, the owner tests, then only for new members on the real server. Details such as the number of recurring events per rank are **not confirmed**, ask the owner before building them |
| Later | **GamerHQ vision and open finances** (owner 2026-12-24): `#gamerhq-vision`, visible balance, income goes to the community | — | Planned, **ask owner first** | [Notes](#gamerhq-vision-and-open-finances) |
| Next | **Translator channel** (owner 2026-12-25): one channel where everybody writes and reads in their own language, free and on the own server | [gamerhq-skill-translator](https://github.com/Duy-Phan96/gamerhq-skill-translator) | Staging test passed 2026-12-28; Skill 0.1.0 included since RC73, off by default | [Notes](#translator-channel) |
| Next | **Monster Hunt and deals in the app** (owner 2026-12-29): interfaces to see and hit the monster and to list running deals; `/deals create` with category and last day | [public API](public-api.md#monster-hunt), [deals](DEALS.md#deals-in-the-app) | Bot side live with RC75 (Discord part checked on Staging); the app still tests the interface. 18+ deals stay out of the app (owner 2026-12-31): built, Staging check open, needed before the app turns deals on | Adventures in the app and Amazon deals later |
| Next | **Message on member cards** (owner 2026-12-29): write to a member straight from the card | #934 | Live with RC73 (desktop and Android) | [Notes](#message-and-follow-on-member-cards) |
| Next | **Delete Member Data**: everything stored about one Discord ID, needed for the website's deletion page and Google Play | — | Live with RC75; Staging Self-Test runs it after every deploy | [Details](MEMBER_DATA_DELETION.md). The owner agreed on 2026-12-29 that backups older than 14 days are deleted for good |
| Next | **Event voice visible, entry only for players** (owner 2026-12-29): the temporary room of a public event opens under **Create Voice**, everyone sees it, only players and staff connect | — | Live with RC75; passed on Staging 2026-12-29 (visible, locked, hint) | [Details](LFG_EVENTS.md) |
| Frozen | **Say Hi and Follow on normal member cards** (owner 2026-12-30): **Message** and **Say Thanks** are enough there | #934, #935, #937 | Never turned on in Production; the code stays. **Follow** remains for streamers, on the Streamer Card | [Notes](#message-and-follow-on-member-cards) |
| Next | **Private messages by topic** (owner 2026-12-29): members choose on the website what the bot writes to them privately: new events, giveaways, gaming news, gaming deals | [details](MEMBER_MESSAGES.md) | Live with RC75, off; switches and preview passed on Staging 2026-12-29, also with the website | No pings in channels. Turn topics on in Production only after the website has published its page and the privacy text; then check the delivery there, because Staging blocks all bot DMs, and add a line to `#faq` |
| Next | **Self-Test tries real paths on Staging** (stage 2, owner goal 2026-12-16: little manual testing): a private test event is created, edited and deleted after each deploy | [details](development/STAGING_SELFTEST.md) | In develop, running on Staging since 2026-12-28 | XP, Say Thanks and membercards stay out because they leave traces |
| Open | Version-independent Production activation for Skill changes | #528 | Open | RC35 added a reviewed from→to path |

Live, with background notes further down: [DEALS & SHOPPING](#deals--shopping-refresh), [channel layout](#channel-layout-cleanup),
[streamer guide and welcome](#streamer-guide-and-streamer-welcome),
[welcome post](#welcome-post-for-new-members), [level cap](#remove-the-level-cap),
[XP without daily limits](#xp-without-daily-limits), [Top 100 Legends](#top-100-legends),
[languages and game on events](#languages-and-game-on-events),
[Say Thanks from profiles](#say-thanks-from-profiles), [minigames](#minigames).

## Ideas (not scheduled)

- **Own invite link** (owner 2026-12-26: goal for 14 boosts). At Server Level 3 the owner sets it in Discord under Server Settings; then check which texts and the website should show it. The link depends on Level 3, so the server has to keep its 14 boosts.
- **Game logo icons on game roles** (owner 2026-12-25: wait until the server has 7 boosts). Discord allows role icons from Boost Level 2 (7 boosts); the server had 0 on 2026-12-25. Nothing is built, also no icons in the game selection for now. `#server-boosters` names it as the goal for 7 boosts (owner 2026-12-26).
  - Chat and member list show one icon per person, from their highest role with an icon. Game roles are sorted A–Z, so that is the alphabetically first game, not the main game. A profile shows all of them.
  - Icons use no extra role slots. Files: 64x64 px, at most 256 KB.
  - Riot forbids its logos without a written licence, so its games need our own drawings. Check every other publisher before using a real logo.
  - Role change: Staging check with **Apply Template** first.
- **"What can you do here?" showcase** (owner 2026-12-21: not now; the tutorial itself is dropped): one post with feature cards (games, events, own voice room, XP and ranks, Say Thanks, deals, streamers), each with a button that does the thing directly.

- **Own picture on the member card** (from #502): optional, next to the Discord avatar. Needs a decision on storage, moderation and removal first.
- **Quests**: multi-step or weekly tasks on top of Dailies (needs a quest system).
- Leaderboard and Recent XP for members again, once Recent XP works reliably
  (removed from My Progression by #652).
- More achievements after #650, based on what members actually do.
- **Partner purchase achievements** (owner 2026-12-17): achievements for purchases
  through partner links (Instant Gaming, Amazon), only when a purchase can be
  matched to one member without doubt (e.g. a SubID per member). Check feasibility,
  partner terms and data protection first.
- Marketing dailies run in the separate marketing project, not in this repo.

## Welcome post for new members

Owner idea 2026-12-23, after an example from another server ("Welcome to …, please go check #rules and pick a role in #… Have fun").

- One short, plain English post per new member, in the channel Discord uses for its own join messages (GamerHQ: `#introductions`; fallback when none is set). Never in a private channel.
- Since 2027-01-01 (owner, after an example from another server) the post is a card: server, profile picture of the member, text, GamerHQ banner (`tools/welcome_picture.py`), start buttons. Without **Embed Links** it falls back to plain text, without **Attach Files** the banner is missing. Status: in `develop` after merge, Staging check open.
- The default text links only `#guide`. No tutorial and no channel list; the rules gate is dropped.
- Off by default. Admins switch it and edit the text under `/server manage` → **Members** → **Welcome Post**.
- Only the new member is pinged. No post for bots, for a member who rejoins within a day, or beyond 5 joins in 10 minutes (limits restart with the bot).
- No role, channel or permission change, no database migration. Code: `services/welcome_post.py`.

## Member list by main game

**Frozen (owner decision 2026-12-23): the member list stays grouped by rank.** Do not rebuild or release without a new owner decision.

- Idea: members pick a main game in their profile and the member list is grouped by it, with ranks as fallback.
- Built in #777 (commit `768c0d6`) and removed from `develop` again before any release. #778 (closed) let the most picked games get the groups.
- Why it does not scale: each group needs its own role, because members hold several game roles and Discord groups by the highest one. Discord allows 250 roles per server, so not every game can have a group on a large server.
- To resume: revert the removal commit, take the ranking from #778, decide on an "Other Games" group for the rest, then do the Staging check.

## Remove the level cap

Owner wish 2026-12-23, built the same day. Members keep levelling after Level 100 with the same XP curve; Legend stays the top rank from Level 100.

- Progression 0.8.0 adds the optional `levelCurve.unlimited`. An update alone changes nothing: **Apply Template** sets it once where the shipped maximum of 100 is still in place, and renews the text in `#xp-progression`.
- A cap can be set again under `/server manage` in the Level Curve editor (*Maximum level*, empty = no limit). Details: [progression.md](skills/progression.md).
- No roles, channels or database migration. Rollback to 0.7.0 works: the stored maximum of 100 applies again, XP is kept. Only a level reward above 100 would have to be removed first.

## XP without daily limits

Owner wish 2026-12-24: the "max XP/day" limits feel restrictive. This is separate from the level cap (#785, stays removed).

- **Live since RC59 (2026-12-24):** no daily limit for voice, chat, events and Say Thanks, and the event XP accepted on 2026-12-22 (40 / 50 / 75) also where the server still had 25 / 40 / 50. **Apply Template** changes the values once and renews `#xp-progression`. Host-only, no Skill release. Details: [progression.md](skills/progression.md#xp-balance-on-gamerhq-2026-12-22-no-daily-limits-since-2026-12-24).
- Same patch: the words "(no limit)" after *level* leave `#xp-progression`; *Legend · Level 100+* is enough. Announce it in the one collected announcement at the end of 2026-12-24, not per release (owner 2026-12-24).
- The time windows (XP per 10 minutes) and the spam protection stay. If someone exploits the missing limits, fix that case then.
- **No extra XP for time in the event voice** (owner 2026-12-24, after seeing it on Staging): an event gives its fixed XP, time in any voice channel is normal Voice XP. Built in #806 and removed again, never released. **Apply Template** removes the entry on Staging.
- **One value for every event** (owner 2026-12-24): 50 XP for taking part, also in official events (before 40 and 75); hosts get 50 XP on top. Live since RC61.

## Top 100 Legends

**Frozen (owner decision 2026-12-30)** until more members are here, like the leaderboard on the website. Nothing is removed: one switch turns it on again ([progression.md](skills/progression.md#leaderboards-frozen)). Do not turn it on without the owner.

Owner idea 2026-12-24, using the removed level cap: the 100 members with the most XP among those who reached Legend (Level 100).

- **Live since RC59 (2026-12-24).** Button **Top 100 Legends** under `#xp-progression` and in My Progression, which also shows a Legend their own place. Host-only, no database migration.
- Calculated from the stored XP, always current. No Discord role.
- Reaching Legend is the condition, so the list may be shorter than 100, and is empty until someone gets there.
- Every Legend is on it. It shows names and levels, not XP. The public website leaderboard stays opt-in; member cards do not show XP or ranks.
- Details: [progression.md](skills/progression.md#top-100-legends).

## Languages and game on events

Owner wish 2026-12-24: GamerHQ is international, and some streamers only stream in German or English. So far members mostly see the host and the event name.

- Events and streamers get a main language and optionally a second one, shown as flags (for example 🇬🇧 or 🇬🇧 🇩🇪). Usually one flag.
- Show them in `#event-calendar`, on event cards and in the streamer schedule; elsewhere where it helps.
- Show the game there too. The calendar and Discord's event list already show it when it is filled in, so ask for it clearly when creating an event and check that no view leaves it out.
- Built 2026-12-24: **Preview** → **Game & Language** in the event builder and *Stream languages* on the streamer card; official events use the card of their streamer until they have their own choice. The Web API returns the languages of events and streamer cards; the website shows them as flags.
- Related: spoken language for temporary voice (#415). Use one shared list of languages (`services/event_languages.py`). No language set means no flag.

## Say Thanks from profiles

Owner wish 2026-12-24: a **Say Thanks** button when viewing another member's profile or member card.

- **Live since RC59 (2026-12-24).** Once a day per member you thank, new at midnight (Berlin). Never for yourself or for bots.
- Works without a shared event, next to the event flow. Same XP for the giver and the same private achievements as thanks from an event.
- Existing cards get the button within the normal 10-minute passes (25 members each). Host-only, no database migration. Details: [progression.md](skills/progression.md#say-thanks-on-member-cards).

## Message and follow on member cards

Owner wish 2026-12-29, from feedback on the app: members want to contact each other. Contact runs through Discord, not through a chat in the app.

**Frozen (owner 2026-12-30):** Say Hi and Follow stay off on normal member cards, do not ask again. **Follow** is for streamers only, on the Streamer Card (`/server manage` → **Members** → **Follow Streamers**).

**Message**

- Today the name on a card already opens the Discord profile, where one can write. Nothing on the card says so.
- Owner choice 2026-12-29: a button **Message** next to **Say Thanks** that opens the member's Discord profile. The bot sends nothing, and Discord's own rules on who may write to whom stay in charge.
- **Say Hi** (owner 2026-12-29): the bot sends the member a private message with the sender's name and a link to their profile. Once a day per member, at most 5 members a day; everyone can turn it off with the same button on their own card.
- Staging blocks all bot DMs, so the delivery of Say Hi is checked on Production after the release.
- Check on Staging that **Message** opens the profile on desktop and on the phone.
- The app gets *Contact on Discord*, which can use the link to the card it already has.

**Follow**

- A button **Follow** on the card, pressed again to unfollow. Followers get a private message with the event and a link when the member joins or hosts it.
- The member decides first: a switch *Let Members Follow Me* under **Preview member card**, off by default (default not yet confirmed by the owner); the button appears only while it is on. Turning it off removes all followers.
- Public events only, never private ones, checked again in every 30-second cycle. One message per member and event, for a recurring event once and not every week. Joining and leaving again sends nothing more.
- Joins from Discord, the website and the app count alike. A short delay before sending avoids messages for a wrong click.
- Followers stop messages with the same button; every message links to the card. A member sees how many follow them, not who.
- Follows are stored only on the bot's server and deleted when either member leaves. The privacy text on the website needs a sentence before Production.
- Following in the app needs its own Web API routes; tell the app project when they exist.

## Minigames

Owner idea 2026-12-24: a new category **MINIGAMES** with small games. Details: [MINIGAMES.md](MINIGAMES.md).

- **Counting** (live with RC59): members count up together in `#counting`. A wrong number, the same number from a second member or the same member twice in a row starts over at 0. The bot joins in at 3 random times a day.
- **Counting feedback** (owner 2026-12-24, live with RC60): no fixed end and no gift in the text ("Let's see how far we can get"), the second of two same numbers is a mistake, and the rules are posted again once a day.
- Needs **Message Content Intent** in the Developer Portal, for the Staging and the Production bot, before the update starts.
- **Monster Hunt** (owner 2026-12-24, live with RC62): members beat monster cards (rank F to SSS) together in `#monster-hunt`, one hit every hour (2 hours until RC67); everyone who took part gets XP. Since RC65 a monster leaves after 2 to 3 hours.
- **Adventures, potions and nets** (owner 2026-12-29, live with RC73): send the hunter away for 3 to 24 hours for XP and items, call it back early, 2 XP per hit; two hits are a daily instead of the post in `#hobbies`. The bot joins `#counting` after 8 to 18 numbers. [Details](MINIGAMES.md#adventures-knives-and-nets)
- **Adventures feedback** (owner 2026-12-30, next release): trips of 1, 3, 6 or 12 hours, an even chance per hour for each item, throwing knives instead of potions, separate buttons **Adventure** and **Bag**, a button **History** with the own last actions and the last monsters, 8 more monsters for F to C.
- **Coin & Dice** (owner 2026-12-24, live with RC63): `#coin-and-dice` with buttons to flip a coin and roll one or two dice, just for fun without XP. Read-only channel; only the member sees the result and can share it with date and time.
- **Coin & Dice feedback** (owner 2026-12-25, live since RC68): **Get Link** gives a link to send instead of a post in the channel; new commands `/roll dice1`, `/roll dice2` and `/roll coin`.
- **Minigame achievements** (owner 2026-12-24, live with RC65): 15 for Counting and Monster Hunt, 12 hidden ([visible list](MINIGAMES.md#achievements)). More follow as the server grows. Next: the website page in the web project.
- **Luck game** (slots or something to pull): only an idea, rules and rewards open. Not built.
- Open: what the gift is.

## Translator channel

Owner request 2026-12-25. Details: [TRANSLATOR.md](TRANSLATOR.md).

- **Built 2026-12-25, tested on Staging 2026-12-28.** `/say` posts in English with the member's name and picture, **Translate** shows the message privately in the reader's language. Default off, no template channel, no database migration.
- **Prepared for Production 2026-12-29** (owner): Skill 0.1.0 released and pinned; the next release installs it, still off. Then, each only with the owner's approval: install the translation service on Production ([script](https://github.com/Duy-Phan96/gamerhq-skill-translator/blob/main/docs/SERVER.md)), enable the Skill, choose the channel.
- Owner test on Staging 2026-12-30: `/say` and **Translate** passed; messages now show only display name and picture.
- **Search in the language list** (owner 2026-12-30): button **Search** next to the list, next release.
- Not tested by hand: a second member account and moderators deleting other members' messages.
- With the release: a line in `#guide` and `#faq`. Both describe only what every member can use, and the channel exists only after the owner turned it on.
- **Translate button under #guide and #rules** (owner 2026-12-31): prepared German text, independent of the Skill. Staging check passed 2026-12-31.
- Later idea of the owner: an AI model instead of the current translation engine.

## GamerHQ vision and open finances

Owner vision 2026-12-24: all income goes back into the community, and everyone can see it. **Roadmap only; ask the owner before building any part.**

- First step (owner 2026-12-25): the text in `#donations` says that everything goes back into the community: server and bot, community events, the team.
- A text channel such as `#gamerhq-vision` explains the idea.
- 💜 SUPPORT GAMERHQ shows how much has been donated and the current balance of the community account.
- The website shows the vision, the donations and the fund too (see [Website](#website)).
- **Phase 1:** community events and giveaways.
- **Phase 2:** moderators, event managers and other helpers get something for the work they really do. No fixed amount; it is appreciation, not a wage.
- **Later:** members decide together what the money is used for.
- Builds on **Donations** (see *Next*). Open: provider and account, how the balance is updated, and legal and tax questions for donations and payments to helpers.

## Channel layout cleanup

Owner decision 2026-12-22 ([concept](https://claude.ai/artifact/5fP8HG5AYo2WYdja5XDwAe)). Target, top to bottom:

| # | Category | Channels |
| --- | --- | --- |
| 1 | 👋 START HERE | welcome, rules, announcements, guide |
| 2 | ⚙️ SET UP YOUR PROFILE (new) | choose-your-games, choose-your-roles, xp-progression |
| 3 | 💬 COMMUNITY | general, gaming-chat, introductions, membercards, discussions, hobbies, bot-commands |
| 4 | 🏆 EVENTS | event-calendar, events, suggest-event, tournaments, giveaways |
| 5 | 🔊 VOICE | manage-voice, Chill Lounge, Create Voice, AFK |
| 6 | 🎥 STREAMERS | stream-updates, streamer-schedule, streamer-cards, streamer-lounge |
| 7 | 🎮 GAMES A–D / E–L / M–R / S–Z | unchanged |
| 8 | 🛍️ DEALS & SHOPPING (was MARKETPLACE) | gaming-news, gaming-deals, free-games, anime-deals, headset-deals, mouse-keyboard-deals, controller-deals, monitor-deals, pc-parts-deals, ai-news, random-coupons |
| 9 | 💜 SUPPORT GAMERHQ | server-boosters, vote-for-gamerhq (was server-promotion), donations |
| 10 | 🆘 HELP & FEEDBACK (new) | faq, need-support, suggestions, applications |

- Rename: `create-event` → `suggest-event`, `server-promotion` → `vote-for-gamerhq`, MARKETPLACE → DEALS & SHOPPING.
- Merge: `public-events`, `event-announcements`, `community-events` → `events`; `newbies` → `introductions`;
  `streamer-calendar`, `streamer-events` → `streamer-schedule`; `streamer-guide` → pinned in `streamer-lounge`.
- Existing channels are renamed and moved, never recreated: IDs, history, pins and permissions stay.
  Merged channels are archived only after owner review, never deleted.
- Old names stay recognised as aliases; Health and Repair accept the new layout.
- Unchanged: bot-commands, membercards, manage-voice, tournaments, giveaways, donations, discussions, hobbies. No special-events channel.
- PRs: (1) #737 renames, START HERE split, order (`services/channel_layout.py`); (2)+(3) #743 events, streamers, owner step **Archive Merged Channels** (`services/channel_archive.py`). Staging first, Production only after owner approval with preview and confirm.

## DEALS & SHOPPING refresh

Owner decisions 2026-12-25:

- No `#amazon` channel any more. Amazon offers go into topic channels: `#anime-deals`, `#pc-gear-deals` (the renamed `#amazon`), `#tech-deals`, `#setup-deals`.
- Owner decision 2026-12-29: gaming-specific names. `#pc-gear-deals` → `#headset-deals`, `#setup-deals` → `#mouse-keyboard-deals` (no chairs or desks any more), `#tech-deals` → `#pc-parts-deals`. New: `#controller-deals` and `#monitor-deals`. `#anime-deals` stays. Live with RC73; needs **Apply Template** once.
- `#ai-tools` becomes `#ai-news`; the PixVerse link stays in its pinned post. The team posts the news by hand for now.
- `#electricity` becomes `#random-coupons`: Awin coupons (posted by hand with **Post Now**) and the electricity offer.
- Electricity partner is teleson; the owner is a sales partner there. The member opens the private ticket, gives the current contract, consumption and address or meter number, or asks for an appointment, and the team sends about 5 better offers.
- GamerHQ gives a 10 € voucher (Amazon or Instant Gaming, the member chooses) after a contract, but only once GamerHQ has received the commission, about a month later.
- Owner wish 2026-12-29: set up `#random-coupons` properly. Electricity becomes its own weekly card with a picture, and the separate Awin bot gets its posting rights there ([details](PARTNERS.md)). Built and checked on Staging 2026-12-29 (#938, #941), live with RC74. The card does not name the electricity partner; the name comes up only in the private ticket (owner 2026-12-29). The Awin bot itself still has to go live in its own project.
- Maybe a poll "What category would you like to see in shopping?" with the existing `/community poll`.

Built in #878: channels, texts, ticket questions and the Amazon bot's posting rights ([texts](PARTNERS.md)). Live with RC68, **Apply Template** ran on Production 2026-12-28. The fixed texts missing in channels with a long history followed with RC69 (#900).

Open:

- The voucher is on the weekly electricity card since 2026-12-29 (owner). The team notes the member's choice in the ticket and sends it by hand once the commission has arrived.
- The separate Amazon bot must post by topic; that is built in its own project.

## Streamer collaborations

Owner idea 2026-12-23, extends the [Streamer Hub](STREAMER_HUB.md). The search cards are built (first version), the rest is a concept.

What the owner wants:

- Streamers of similar size team up and make content together, in projects of 1 to 4 weeks.
- GamerHQ helps them find each other, gives them their own area and supports the planning.
- **Search cards** say how many streamers they want to work with (2–4 or more) and which games. They are visible to streamers and staff only, never to members or on the website.
- GamerHQ posts or clips their content only if they want that.
- **Languages:** the server is international, but some German streamers do not want to stream in English. They can join English events and get their own German streaming area. Flags show the language. Flags and game on events and in the calendar are planned separately in #788.

Already there: **Apply as Streamer**, Streamer role, `#streamer-lounge` with the tag *Collab*, Streamer Cards, streamer slots, up to three co-hosts per event. Twitch live notices stay a hidden beta.

Owner decisions 2026-12-24:

- **No manual pilot first.** The search cards may start empty; the first streamers are told that they are the first.
- **The German area comes later**, when the time is right. Its timing and channels are still open.

Built as the simplest version (choices by Claude, the owner can change them): **Find Collab Partners** in the pinned
`#streamer-lounge` post opens a form; the card is a post in that forum with the tag *Collab*. The project has its
own stream language (owner 2026-12-24), suggested from the Streamer Card. The usual viewers are part of the idea text, no tiers. No expiry date, no project channel, no clip rules. See
[Streamer Hub](STREAMER_HUB.md#collab-search-cards).

Proposals, **not confirmed by the owner**:

- Size tiers, clip consent on the card, cards that expire, a private project channel.
- Clips only with a yes from every streamer involved, recorded per project.

Decide before building the German area: [ROLE_SETTINGS.md](ROLE_SETTINGS.md) still defines GamerHQ as an English-language server without a language setting. A German area changes that rule.

Open: size ranges, minimum age, who looks after the projects.

## Streamer links and live notices

Owner wish 2026-12-29, after seeing live notices by the Streamcord bot on another server. Extends the [Streamer Hub](STREAMER_HUB.md).

**Links on the streamer card**

- Built 2026-12-29 with the new setup: one button per platform, see [Streamer Card](STREAMER_HUB.md#streamer-card). Existing cards keep their link. The Web API returns the links too.

**Live notices**

- The bot can already post *{streamer} is live!* with title, game and a **Watch on Twitch** button in `#stream-updates` ([hidden beta](STREAMER_HUB.md#twitch-live-notices--hidden-beta)). It is off, covers Twitch only, and no test with a real stream is documented.
- Proposal: use our own bot, because the code exists, the streamer connects their own account and no further bot needs rights on the server. Streamcord is the fallback if the test fails or other platforms are needed soon; check its limits and price then.
- First step: a Staging test with a real Twitch channel. It needs a Twitch developer application (client ID) from the owner.

## Where members come from

Owner wish 2026-12-29, after introductions on another server that show the region.

- An optional onboarding question and a line on the member card.
- Proposal: ask for the **region** (for example Europe, North America, Asia), not the country. A Discord onboarding answer has to give a role or a channel, and the server may hold at most 250 roles; one role per country would use up too many.
- Members who already joined need a way to set it too, for example in `#choose-your-roles`.
- It stays voluntary, with no entry on the card when nothing is chosen.
- Open: the list of regions, and whether members can add their country as text on the card.
- New roles: Staging check with **Apply Template** first.

## More hobbies and hobby text channels

Owner 2026-12-29, after another server with a text channel per topic (photos, food, pets, clips and screenshots, creative, fitness, memes, music, media, tech).

- Already in the hobby roles and as `#hobbies` tags: Movies & TV, Anime & Manga, Music, Tech & Coding, Sports & Fitness, Food & Cooking, Travel, Books, Art & Creativity, Photography.
- **Built 2026-12-31, Staging check passed the same day, ready for release:** the hobbies **Board Games**, **Pets** and **Memes & Clips** (three roles instead of four, because the server had 234 of 250 roles on 2026-12-30) and the three channels below `#hobbies`.
- **Board games** (owner 2026-12-30): a hobby with posts, no game with its own game role. Events choose **Board Game Arena** under **Game & Language**; the card links to its start page. No logo, no embedding and no links to inner pages, its terms do not allow those.
- **Rule for more hobbies:** role and forum tag belong together ([how to add one](development/COMMUNITY_FORUMS.md#tags-added-later-2026-12-31)). New roles: Staging check with **Apply Template** first.
- **Text channels** (owner decision 2026-12-29): start with three, `#pets`, `#food` and `#memes-and-clips`. Quick pictures fit a text channel better than a forum, where every picture needs its own titled post. Keep `#hobbies` for longer topics, and add more only when they are used. New channels: Staging check with **Apply Template** first, and update `#guide`.

## Streamer guide and streamer welcome

Owner wish 2026-12-24, extends the [Streamer Hub](STREAMER_HUB.md). **Live since RC64 (2026-12-24).** The owner chose the welcome in `#streamer-lounge`.

- `#streamer-guide` is its own read-only channel again: benefits first, three steps, buttons. The pinned `#streamer-lounge` post is about the forum only. This reverses that part of the merge of 2026-12-22.
- The bot welcomes everyone who gets the Streamer role in the post *New Streamers* in `#streamer-lounge` ([details](STREAMER_HUB.md#welcome-for-new-streamers)).
- GamerHQ connects streamers in the background; they never have to mention it on stream. Who wants more reach presses **Get Featured** ([details](STREAMER_HUB.md#get-featured)). The owner gave the links 2026-12-24, so it opens with the release that contains Follow us.
- 🔊 Streamer Lounge and ➕ Create Streamer Voice: voice that only streamers and staff can see (owner 2026-12-24).
- **Apply as Streamer** names the same benefits. An existing board shows the new text after **Reset to Default**.

Before the release: **Apply Template** on Staging (channels and permissions change).

Later, separate topic: how to show or join the streams technically (OBS).

## Admin UX simplification

Owner feedback 2026-12-16: `/server manage` (15 buttons, several with the same or
overlapping meaning) and `/server dev` (10 buttons, some opening the same screen)
are hard to follow. Goal: every admin and owner finds the right action in at most
two clicks, with one clear name per action. Current state: [ADMIN_MENUS.md](ADMIN_MENUS.md).

Plan (owner OK 2026-12-16 "ja mach"; built step by step, existing preview/confirm
services stay unchanged):

1. **Done in step 1:** `/server manage` start screen with 5 areas, **Server &
   Structure**, **Members**, **Community Features**, **Logs**, **Help** (the old
   *Features* text became a "what do I click for …" Help screen).
   `/server dev` keeps only technical tools: Self-Test, Health, Configuration
   Preview, Reconcile, Repair, Duplicate Scan, Legacy Game Migration, Production
   Doctor (*Raw Diagnostics* and *Resource Mappings* were duplicates).
2. **Done in step 2 (owner choice 2026-12-21):** owner button **Update Server** on
   the `/server manage` start screen opens the full template preview (1 click
   instead of 4; partial previews stay under *Advanced Settings*). **Back** on every
   sub-screen (Server Templates, Integrations, Optional Modules). Consistent words:
   *Review* = read-only, *Preview* = planned changes, *Apply/Confirm/Delete* =
   changes Discord (*Fix Common Issues* → **Preview Fixes**, *Review Duplicate
   Messages* → **Preview Duplicate Cleanup**, *Review Setup / Repair* → **Preview
   Booster Setup**, *Review Profile Repair* → **Preview Profile Repair**, *Manage
   Skills* → **Skills**). Hints in bot messages name the new paths.
3. **Done 2026-12-28:** one status per area on the start screen (✅ / 💡 / ⚠️ / ❌ with the
   number of open points, from the Server Check); each area names its first three points.
4. **Done 2026-12-28:** the unreachable *Repair / Setup* panel is removed. Kept on purpose:
   *Skills* and *Host Permission Check* on the template screen (`/server setup` opens it
   directly), and the shorter *Server Structure* screen for admins, because the template is
   owner-only.

`tests/test_admin_menus_doc.py` keeps [ADMIN_MENUS.md](ADMIN_MENUS.md) in sync with the code.

## Later / separate tracks

AI server builder (#387), VPS migration (#446, #449), private Host Web API connection for the admin dashboard (#166, only if the frozen dashboard is resumed),
Awin (#151, #157), license decision (#136), TikTok growth. Not
scheduled in the packages above.

**App** (owner 2026-12-22): a separate project with its own repository. Entry point:
[PLATFORM_OVERVIEW.md](PLATFORM_OVERVIEW.md). Host changes it needs arrive as
issues in the [shared queue](../AGENTS.md#cross-project-handoffs).

## What each part is for

Owner 2026-12-24. Check a new idea against this before planning it.

| Part | Job |
| --- | --- |
| **Discord server** | The main place. It holds everything and is where people have fun and talk in voice |
| **Website** | Informs, shows what is going on at GamerHQ right now and makes people want to join the Discord. Members find their dashboard there |
| **App** | See member and streamer cards and join events quickly |

Fun features such as the minigames do not belong on the website.

**Direction for the website** (owner 2026-12-24):

- Next: what is going on right now, voting for the server, and the member dashboard with the
  achievements. Much of it exists already; it should be easier to see.
- The shared fund and the community account belong there too, for information, once the legal and
  tax questions are settled ([vision and open finances](#gamerhq-vision-and-open-finances)).
- What members can set there today (games, roles, member card, events) is enough for now. No new
  settings pages.

**App ideas, not decided and not to be built yet** (owner 2026-12-24):

- Swipe to find members who play the same games, then write to them in a chat.
- From there, invite them to a voice event that opens a temporary voice room. A chat alone may be enough.
- Minigames in the app, perhaps as a premium feature.

## Website

Goal (owner 2026-12-23): after signing in with Discord, members can do on the website what
they can do on the server, perhaps more. Code: `Duy-Phan96/gamerhq-web` (guide there:
`docs/WEBSITE.md`); the bot side is [public-api.md](public-api.md), server and switches are
[WEBSITE_SERVER.md](WEBSITE_SERVER.md). [gamerhq.app](https://gamerhq.app) is
public since 2026-12-23, connected to the Production bot. New versions run on Staging first.
Since 2026-12-24 the website session starts the Staging and the Production run itself, tests in
between and reports to the owner (`docs/WEBSITE_RELEASE.md` in gamerhq-web). This is for the
website only, not for bot releases.

| Part | Status |
| --- | --- |
| Landing page, event calendar, game library, opt-in leaderboard and streamer cards, legal pages | Live 2026-12-23 |
| Sign-in with Discord, own progress, profile with games and member card | Live 2026-12-23 |
| Events, requests, faster saving, member cards, looking for players now (#764, #766, #769–#771) | Live 2026-12-23 |

First update (owner 2026-12-23), live since 2026-12-24 with bot RC59:

1. **Game pages**: one page per game with players, next events and the link to its channel.
2. **Achievement gallery**: all achievements with the own progress and what is missing for the next rank.
3. **Game night vote**: removed from the website on 2026-12-24 (owner), now [in Discord](development/COMMUNITY_FORUMS.md#game-night-vote-2026-12-24). The page with links to vote for the server stays.
4. **Personal start page**: next events, invitations and progress at a glance after signing in.

Later (owner 2026-12-23, "with time"): show *looking for players now* in more places. The start
page and the game pages already do; the game's channel in Discord is [in develop](#in-develop-next-release).

Also live since 2026-12-24 (website only, no bot change):

- **Calmer look** after Material Design 3 with a night mode switch, and the new GamerHQ brand
  (owner 2026-12-24).
- **Achievement pictures and progress bars** (owner 2026-12-23): every achievement has its own
  picture and a progress bar. The website matches pictures by name; a renamed or new
  achievement shows the picture of its category until one is drawn.
- **Page to vote for the server** (owner 2026-12-24): gamerhq.app/vote links to the server lists
  in `data/support/links.json` (`promotion`). Change both places together.

Live since 2026-12-24 (gamerhq-web PR 106, no bot change): **streamer application
page** at gamerhq.app/streamers/apply (owner 2026-12-23), one link the owner can promote. Applying
needs a Discord sign-in and server membership, as with **Apply as Streamer**; the application opens
the same private ticket. Since 2026-12-28 the owner wants every application to arrive with a contact,
so visitors without membership can leave an e-mail address or their Discord sign-in. This is on in
Production since 2026-12-28, 23:33 Berlin, with deletion after 90 days (`/applications website`).

Live since 2026-12-24:

- **Application page for the other roles** (owner 2026-12-24, gamerhq-web PR 109): casters, event
  managers and moderators apply at gamerhq.app/team, the same way as streamers. Only positions that
  are open in Discord can be picked.
- **Dailies and XP history** (gamerhq-web PR 110, #819) for signed-in members, with RC61.
- **Language flags** (gamerhq-web PR 108, #801) in the calendar, the event lists and on the
  streamer cards, with RC61. A flag shows once the host or the streamer has set a language.
- **News page** gamerhq.app/news (owner 2026-12-24, gamerhq-web PR 113) with the owner's
  announcements that were sent through the bot, with RC62. The newest three are on the home page.
- **Top 100 Legends** (gamerhq-web PR 113) for signed-in members: place, name and level, with RC62.
  Members who hide their card are listed without their name.
- **App API**: members change their own profile and read the news in the app (gamerhq-web PRs 112
  and 115).
- **Editing the own streamer card** (gamerhq-web PR 114, #831), linked under *Your profile*, with
  RC63. The last item of the first proposal.
- **New home page and member start page** (owner 2026-12-24, gamerhq-web PR 120): how many people are
  online on Discord, news and the links to vote for the server; members first see their rank, the
  Dailies and their achievements.

Built 2026-12-24, waiting for a bot release:

- **Most chosen games and the totals of the last 7 days** on the home page (gamerhq-web PR 121, #850).
  They appear on gamerhq.app with RC64. The Staging check passed on 2026-12-24.

Bot side live:

- **Past events** (owner 2026-12-29): visitors see which public events took place in the last 60 days, with game, date
  and number of sign-ups, never names. The bot serves them ([public API](public-api.md)); the page in the website
  project is ready and stays hidden until the website project has tested it. Bot side live with RC75, Staging check passed 2026-12-29.

In develop, waiting for a bot release:

- **Event in the own calendar** (owner 2026-12-28): a button on gamerhq.app adds a public event to the phone or Google
  calendar, also as a weekly series. The bot now sends duration and repetition; the page is built in the website
  project and shows the button as soon as they arrive. Next: Staging check, then the release.
- **Next GamerHQ events on the streamer page**: the bot sends the public events a streamer hosts or co-hosts, only for
  streamers who put their card on the website. Next: Staging check, then the release.
- **Month in review with time in voice, events and XP**, and a link from an event straight to its card in Discord.
  The bot gives each member only their own numbers. Next: Staging check, then the release.

Live since 2026-12-31 (website only):

- **A page for every game** on gamerhq.app: what it is, how to find a group, next events.
- **The events of the week on one page**, with a picture to share: [gamerhq.app/week](https://gamerhq.app/week).
- **Links for each channel**, such as gamerhq.app/join/tiktok.
- **Our vision**: [gamerhq.app/vision](https://gamerhq.app/vision).
- **Look back at your month** in My GamerHQ.

Live since 2026-12-29 (website only):

- **A page for each public event** (owner 2026-12-28) to share, with time, game, language and a preview picture. Past
  events say so and show the next date.
- **A page for each streamer** (owner 2026-12-28) who put the card on the website; without that there is no page.

Planned, not started (owner 2026-12-24):

- **Open finances on the website**: the community account, the donations and the shared
  fund are shown on the website too. The vision page is live, see above. The idea is described under
  [GamerHQ vision and open finances](#gamerhq-vision-and-open-finances). Before anything is built,
  settle with the owner: legal and tax questions (no business is registered yet), the legal
  notice, the payment provider, and which figures are shown.

Not planned: Discord messages on the website; a link opens Discord in a new
tab (owner 2026-12-23). The only exception is the news page above.

## How to use this file (for people and AI agents)

1. Find the package/row for your task. If none exists, add one under *In progress*.
2. Work on a branch from `develop`, PR to `develop`, update the row in the same PR.
3. On a Production release: move the rows to *Live*, update the header line, the
   README status table, add `data/release_announcements/<VERSION>.md` and a guide in
   the single `#guide` message (`guide_text`) for every new feature ([guide](development/RELEASE_ANNOUNCEMENTS.md)).
