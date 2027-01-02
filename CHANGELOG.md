# GamerHQ Changelog

## [Unreleased]

- **Official partner pictures in four deal channels**, off by default: `#controller-deals`, `#mouse-keyboard-deals`, `#ai-news` and `#random-coupons` show one official Awin picture at a time, a new one each week, with `Anzeige · Ad` at the top and our partner link. `/server manage` → **Community Features** → **Partner Pictures**. Host-only, no role or channel change, no **Apply Template**, no database migration. Staging check passed 2027-01-02.
- **Steam games in the website's search for players** (owner 2027-01-01): `GET /public/v1/me/steam-games?search=…` finds games on Steam, and `PUT /public/v1/me/looking` takes such a game. With `discord` the search joins the shared card in `#gaming-chat`, and searches started with `/looking-for` now also show on the website. Host-only, no database migration. See `docs/public-api.md`. **Staging check open.**
- **`/looking-for`: find players in Discord** (owner 2027-01-01): pick a game, how long you are looking (1, 2 or 4 hours) and an optional note. Games with their own role get the card in their channel, like a search from the website. Every other game on Steam works too: one shared card in `#gaming-chat` with a link to Steam and a ping of **Other Games**, at most once an hour. `#guide` and the daily post in `#gaming-chat` name the command. After the update: **Update Server** → **Apply Template** for the texts. Host-only, no role or channel change, no database migration. See `docs/public-api.md`. **Passed on Staging 2027-01-01.**
- **Profile Settings in `#choose-your-roles` follows each release**: the bot replaces its own older text there, so
  **Preview member card** and **Join as a Streamer** appear. A text the owner wrote stays, and **Reset to Default**
  now offers the current text and buttons.
- **Join as a Streamer gives the role at once** (owner 2026-12-31): a new button in `#choose-your-roles`, the one in `#applications` and the website ask for the link to the own channel, and the member is a streamer right away. The team gets a message in `#staff-suggestions` with **Remove Role** and **Allow Again**. When a streamer leaves the server, their link, draft, Streamer Card, collab search card and the team message are deleted. Needs **Update Server** → **Apply Template** for the new button. No new role, no database migration.
- **Buttons answer in time**: every 5 minutes the schedule of the Event Manager went through all events, also deleted ones, without giving the bot a break. Every button pressed meanwhile could expire ("The application did not respond"), and it got longer with each event. The bot now reads its database without opening it again each time and lets buttons through in between. Measured offline with 20 active and 160 deleted events: longest pause 0.15 instead of 4.6 seconds. The Server Check, which runs after every start and in **Self-Test**, also stopped the bot (seen on Staging: 15 seconds while an update was being built) and now lets buttons through as well. Pauses over one second are logged with their place in the code and the CPU time the bot really got, and **Self-Test** shows the three longest under *Button response*, the time from a click to its answer under *Button answers* and where the time goes under *Bot load*. Host-only, no role or channel change, no **Apply Template**, no database migration. **Staging check open.**
- **Welcome post as a card** (owner 2027-01-01): new members are greeted with a GamerHQ card: a banner with our street at night, the text next to their profile picture, and the start buttons (with **FAQ** as the last one instead of **Create an Event**). Only the new member is pinged. An own text from **Edit Text** is kept and appears in the card; `/server manage` → **Members** → **Welcome Post** → **Show Card** shows it only to the admin. Host-only, no role or channel change, no **Apply Template**, no database migration. **Staging check open.**
- **Friend links in `#faq`**: a line says where members find their own invite link; three other answers are shorter to make room. Text only.

## [1.0.0-beta.2-rc76] - 2027-01-01

- **Friend links** (owner 2026-12-30), off by default: every member can get an own invite link with **Invite Friends** in `/profile` or on the website and sees how many friends joined and stayed for 7 days, in numbers only. New achievement **Bring a Friend**. An administrator turns it on in `/server manage` → **Members** → **Friend Links**. The achievement list in `#xp-progression` continues in a second message when it gets too long for one. Host-only, no role or channel change, no **Apply Template**, no database migration. See `docs/FRIEND_LINKS.md`.
- **Month in review and link to the event card for the website**: `GET /public/v1/me/month?month=2026-12` gives signed-in members their own time in voice, events and XP of one month; a number the bot cannot prove is `null`. `GET /public/v1/me/events` adds `url`, the event card in Discord. **Self-Test** has a line *Month in review*. Host-only, no role or channel change, no **Apply Template**, no database migration. See `docs/public-api.md`. Staging check passed.
- **Ranks unlock something** (owner 2026-12-31): Silver, Gold and Platinum host 1, 2 and 3 events at a time, Gold hits the monster twice per hour, Platinum calls a boss once a week, Diamond designs an own monster, Master picks a colour and a title for the member card. New button **Rank Perks** in `#xp-progression`. Host-only, no new roles, no database migration.
- **Create Event asks for the kind of event first**, then for title, game, time and description, and opens a private chat with the event team, which confirms every event. When the team creates the event from the request, streamers and members from Silver become its host automatically.
- **Join as a Streamer** replaces "Apply as Streamer", and the texts in `#applications`, `#streamer-cards`, `#streamer-clips`, `#streamer-lounge` and `#streamer-guide` say how GamerHQ helps with clips, ideas and longer projects. Collab search cards offer **Longer than 4 weeks**. The three streamer channels and the forum post follow with **Update Server** → **Apply Template**; a board not customized in `#applications` updates itself at the start.
- **Start buttons** under the guide and in the welcome post lead straight to games, profile, events, ranks and streaming.
- **18+ mark for deals** (owner 2026-12-31): the app is rated 12, so `/deals create` and `/deals import-gocdkeys` have `adults_only`. Marked deals are posted in Discord as usual, `GET /public/v1/deals` leaves them out. Deals posted before this option are left out too. Host-only, no **Apply Template**, no database migration.
- **Safe default for pings**: no message of the bot pings a role or everyone unless its code names the role. This has to be live before the bot gets the right to mention all roles, which the ping for **Looking for players** needs.
- **Messages on the phone when somebody looks for players** (for the app, owner 2026-12-31: straight through Google): `PUT /public/v1/me/looking-alerts` registers a phone, and a search started with `"informed": true` tells the phones of other members with the game. No names, few messages: one round per member and game in 4 hours, per receiver one in 30 minutes and five a day. **Off** until the server has `GAMERHQ_FCM_SERVICE_ACCOUNT`; until then nothing is stored or sent. Host-only, no role or channel change, no **Apply Template**, no database migration. See `docs/public-api.md`.
- **Translate button under #guide and #rules** (owner 2026-12-31): shows the text privately in German, written in advance; more languages follow when enough members speak them. A test reports when the English text changes without its translation. The bot adds the button itself at the start. Host-only, no role or channel change, no **Apply Template**, no database migration. Staging check passed 2026-12-31.
- **More hobbies and three picture channels** (owner 2026-12-29/30): `#pets`, `#food` and `#memes-and-clips` in COMMUNITY right below `#hobbies`, each with a topic and one pinned text. New hobbies **Board Games**, **Pets** and **Memes & Clips** as role and as tag in `#hobbies`; the existing forum gets the tags once, own tags and posts stay. **Board Game Arena** is a choice under **Game & Language** of an event, and the card links to its start page. `#guide` and `#faq` name the channels. Three new roles without rights or colour. Needs **Update Server** → **Apply Template**. Host-only, no database migration. Staging check passed on 2026-12-31.
- **Looking for players also in Discord** (owner 2026-12-30): a member who looks for players on the website also appears in the channel of that game. One card per channel names everyone who is looking and until when. It pings the game role at most once an hour per channel and disappears when the last search ends. A new member moves it down at most every 15 minutes, and one member causes at most three new posts an hour. Only for searches the website announced for Discord (new optional field `discord` in `PUT /public/v1/me/looking`), so nothing appears before the website is updated. `GET /public/v1/me/members` also shows the own running search. The ping needs game roles that are open for mentions; **Self-Test** names those that are not, and on Staging posts and removes a card without a ping. Host-only, no role or channel change, no **Apply Template**, no database migration. See `docs/public-api.md`. Staging check passed.
- **Say Hi and Follow are frozen on normal member cards** (owner 2026-12-30): they show **Message** and **Say Thanks**, nothing else. Neither was ever on in Production. **Follow** stays for streamers, on their Streamer Card; its switch is now `/server manage` → **Members** → **Follow Streamers** (before: **Member Cards**), off by default. Host-only, no role or channel change, no **Apply Template**, no database migration.
- **Translator: search your language** (owner 2026-12-30): the language list has a **Search** button. It finds a language by its own name, its English name or its code, also without accents and with small typos. Host-only, no role or channel change, no **Apply Template**, no database migration. Staging check passed 2026-12-31.
- **Follow on the Streamer Card** (owner 2026-12-30): streamers switch on **Let Members Follow Me** in `#streamer-setup` under **Edit Settings** (off by default). Their card then has **Follow on GamerHQ**, and followers get one private message per public event the streamer hosts or joins. No role, no ping. It needs **Follow Streamers** → **Turn On**. After the update: **Update Server** → **Apply Template** for the texts. Host-only, no database migration. Staging check passed 2026-12-30 (private messages cannot be tested there).
- **No own role per streamer any more** (owner 2026-12-30): the follower roles `🔴 Streamer • Name` are no longer created, and **Update Server** → **Apply Template** deletes the existing ones. Its preview names each role and how many members have it. The `🎥 Streamer` role stays. Staff who open an old streamer area to someone do it in the channel permissions; the bot keeps such entries. Host-only, no database migration. Staging check passed 2026-12-30.
- **Follow ends when a member leaves, for everyone**: until now this only happened for members with a stored member card. Leaving now also deletes the member's own Say Hi switch, and departures missed while the bot was offline are caught up after the start. Needed before Say Hi and Follow are turned on. Host-only, no role or channel change, no **Apply Template**, no database migration.
- **Monster Hunt: History** (owner 2026-12-30): a fourth button on the card shows members their own last 10 hits, knives, nets and adventures, and the last 5 monsters, beaten or got away. It starts empty with the update. The card and the pinned rules update themselves. Host-only, no role or channel change, no **Apply Template**, no database migration.
- **Monster Hunt: simpler adventures, throwing knives, more monsters** (owner 2026-12-30): trips take 1, 3, 6 or 12 hours, and every hour brings 2 XP, a 50% chance for a throwing knife and a 50% chance for a net. Knives replace potions: one more hit at once, no wait between throws. **Adventure** and **Bag** are separate buttons that explain themselves. 8 new monsters for the ranks F to C, which also appear a little more often. Potions become knives, hunters on the way keep their trip. Host-only, no **Apply Template**, no database migration.
- **Event and streamer pages on the website** (owner 2026-12-28): `GET /public/v1/events` adds `minutes` and `repeat` (weekdays, time zone, last day), so visitors can add an event to their own calendar. `GET /public/v1/streamers` adds `events`: the public events of the next 14 days a streamer hosts or co-hosts, only for streamers who put their card on the website; **Card on Website** says so. Host-only, no role or channel change, no **Apply Template**, no database migration. See `docs/public-api.md`.
- **Translator: only name and picture** (owner 2026-12-30): messages in the translator channel show the display name and picture of the member, no longer the user name behind it. Messages already posted stay as they are. Host-only, no role or channel change, no database migration.
- **Leaderboards are frozen** (owner 2026-12-30) until more members are here: **Top 100 Legends** is gone from `#xp-progression`, **My Progression** and `#faq`, and **Show Me on the Website** no longer asks anyone new (whoever agreed can still press **Hide Me from the Website**). XP, levels and ranks keep counting. Admins turn it on again under `/server manage` → **Community Features** → **Skills** → *Progression & Achievements* → **Configure** → **Leaderboards: Frozen**. The bot updates the channel texts itself at the start. Host-only, no role or channel change, no **Apply Template**, no database migration.
- **Dailies: 2 messages are enough** (owner 2026-12-30), before it was 10. They still need 15 seconds between them. The text in `#xp-progression` follows at the next start; **My Dailies**, the website and the app read the number from the bot. Host-only, no role or channel change, no **Apply Template**, no database migration. Staging check passed 2026-12-31.
- **Announcement for RC75 and RC76** as one reviewed bot post; it replaces the one for RC75, which was not sent.

## [1.0.0-beta.2-rc75] - 2026-12-30

Skill upgrade Progression 0.8.0 → 0.8.1 on the RC74 image. Contains all of `develop`. Needs **Update Server** → **Apply Template** once, and right after the update `/server dev` → **Private Achievements** once per server. From this release on, backups older than 14 days are deleted for good.

- **Announcement for RC75** as a reviewed bot post.
- **Delete Member Data** (for the website's deletion page and Google Play): `/server manage` → **Members** → **Delete Member Data** (owner only) deletes everything stored about one Discord ID, also after the person has left: XP, achievements, events, tickets, applications, suggestions, cards and settings. A preview counts the records first; the deletion is all or nothing and checks every table afterwards. What stays is listed in `docs/MEMBER_DATA_DELETION.md`. Host-only, no database migration, no role change except rank roles of the deleted person.
- **Backups end after 14 days**: the daily job now also deletes snapshots made before updates and goes by age, not only by number. Update rehearsals no longer leave copies of the database behind, and the next release removes the existing ones.
- **Monster Hunt and deals for the app** (owner 2026-12-29): `GET /public/v1/me/hunt` shows the monster and `PUT /public/v1/me/hunt-hit` hits it, by the same rules as the button and `/hit`. `GET /public/v1/deals` lists running deals posted with `/deals`, without giveaways and Amazon.
- **`/deals create` has a category and a last day** (owner 2026-12-29): `category` posts the deal in its own channel (default `#gaming-deals`), `ends` is shown on the card. Host-only, no role or channel change, no **Apply Template**, no database migration.
- **Private messages by topic** (owner 2026-12-29), off by default: on the website members switch on what the bot writes to them privately: new events, giveaways, gaming news and gaming deals. News and deals come as one message a day, deals are marked as advertising, and every message links to the page where it is switched off. Nothing is posted or pinged in a channel. Administrators offer each topic under `/server manage` → **Members** → **Private Messages**, with a preview. New routes `GET` and `PUT /public/v1/me/messages`, which also switch Say Hi and Follow. Host-only, no role or channel change, no database migration, new optional setting `GAMERHQ_WEBSITE_URL`. See `docs/MEMBER_MESSAGES.md`.
- **Partner links are clearly labelled as ads** (owner 2026-12-29): `Anzeige · Ad` and one sentence about the commission stand at the top of every GamerHQ post with a partner link, instead of "Affiliate / referral link" at the end; Amazon texts carry the sentence Amazon requires. Covers the deal, coupon and AI channels, the electricity card and ticket, deal cards and GoCDKeys posts. **Apply Template** updates the pinned texts. Host-only, no database migration.
- **Monster Hunt: shorter way home** (owner 2026-12-29): after **Call Back** the hunter needs as long as it was gone, at most 30 minutes, instead of always 30. Hunters already on the way home get the shorter time too. Host-only, no **Apply Template** needed.
- **Streamer Card, new setup and design** (owner 2026-12-29): `#streamer-setup` has one button per step instead of one form: links (Twitch, YouTube, Kick, TikTok, Instagram, X, Facebook, Threads, Bluesky, Snapchat, Reddit, Discord), games from our library, live times by weekday, next lives as a calendar, language as a dropdown, bio, and settings for time zone and clips. Nothing is public before **Publish Card**. One wrong link does not discard the other ones. The card shows the profile picture, the next two planned lives (title first) in everyone's own time zone, the streamer's next GamerHQ event with a link to its card and one **Follow on …** button per platform (they open the profile). Posted cards get the new design by themselves within 10 minutes and keep their content.
- **`#streamer-clips`** (owner 2026-12-29): everyone reads, streamers and staff post. GamerHQ posts clips only from streamers who turned on **Allow Clips**; it is off by default.
- After the update: **Update Server** → **Apply Template** creates `#streamer-setup` and `#streamer-clips`. The Streamer role may write in `#streamer-clips`. Host-only, no database migration. The website interface has additional fields for links, times and next streams.
- **Hidden achievements stay secret** (owner 2026-12-29): names and conditions of hidden achievements are no longer in this public repository but stored on the server. Nothing changes for members; unlocks, progress and XP stay. After the update, once per server: `/server dev` → **Private Achievements** (until then no hidden achievement can be found; **Self-Test** warns). **Skill upgrade** Progression 0.8.0 → 0.8.1 (its public catalogue no longer contains them), no role or channel change, no database migration. See `docs/MINIGAMES.md`.
- **First Game also counts games picked earlier** (found in the app 2026-12-29): the bot only noticed the moment someone added their very first game, so members who had games in their profile before Progression was enabled never got the achievement. Every 10 minutes the bot now compares up to 25 members per server and gives **First Game** (and the achievement for ten games) to everyone who has the games but not the achievement, once, with its normal XP. Website and app show it right after. Host-only, no role or channel change, no **Apply Template**, no database migration.
- **Past events for the website** (owner 2026-12-29): `GET /public/v1/past-events` lists the public event sessions of the last 60 days with title, game, date and number of sign-ups, never names. Cancelled, private and deleted events are missing. **Self-Test** shows how many there are. Host-only, no role or channel change, no **Apply Template**, no database migration. See `docs/public-api.md`.
- **Staging comes back after a server restart** (found 2026-12-29): the Staging updater starts bot, translator and Staging website again if they were running, and finishes an update the restart interrupted. A container Docker cannot start any more is created again. Server tool only, nothing changes in the bot or on Production. The owner installs the new updater once (`deploy/staging/AUTO_DEPLOY.md`).
- **Event voice is visible, entry only for players** (owner 2026-12-29): if an event has no fixed voice channel, its room now opens under **➕ Create Voice** instead of EVENTS. Everyone sees the room of a public event, only players and staff can enter; the channel status says to join the event first. Private events stay hidden. Host-only, no **Apply Template**, no database migration. Optional new bot right: **Set Voice Channel Status**.

## [1.0.0-beta.2-rc74] - 2026-12-29

Host-only on the RC73 image. Contains all of `develop`. Needs **Update Server** → **Apply Template** once for the electricity card.

- **Announcement for RC70 to RC74** replaces the unsent one for RC70 to RC73.
- **Pinned rules in `#counting` follow new texts again** (found on Production 2026-12-29): the copy posted once a day looked like a second rules message, so the pin kept its old text and **Apply Template** reported an error. The copy is now removed first and posted again with the new text. Host-only, no **Apply Template** needed.
- **Weekly electricity offer in `#random-coupons`** (owner 2026-12-29): a card with a picture, three steps and the button for a private ticket, every Sunday at 18:00 (Berlin); the old card disappears. It offers the 10 € voucher (Amazon or Instant Gaming) that GamerHQ sends once its commission has arrived, and does not name the electricity partner. The pinned text is now mainly about coupons. **Apply Template** posts the first card; day, **Post Now** and **Turn Off** are under `/server manage` → **Community Features** → **Electricity Offer**. The separate Awin coupon bot can be selected under **Integrations** → **Awin Coupons** and may then post in `#random-coupons` only. Host-only, no role change, no database migration, new optional setting `AWIN_BOT_ID`.

## [1.0.0-beta.2-rc73] - 2026-12-29

Skill upgrade on the RC72 image: Translator 0.1.0 is new and stays off. Contains all of `develop`. Needs **Update Server** → **Apply Template** once for the deal channels.

- **Announcement for RC70 to RC73** as a reviewed bot post.
- **Say Hi and Follow need a switch** that is off by default: `/server manage` → **Members** → **Member Cards** → **Turn On**, once the privacy text on the website covers them.
- **Follow a member** (owner 2026-12-29): whoever turns on **Let Members Follow Me** (off by default, under **Preview member card**) gets a **Follow** button on their card. Followers get one private message when the member joins a public event. Private events are never named, a recurring event only once. Host-only, no database migration.
- **Say Hi on member cards** (owner 2026-12-29): the bot sends the member a private message with the sender's name and a link to their profile. Once a day per member, at most 5 members a day. **Say Hi** on the own card turns these messages off. Host-only, no database migration.
- **Message button on member cards** (owner 2026-12-29): every card in `#membercards` and `/profile` of another member have a **Message** button that opens the Discord profile, where one can write to them. The bot sends nothing. Existing cards get it by themselves in the 10-minute passes. Host-only, no role or channel change, no database migration.
- **Translator Skill 0.1.0 included** (owner 2026-12-29): the Skill of the translator channel is now part of the bot image, on Staging no longer as a trial. It stays off until the owner enables it and needs its translation service on the server. The release check accepts a new Skill when `skill-upgrade.json` names it with version, checksum and entry point. **Skill upgrade, not Host-only**; no `.env` or `compose.yaml` change, no database migration. See `docs/TRANSLATOR.md`.
- **Gaming-specific deal channels** (owner 2026-12-29): `#pc-gear-deals` is now `#headset-deals`, `#setup-deals` is `#mouse-keyboard-deals` (no chairs or desks any more) and `#tech-deals` is `#pc-parts-deals`. New are `#controller-deals` and `#monitor-deals`. Each has a matching text, and the Amazon bot may post in all six. Channels keep their ID, history and pins; names changed by hand stay. After the update: **Update Server** → **Apply Template** (creates the two channels, renames and sorts once, one **Undo**). Host-only, no database migration. `/server pinned-messages` now splits its channel list into two menus above 25 channels, the Discord limit.
- **Website: profile and game library answer faster** (2026-12-29): `GET /public/v1/me/profile` reads the stored roles and games once instead of once per option (7 instead of 116 database queries), and `GET /public/v1/games` goes through the member list once instead of once per game. Before, the whole bot waited meanwhile. The answers are unchanged. Host-only, no role or channel change, no database migration.
- **Game name links to the official website** (owner 2026-12-28): on event cards, in their copy in the game channel and under **Details**, the game in the *Game* field opens the official website of that game. Known names, short names and spellings work (for example PoE2); free text such as "Party & Chill" stays plain text. Posted cards are updated once by themselves. Host-only, no role or channel change, no database migration.
- **Monster Hunt: adventures, potions and nets** (owner 2026-12-29): **Adventure & Bag** on the card sends a member's hunter away for 3, 6, 12 or 24 hours. It cannot hit meanwhile, but brings XP and with luck a potion (next hit counts double) or a net (the monster stays 1 hour longer), each usable once an hour. **Call Back** brings it home in 30 minutes with the share of the trip it made, rounded down. Every hit now gives 2 XP. Host-only, no role or channel change, no database migration.
- **Dailies: two monster hits** replace the post in `#hobbies` (owner 2026-12-29). Reacting, 10 messages and 30 minutes in voice stay. The text in `#xp-progression` follows at the next start.
- **Counting: the bot joins in more often** (owner 2026-12-29): after 8 to 18 right numbers, at random, so two members cannot simply alternate. A member who sends the same number within 3 seconds after the bot is not blamed. Host-only.

## [1.0.0-beta.2-rc72] - 2026-12-29

Skill upgrade Event Manager 0.1.16 → 0.1.17 on the RC71 image. Contains all of `develop`. No **Apply Template** needed. Before a rollback, remove every **Last Date** that was set.

- **Weekly team report** (owner 2026-12-28), off by default: once a week a private staff channel gets new members, how many stay, hours together in voice and event sign-ups, compared with the week before. Totals only, no names. Under `/server manage` → **Logs** → **Weekly Report** with channel, day and preview. No new permission, no role or channel change, no database migration. See `docs/WEEKLY_REPORT.md`.
- **Own invite link per streamer** (owner 2026-12-28), off by default: streamers get their link with **My Invite Link** in the streamer guide. `/streamer-invites` shows the team how many new members came through each link and how many are still here after 7 days, in numbers only. The member ID is kept until that check, at most 7 days. An administrator turns it on in `/streamer-invites`. No new permission, no role or channel change, no database migration.
- **Game chats in bulk finish and stay in order** (found on Staging 2026-12-28): **Split Games by Letter** puts Games E–L, M–R and S–Z directly below Games A–D; they could land between other categories. A server that was split before gets the correction in the same review, for the order only. **Initialize Missing Chats** no longer stops halfway because the confirmed review ran out after four minutes, and shows its progress while it creates chats. Host-only, no role or access change, no database migration.
- **Self-Test tries a real event on Staging**: after each Staging deploy the bot creates a private test event with a last date, checks its sessions, edits it and deletes it again. Nothing appears in Discord. Production stays read-only. No database migration.
- **Last date for recurring events** (#152): on the weekday page, **Last Date** ends the event after that day. Without a date it repeats as before. Details show "until …", and the event closes 72 hours after its last session. Needs Event Manager 0.1.17; no database migration, no role or channel change.
- **Join and Apply wait instead of failing** (found on Staging 2026-12-28): while GamerHQ was updating another event's chat, a click on a public event card answered "Event Manager is not ready". It now waits up to 5 seconds for that update. Host-only, no database migration.
- **Translator channel** (owner 2026-12-25): one channel where everybody writes in their own language with `/say` and reads with **Translate** in their own language; only the reader sees the translation. The bot posts in English with the member's name and picture. Off by default and only with the new Translator Skill and its own translation service on our server; no outside provider. The channel is added to Discord's default channels, so members who join later see it in their channel list. Settings under `/server manage` → **Community Features** → **Skills**. No new bot permission, no role change, no database migration. See `docs/TRANSLATOR.md`.

## [1.0.0-beta.2-rc71] - 2026-12-28

Host-only on the RC70 image; Skills unchanged. Contains `develop` up to #913, without the translator channel (#886). No **Apply Template** needed.

- **New applications ping the owner** (owner 2026-12-28): an application from Discord or the website opened its private ticket silently, so nobody noticed it. The entry in the private `#ticket-logs` now mentions the server owner once, with the link to the ticket and never with the answers; it also does so if the private chat could not be finished. Host-only, no role or channel change, no database migration.
- **Move Conversation for moderators** (#658): right-click a message → *Apps* → **Move Conversation**, choose the messages (up to 25) and an open public channel, topic or a new forum topic. GamerHQ posts copies with name, picture and time, checks them, deletes the originals and leaves a short link behind. If anything goes wrong, the originals stay. No new permission, no role or channel change, no database migration.
- **Event applications with one click less** (#905): after the answers, **Submit Application** sends them directly; the separate Preview step is gone. The answers stay visible for a last look, and the check for changed questions, answers and free places still runs before anything is saved.
- **Assign Organizer explains itself** (#905): if the chosen player is not an event member or lacks the needed role, the screen says so instead of showing an internal error.
- **Streamer Schedule names the right day** (found on Staging 2026-12-28): a slot that repeats on Wednesdays but starts on a Tuesday was listed as "Tuesday, every week". It now shows its repeat days. Host-only, no database migration.

- **Website applications without membership** (owner 2026-12-28), off by default: visitors who are not on the server can apply with an e-mail address or their Discord sign-in. The application arrives in a private staff channel, pings the owner once, has a **Delete** button and is deleted automatically after the number of days the owner sets. `/applications website` switches it on after a preview and then creates the private channel. Contact details never reach the database, the ticket log or the bot log. New routes `GET`/`PUT /public/v1/applications`. Host-only, no database migration. See `docs/public-api.md`.

## [1.0.0-beta.2-rc70] - 2026-12-28

Skill upgrade Event Manager 0.1.15 → 0.1.16 on the RC69 image. Contains all of `develop`. No **Apply Template** needed.

- **Streamer slots start with the right settings** (found on Staging 2026-12-28): **Create Event** in a streamer's request opened a private one-time event, which would never appear in `#events` or `#streamer-schedule`. It now starts public and, for a weekly request that names the day, repeats on that day, starting with the next one. The requested time is shown to the team instead of being written into the public description. The weekday page stays usable when Discord did not take an answer in time. Host-only, no database migration.
- **Streamer Card accepts `twitch.tv/name`** (found on Staging 2026-12-28): a link without `https://` was refused and everything typed in the form was lost. The error text now names an example. Host-only, no database migration.
- **Apply as Streamer opens again** (found on Staging 2026-12-28): the form had a question longer than Discord allows, so the button on the applications board only answered with an error, since RC38. The question on the form is shorter now; saved applications and the website application stay as they are. A test checks every application form against the limits. Host-only, no database migration.
- **Streamer schedule stays readable with many slots** (found while walking through the streamer journey, 2026-12-28): `#streamer-schedule` was cut off after 1990 characters, which could break a **Join** link and drop the note on how to apply. It now shows whole entries only and says how many more there are. The note links to `#applications` and to `#streamer-guide`, where the request button is, instead of `#streamer-lounge`. **Assign Organizer** and the hint after **Create Event** say that Event Managers can hand over a slot and that streamers are eligible. Updates by itself. Host-only, no role or channel change, no database migration.
- **Self-Test covers the feature channels**: it now also checks the XP guide, Counting, Monster Hunt, Coin & Dice, the event calendar and the stream schedule (channel, bot permissions, message). The automatic run waits for the Skills, so it no longer reports two false failures at each start. Read-only, staff only, Host-only, no role or channel change, no database migration.
- **Add Player without an invitation** (#551): with Event Manager 0.1.16 the host or an event manager adds a player directly. The player is in every upcoming session, sees the event chat and gets a private message that also says how to leave. Until 0.1.16 is installed, and for imported or application events, Add Player keeps sending invitations. No role or channel structure change, no database migration.
- **Status per area in `/server manage`** (roadmap *Admin UX simplification*, steps 3 and 4): the start screen shows ✅, 💡, ⚠️ or ❌ and the number of open points per area, taken from the read-only Server Check; each area names its first three points with the next step. The unreachable old *Repair / Setup* panel is removed, and two hints that named a button that does not exist now say **Update Server** → **Apply Template**. Staff only, Host-only, no role or channel change, no database migration.

## [1.0.0-beta.2-rc69] - 2026-12-28

Host-only on the RC68 image; Skills unchanged. Contains all of `develop`. Needs **Update Server** → **Apply Template** for the texts in DEALS & SHOPPING, then **Review Compact Catalog** once.

- **Announcement for RC67 to RC69** as a reviewed bot post.
- **Texts in DEALS & SHOPPING on servers with a long history** (Production 2026-12-28): one board that could not be checked stopped the texts of every following one. Each board is now handled on its own and named in the **Apply Template** report. In a channel with a long history the bot continues its own pinned text instead of refusing; without such a pin it still posts nothing by itself. The preview also names boards with an outdated text. Customized texts stay. Host-only, no database migration.
- **Clearer XP in the achievement list** (owner 2026-12-28): in `#xp-progression` the Say Thanks achievements have their own group, *for the honor, no XP*; every other line names its XP. Updates by itself at the next start. Host-only, no XP value, role or channel change, no database migration.
- **Archived PatchBot games come back** (owner 2026-12-28, found with Elden Ring): games hidden before the PatchBot list of 2026-12-20 stayed in the Game Archive, because **Initialize Default Games** never touches a hidden game. **Review Compact Catalog** now also offers to show every archived default game again, with its old chat and history. The owner reviews and confirms. Host-only, no database migration; after the release run it once in Production.
- **Boost goals with their reason** (owner 2026-12-26): `#server-boosters` now lists what each goal is for: 7 boosts for game icons on the game roles, 14 boosts for GamerHQ's own invite link. Reached goals get a ✅. The bot updates the message at its next start. Host-only, no role or channel change, no database migration. See `docs/SUPPORT_AREA.md`.

## [1.0.0-beta.2-rc68] - 2026-12-26

Host-only on the RC67 image; Skills unchanged. Contains all of `develop`. Needs **Update Server** → **Apply Template** for DEALS & SHOPPING.

- **Private message for a hidden find** (owner 2026-12-25): whoever discovers a hidden achievement gets a direct message with its name and XP, once per achievement. Members with closed direct messages still see it in **My Achievements**. Host-only, no role or channel change, no database migration.
- **Number of hidden achievements** (owner 2026-12-25): the list in `#xp-progression` says how many hidden achievements there are, never which. Updates by itself at the next start. Host-only, no role or channel change, no database migration.
- **Achievement list for the website** (owner 2026-12-25): `GET /public/v1/achievements` also lists every visible achievement with description, category, XP and the percent of members who have it. Hidden ones stay out of that list. Host-only, no role or channel change, no database migration. See `docs/public-api.md`.
- **Readable description in event chats** (found by the owner 2026-12-25), step 2 of 2: private event chats now show *Private chat for this event. Plan, talk and meet up here.* instead of an internal marker, existing chats too. Rollback: RC67 accepts the text, RC66 and older do not. Host-only, no role change, no database migration. See `docs/LFG_EVENTS.md`.
- **Monster Hunt: one hit every hour** (owner 2026-12-25), before it was every 2 hours. Rules, card, `/hit` and `#faq` say so. Host-only, no role or channel change, no database migration.
- **Coin & Dice: a link instead of a post** (owner 2026-12-25): **Get Link** (was **Share Result**) gives you a link to send to anyone on the server. It opens your result with picture, date and time, posted by the bot in the thread *Shared Results* under the rules, so `#coin-and-dice` itself stays empty. New commands for any channel: `/roll dice1`, `/roll dice2` and `/roll coin`; only you see the result. The rules name them and update at the next start. With the first link the bot allows itself threads in `#coin-and-dice`; nothing changes for members. Host-only, no role change, no database migration. See `docs/MINIGAMES.md`.
- **DEALS & SHOPPING by topic** (owner 2026-12-25): `#amazon` is gone. Amazon offers go into `#anime-deals`, `#pc-gear-deals` (the renamed `#amazon`), `#tech-deals` and `#setup-deals`; the Amazon bot may post in all four. `#ai-tools` becomes `#ai-news`, `#electricity` becomes `#random-coupons`, still with the electricity comparison. Its private ticket now asks for the current contract, the yearly consumption and the address or meter number; the team answers with up to 5 offers from teleson. Channels keep their ID, history and pins. After the update: **Update Server** → **Apply Template** (creates the three new channels, renames and sorts once, one **Undo**). Host-only, no database migration. Amazon bot access also works when GamerHQ itself is not an administrator (Discord refused it before; rights are now set one target at a time and only as far as GamerHQ holds them), and a problem there no longer stops the channel texts. If a step failed, **Apply Template** stays available and the preview names what is open.

## [1.0.0-beta.2-rc67] - 2026-12-25

Host-only on the RC66 image; Skills unchanged. Contains all of `develop`.

- **Clearer event calendar** (owner 2026-12-25): `#event-calendar` shows each event as its own block: title first, then time, game and language, with host, players and type in small print. A **Details** button opens the event card instead of the old **Join** link, which never joined directly. The bot changes the existing message by itself. Host-only, no role or channel change, no database migration. See `docs/LFG_EVENTS.md`.

- **Event chats: prepared for a readable description** (found by the owner 2026-12-25): private event chats show the internal marker `skill-resource:…` as their channel description. The bot now also accepts *Private chat for this event. Plan, talk and meet up here.*; the release after this one writes it. Two steps, so that going back one release never locks an event chat. Nothing changes in Discord yet. Host-only, no role or channel change, no database migration. See `docs/LFG_EVENTS.md`.

## [1.0.0-beta.2-rc66] - 2026-12-25

Host-only on the RC65 image; Skills unchanged. Contains all of `develop`.

- **Donations text** (owner 2026-12-25): `#donations` now says that everything goes back into the community: server and bot, community events, and a thank-you for the team. Donations themselves are still not open. The bot updates the message at its next start. Host-only, no role or channel change, no database migration. See `docs/SUPPORT_AREA.md`.
- **Top 100 for the website** (owner 2026-12-25): new `GET /public/v1/me/leaderboard` with the 100 members with the most XP, whatever their rank, for signed-in members; who hid themselves is not listed. `GET /public/v1/leaderboard` stays limited to members who chose **Show Me on the Website**, now with their place. That button says that under 16 a parent has to agree. Host-only, no role or channel change, no database migration. See `docs/public-api.md`.
- **My GamerHQ loads faster** (website project 2026-12-25): the bot asked Discord twice for every part of the page. Reads now remember a confirmed sign-in for 60 seconds and use the bot's live member list; changes still ask Discord each time. The own achievements need fewer steps, and their percentages are counted at most once a minute. The answers keep their fields. Host-only, no role or channel change, no database migration. See `docs/public-api.md`.
- **Event filter by host and players for the website** (website project 2026-12-25): `GET /public/v1/me/events` adds `hosts` and `playerNames` for signed-in members. Players appear only while their member card is visible on the website; `players` stays the full number. The public `/public/v1/events` still has no names. Host-only, no database migration. See `docs/public-api.md`.

## [1.0.0-beta.2-rc65] - 2026-12-25

Host-only on the RC64 image; Skills unchanged. Contains all of `develop`.

- **Minigame achievements** (owner 2026-12-24): 15 new achievements for `#counting` and `#monster-hunt`, 12 of them hidden. **Apply Template** adds them once and renews `#xp-progression`; counting starts then. The website can show how many percent of the members have each achievement (`GET /public/v1/achievements`, `percent` in the member's own list), without names, dates or how to get a hidden one. Host-only, no role or channel change, no database migration. See `docs/MINIGAMES.md` and `docs/public-api.md`.
- **Streamer guide: event voice, event chat and community** (owner 2026-12-24): *What you get* in `#streamer-guide` now says that every slot has its own chat, that the streamer opens its voice channel at any time, and that this is how a real community grows. After the update: **Update Server** → **Apply Template**.
- **Monsters get away** (owner 2026-12-24): a card in `#monster-hunt` counts down how long the monster stays, 2 to 3 hours for every rank. If nobody beats it in time, its card disappears without XP and a new monster takes its place. A beaten card counts down to the next monster. Host-only, no role or channel change, no database migration.
- **What each chat is for** (owner 2026-12-24): `#guide` (new part *Which chat?*), `#faq`, the **Get Started** tour and the daily post in `#gaming-chat` now say it: `#general` for anything, `#gaming-chat` for games in general and finding a group, a game's own channel only for that game, with its updates and patch notes posted there automatically. Other guide and FAQ lines are shorter, because both messages were at Discord's 2,000-character limit. `#guide` and `#faq` update on start, the daily post with **Apply Template**. Host-only, no role or channel change, no database migration.
- **Game night vote in Discord** (owner 2026-12-24): members vote in the new post *Game Night Vote* in `#discussions`, or with **Game Night Vote** in the pinned post there. One vote per week, changeable; the post shows the standings, never who voted. After a week with votes the post names the winner once and the event team gets the result in `#staff-suggestions` as before. The website routes `GET`/`PUT /public/v1/me/vote` are removed. `#guide` links the forum. **Apply Template** creates the post. Host-only, no role or channel change, no database migration.
- **Player numbers per game for the website** (website project 2026-12-24): `GET /public/v1/games` adds how many members play a game, on which platforms and what else they play. Totals only, and only for games with at least 8 players. Host-only, no database migration. See `docs/public-api.md`.
- **Fix: the Apply Template preview named only part of the new Streamer area**: when `#streamer-guide` is missing, the full report now also lists the voice channels that are created.
- **Follow us** (owner 2026-12-24): `#vote-for-gamerhq` shows buttons for GamerHQ's own Twitch, TikTok, YouTube and Reddit, and `#guide` mentions it. The links in `data/support/gamerhq_channels.json` also open **Get Featured** in `#streamer-guide`, which only names the platforms. **Apply Template** updates both guides. Host-only, no database migration.

## [1.0.0-beta.2-rc64] - 2026-12-24

Host-only on the RC63 image; Skills unchanged. Contains all of `develop`.

- **Streamer guide, welcome and voice** (owner 2026-12-24): `#streamer-guide` is its own read-only channel again and starts with what streamers get; the pinned `#streamer-lounge` post is shorter. Whoever gets the Streamer role is welcomed once in the post *New Streamers* in `#streamer-lounge`. New 🔊 Streamer Lounge and ➕ Create Streamer Voice, visible to streamers and staff only. **Get Featured** opens a private chat with the event team about showing a stream on GamerHQ's own channels; it stays hidden until `data/support/gamerhq_channels.json` holds their links. **Apply Template** creates the channels and updates the texts. Host-only, no new role, no database migration. See `docs/STREAMER_HUB.md`.
- **Faster event changes** (measured 14 to 15 seconds on Staging): joining, leaving and answering an invitation now answer as soon as the choice is saved, in Discord, in the app and on the website. Event chat, access and event card follow right after, one change after the other per event; if that fails, a second message says so. A change during such an update (for example Join right after Leave, or two members at once) now waits for it instead of being refused. Host-only, no role or channel change, no database migration.
- **Fix: Join and Leave failed for up to 15 minutes after a restart**: a restart in the middle of an event's Discord update left a lock that was only released after 10 minutes. The bot now releases it at the first check after the start and repeats the update.
- **Fix: only the first 25 games could be chosen for an event** (owner 2026-12-24): **Preview** → **Game & Language** now lists every library game over several pages (**Previous Games**, **Next Games**), and **Search Game** finds one by name or alias, for example Path of Exile. New choices **Other Games** and **Party & Chill** for events without one library game. Host-only, no role or channel change, no database migration.
- **Fix: archived channels in the website news**: old announcements named channels merged on 2026-12-22 as "a channel"; they now show the channel that replaced them, once per *New channels* line.
- **Community numbers for the website** (website project 2026-12-24): `GET /public/v1/pulse` gives voice hours, unlocked achievements and events of the last 7 days and the five most chosen games. Totals only, no names or IDs. Host-only, no database migration. See `docs/public-api.md`.

## [1.0.0-beta.2-rc63] - 2026-12-24

Host-only on the RC62 image; Skills unchanged. Contains all of `develop`.

- **Fix: raw placeholder in the website news**: `GET /public/v1/news` returned `{event-announcements}` in the announcement of 2026-12-20. Leftover channel placeholders now become the name of today's channel, also for merged channels.
- **Own streamer card for the website** (owner 2026-12-23): a signed-in streamer can read and change their Streamer Card and decide whether the public website shows it, the same as in `#streamer-lounge`. No database migration. See `docs/public-api.md`.
- **Coin & Dice, the third minigame** (owner 2026-12-24): new channel `#coin-and-dice` in 🎲 MINIGAMES with the buttons **Flip a Coin**, **Roll 1 Die** and **Roll 2 Dice**. The channel is read-only and only the member sees the result, with a picture of the coin or the dice. **Share Result** posts it with the date and time of the roll, once per roll and only by the member who rolled. No XP, nothing to win or lose. **Apply Template** creates the channel. Host-only, no role change, no database migration. See `docs/MINIGAMES.md`.

## [1.0.0-beta.2-rc62] - 2026-12-24

Host-only on the RC61 image; Skills unchanged. Contains all of `develop`, now with private temporary voice (#688).

- **Mobile app sign-in**: the website's Caddyfile keeps the `Authorization` header under `/api/app/v1/`, where the app signs in with it, and still removes it everywhere else. Template only; the bot is unchanged.
- **Monster Hunt, the second minigame** (owner 2026-12-24): new channel `#monster-hunt` in 🎲 MINIGAMES. Monster cards from rank F to SSS appear one after another, the stronger the rarer (48 own monsters with pictures, most of them in the common ranks). Members press **Hit** or use `/hit` once every 2 hours; the damage is random and grows a little with the rank. Everyone who hit a beaten monster gets the same XP (10 to 300). **Apply Template** creates the channel, adds the XP source `minigames` and renews `#xp-progression`. Host-only, no role change, no database migration. See `docs/MINIGAMES.md`.
- **Fix: members who left the server stayed on event cards** (owner 2026-12-24): the bot now takes them out of their events, usually within a minute, and refreshes card, calendar and player count. Older cases are cleaned up at the first check after the update. If a host leaves the server, the event stays as it is for staff to decide. Host-only, no role or channel change, no database migration. The private event chat also forgets their access, without the user lookup that two-server mode refuses (Staging showed the Event Manager as degraded).
- **Public API: Top 100 Legends and news** for the app and the website (owner 2026-12-24): `GET /public/v1/me/legends` gives signed-in members place, name and level, no XP; `GET /public/v1/news` gives the announcements the owner sent through the bot, without the technical part, IDs or member names. Host-only, no database migration.
- **Private temporary voice**: the voice controls (`/voice manage`, **Manage Voice**) get **Make Private** / **Make Public**. A private room is hidden for everyone except the owner, people inside, staff and invited players; **Invite a player** gives access in a private room. Make Public restores the saved permissions. The open controls always show the current state (Private or Public). The pinned text in `#manage-voice` (**Apply Template** renews an existing pin; a text the owner customized stays), the guide and `#faq` explain it. Host-only, no database migration.

## [1.0.0-beta.2-rc61] - 2026-12-24

Host-only on the RC60 image; Skills unchanged. Private temporary voice (#688) stays on `develop`.

- **Languages in the Web API** (part of *Languages and game on events*): public events, a member's own events and streamer cards return their language codes, so the website and the app can show the flags. The website question before showing a streamer card names the languages too. No database migration.
- **Dailies and XP history for the website** (owner 2026-12-23): a signed-in member can read their own Dailies of today and their own XP history, the same as **My Dailies** and **Recent XP** in Discord. Read-only, no database migration. See `docs/public-api.md`.
- **Same XP for every event** (owner 2026-12-24): taking part gives 50 XP, whether the event is official or not (before 40 and 75). Hosts still get 50 XP on top, and time in voice is normal Voice XP. **Apply Template** changes the value once and renews `#xp-progression`. Host-only, no role or channel change, no database migration.
- **Hidden achievements stay private** (owner 2026-12-24): the bot no longer posts in `#xp-progression` when someone finds one. Members see theirs under **My Progression** → **My Achievements** and on the website; the text there says so. Only *GamerHQ Legend* is still announced.
- **Collab search cards for streamers** (owner 2026-12-23): the pinned post in `#streamer-lounge` gets **Find Collab Partners**. A streamer says team size (2 to 5+), length (1–4 weeks), the stream language of the project (suggested from the Streamer Card, shown as flags), games and the idea; the link comes from the Streamer Card. The card is a post with the tag *Collab* in the same forum, so only streamers and staff see it. Others press **I'm Interested** and plan it in the post; the searching streamer or staff press **Close Search**. **Apply Template** updates the pinned post and lists it in the preview. Host-only, no role, channel or permission change, no database migration.
- **Fix: new channels became no default channels** (seen on Staging and Production 2026-12-24): Discord rejected the whole update when one of the existing default channels was no longer visible to @everyone, or when an answer in the onboarding questions named a deleted role (for example a removed game). **Apply Template** now leaves both out and names them. The preview of **Update Server** now names missing default channels, so **Apply Template** stays available for them.

## [1.0.0-beta.2-rc60] - 2026-12-24

Host-only on the RC59 image; Skills unchanged. Private temporary voice (#688) stays on `develop`.

- **Counting: owner feedback** (2026-12-24): when two members send the same number, the second one is wrong and the count starts over. No fixed end any more: every full thousand is celebrated and the count goes on; the texts say "Let's see how far we can get" instead of promising a gift. The rules are posted again once a day (yesterday's copy is removed, the pinned one stays).
- **Old LFG roles** (owner 2026-12-24): **Apply Template** and **Cleanup Roles** now also find the 🔔 … LFG roles that GamerHQ no longer had on record: only with this exact name, without permissions and without members. That frees the role slots for the rank steps IV–I.
- **Apply Template** names Discord's reason when new channels cannot become default channels for new members, and logs it.

## [1.0.0-beta.2-rc59] - 2026-12-24

Host-only on the RC58 image; Skills unchanged. Private temporary voice (#688) stays on `develop`.

- **Counting, the first minigame** (owner 2026-12-24): new category 🎲 MINIGAMES with `#counting`. Members count to 1,000 together; a wrong number or the same member twice in a row starts over. The bot joins in three times a day, and at 1,000 it announces a gift and tells staff. Needs the **Message Content Intent** switch in the Discord Developer Portal; without it the bot runs normally and the game stays paused. **Apply Template** creates the category below EVENTS, the order of all others stays. No role change, no database migration. See `docs/MINIGAMES.md`.
- **Top 100 Legends** (owner 2026-12-24): a list of the 100 members with the most XP among everyone who reached Legend. New button under `#xp-progression` and in My Progression; Legends also see their own place there. Shows names and levels, not XP. No new role, no database migration, Skill unchanged.
- **Faster way to Staging** (owner 2026-12-24): CI runs the offline tests in parallel, and the Staging updater looks for a new `develop` every 3 instead of 10 minutes (after the owner re-runs the installer). Same tests and required checks; no bot change.
- **No daily XP limits** (owner 2026-12-24): voice, chat, events and Say Thanks no longer stop at a "max XP/day". Event XP is corrected to the accepted values where the server still had the old ones (taking part 40, hosting 50, official event 75 instead of 25/40/50). **Apply Template** changes the values once and renews `#xp-progression`, which also drops the words "(no limit)" after *level* (owner 2026-12-24: *Legend · Level 100+* is enough); under **XP Sources**, *Daily XP limit* can be left empty (no limit) or set again. Host-only, no role or channel change, no database migration.
- **Staging gets the full game library** (owner 2026-12-23): Staging runs in two-server mode, where startup skipped the game catalog, so it kept the old 60-game library and could not show the 142 games Production offers. Startup now adds missing library games there too (hidden, without roles or chats). Owner steps: [Bring Staging closer to Production](docs/SERVER_CONFIGURATION_PARITY.md#bring-staging-closer-to-production). Production startup is unchanged.
- **Say Thanks on member cards and profiles** (owner 2026-12-24): every card in `#membercards` and `/profile` of another member have a **Say Thanks** button, once a day per member and without a shared event. Same XP and private achievements as thanks from an event; the answer is private. Existing cards get the button step by step within the 10-minute passes. **Apply Template** renews the text in `#xp-progression`; the FAQ explains it too. Host-only, no role or channel change, no database migration.
- **Fix: Say Thanks answered "unavailable" although it was sent** (found on Staging 2026-12-24): when the private achievement message could not be delivered, the member saw an error. Only the message is skipped now; thanks, XP and achievements were always counted.
- **Languages and game on events** (owner 2026-12-24): events get a main language and optionally a second one, shown as flags on the event card, in Details, `#event-calendar`, `#streamer-schedule`, Discord's event list and Announce Event. Set under **Preview** → **Game & Language** (before: **Game**); the builder says *Not set* while game or language is missing. The streamer card gets *Stream languages*; official events use them until they have their own choice. Choosing a library game there now also updates the game channel copy. No Skill change, no role, channel or permission change, no database migration.
- **Documentation**: new [platform overview](docs/PLATFORM_OVERVIEW.md) for the website and app projects (product, data model, Web API, gaps); README, roadmap, architecture, commands and Web API reference brought to the RC51 state. No code change.
- **RAM limit for the Production bot**: each approved release limits the bot container to 512 MB RAM without swap, like Staging. Set by the update script, because a changed `compose.yaml` would stop the release button. If the limit cannot be set, the release continues and the log says so. No bot behaviour or database change.

## [1.0.0-beta.2-rc58] - 2026-12-24

Host-only on the RC57 image; Skills unchanged. Only the website code of #776 and #781 on RC57.

- **Game night vote on the website** (owner 2026-12-23): signed-in members vote once a week which game the next game night should be about. The website shows counts only; after the week the team gets the result once in the private `#staff-suggestions` and can create the event. No database migration.
- **Achievement collection and game channels for the website** (owner 2026-12-23): a signed-in member can read their own achievement collection, the same as **My Achievements**, and gets the link to a game's channel if they can open it. No database migration.

## [1.0.0-beta.2-rc57] - 2026-12-24

Skill upgrade Progression 0.7.0 → 0.8.0 on the RC56 image. Only the code of #780, #782, #784, #785 and #786 on RC56; the other changes on `develop` are not part of it.

- **Buttons in the pinned forum posts** (owner 2026-12-22): the bot's welcome posts in `#discussions` and `#hobbies` get buttons, like the streamer guide. Discussions: **Topic Idea**, **Suggest an Event**, **Submit Suggestion**. Hobbies: **Choose My Hobbies**, **Posts for My Hobbies**, **Topic Idea**. Answers are private; the buttons use the existing forms and hobby roles. **Apply Template** updates the existing posts in place and lists the change in the preview. No new role, channel, permission or database migration.
- **No level cap** (owner 2026-12-23; Progression 0.7.0 → 0.8.0): members keep levelling after Level 100 with the same XP curve; Legend stays the top rank and is shown as *Level 100+*. **Apply Template** lifts the shipped cap once and renews `#xp-progression`; under **Level Curve**, *Maximum level* can be left empty (no limit) or set to a cap, which is then kept. No role or channel change, no database migration.
- **Rules gate and tutorial dropped** (owner 2026-12-23; never released): menu, join handling and tutorial buttons are removed from the code. Where it was tried (Staging), **Apply Template** deletes *📜 Rules Pending*, *🌱 New Member* and `#🎓・tutorial`: only the resources the bot stored, only roles without permissions and only a channel without messages from others. No database migration.
- **Welcome post for new members** (owner 2026-12-23): when someone joins, the bot can post one short welcome with a link to `#guide` in the channel Discord uses for join messages (GamerHQ: `#introductions`). Off until turned on under `/server manage` → **Members** → **Welcome Post** (**Turn On**, **Edit Text**). Only the new member is pinged; no post for bots, quick rejoins or beyond 5 joins in 10 minutes. No role or channel change, no database migration.

## [1.0.0-beta.2-rc56] - 2026-12-23

Host-only on the RC55 image; Skills unchanged. Only the website code from `develop`. The public API is off by default.

- **Looking for players on the website** (owner 2026-12-23): a signed-in member can show for 1, 2 or 4 hours that they look for players in one of their games. Other signed-in members see it on the member cards; nothing is posted in Discord. No database migration.
- **Member cards on the website** (owner 2026-12-23): signed-in members can browse the cards from `#membercards`, with rank, level and achievements. Everyone can hide their own card there; the choice ends when they leave the server. Same switch as the profile. No database migration.
- **Faster saving of many choices** (owner 2026-12-23): more than two game or profile choices saved together now go to Discord as one change instead of one request, and one member card refresh, per role. Applies to the website and the game selection in Discord. No database migration.
- **Own progress on the website** (owner 2026-12-22): the public API can answer a member who signed in with Discord with their own level, rank, XP sources and achievements. Off unless `GAMERHQ_PUBLIC_API_CLIENT_ID` is set. Nobody can read another member. See `docs/public-api.md`.
- **Website leaderboard, opt-in** (owner 2026-12-22): My Progression gets **Show Me on the Website** while the public API is on. Only members who confirm appear, with server name, rank, level and total XP; hiding or leaving the server removes them. No database migration. See `docs/public-api.md`.
- **Streamer cards on the website, opt-in** (owner 2026-12-22): the pinned `#streamer-lounge` post gets **Card on Website** while the public API is on. Only streamers who confirm appear, with the content of their card; hiding, losing the role or leaving the server removes it. No database migration. See `docs/public-api.md`.
- **Read-only API for the public website** (owner 2026-12-22): a separate, disabled-by-default listener with public events (player counts only) and the selectable games. Own port and secret, GET only, no member names or Discord IDs. Nothing changes in Discord. See `docs/public-api.md`.
- **Server setup for the public website** (owner 2026-12-22): scripts for the private connection between bot and website, the website containers (Staging first, then Production) and HTTPS. `compose.yaml`, database and bot behaviour stay unchanged. See `docs/WEBSITE_SERVER.md`.
- **Members can change their profile on the website** (owner 2026-12-23): games, platforms, hobbies, notifications, optional age and gender, About Me texts and the website leaderboard, through the same services as in Discord. Off unless `GAMERHQ_PUBLIC_API_MEMBER_WRITES=true`. No database migration.
- **Sign-in with Discord for the website** (owner 2026-12-23): `deploy/website/sign-in.sh` switches it on or off per target, checks the application with Discord first and restores the previous settings if a step fails. No database migration.
- **Members can join events on the website** (owner 2026-12-23): sessions of the next four weeks, join, skip or leave, answer invitations and switch reminder DMs, through the same Event Manager steps as the event card. Private events are shown to their members only; applying and hosting stay in Discord. Same switch as the profile. No database migration.
- **Requests from the website** (owner 2026-12-23): support tickets, event ideas, team applications, suggestions and game suggestions, with the own list and its status. They end in the same private tickets and staff cards as the forms in Discord. Same switch as the profile. No database migration.

## [1.0.0-beta.2-rc55] - 2026-12-23

Host-only on the RC54 image; Skills unchanged. Only the code of #767 on RC54.

- **Fix: Event Manager health stuck on a deleted event whose chat channel is gone** (#767): the imported, deleted event `event:series-1` kept refreshing its retained area after its channel had been removed in Discord; every refresh failed (*The previously bound event channel is missing*) and Skill health stayed *requires attention*. **Clean Up Event** does not offer imported events. For an event area with chat off, the Host now closes the area once the channel list confirms the channel (and its marker) is gone; nothing is created or deleted in Discord.

## [1.0.0-beta.2-rc54] - 2026-12-23

Host-only on the RC53 image; Skills unchanged. Only the code of #757 and #758 on RC53.

- **Fix: events stuck after a bot restart** (#757): Event Manager holds a per-event claim (`effect.v1:<event>`) while it synchronizes Discord resources. The server move stopped the bot in between and left `effect.v1:series-1`; every later synchronization of that (deleted) event failed with `ManagementConflictError` and Skill health stayed *requires attention*. `services/event_claim_recovery` clears only claims older than the current bot process and at least 10 minutes old; event data is not touched. The next Skill tick then finishes the event as designed.
- **No more private `#my-events` channels** (#757, owner decision 2026-12-23): the **My Events** button is enough. Existing bot-created `my-events` channels are removed automatically; no new ones are created.
- **Fix: `/server manage` answers Discord first** (#758): the menu claims its private reply before any other work. An expired interaction (`404 / 10062`) is logged in one line with its age, and an error message that can no longer be delivered does not raise a second error.
- **Fix: private `#bot-log` accepts the linked GamerHQ Staff role** (#758): change notices treated the channel as unsafe and were never delivered. If the channel is unavailable, the log and **Server Check** now name the reason, once. Change notices held back so far may now appear in the bot log with **Apply to Setup** / **Revert Change**.

## [1.0.0-beta.2-rc53] - 2026-12-23

Host-only on the RC52 image; Skills unchanged. Only the code of #752 and #754 on RC52; the other changes on `develop` are not part of it. First release on the new server.

- **Fix: Discord's new channel types** (#752): Discord created a hidden channel of a type discord.py 2.7.1 does not know (type 20, "server-hub"); every REST channel list then failed with `InvalidData`, which broke **Review System Messages**, My Events synchronization and other channel checks. `services/guild_channels.fetch_channels` skips unknown types like the gateway cache already does.
- **Event cards show the reason** (#752): Join, Leave, Share, Details and Join Voice on a public event card show the member-facing reason and log it instead of one generic error.
- **Fix: one stuck event area no longer blocks every public event card** (#754): an event chat whose Host synchronization keeps failing stays marked `synchronizationPending`, which makes Event Manager health *DEGRADED*; the Host then refused Join, Leave, Share and Details on **all** public cards ("Event Manager is not ready"). Public card actions are now admitted for exactly this health state. The reason a managed event area fails to synchronize is now logged (`Managed event area synchronization failed … detail=…`), also for **Sync Event**.

## [1.0.0-beta.2-rc52] - 2026-12-22

Skill upgrade on the RC51 image: Event Manager 0.1.13 → 0.1.15. Host code of #738, the channel layout (#737, #743) and the Production release by approval. Staging-checked by the owner 2026-12-22.

- **Join once for recurring events** (Event Manager 0.1.14): **Join** on a public recurring event registers for every upcoming session; **Leave** skips one session, **Leave Event Permanently** ends it.
- **Say Thanks in fixed meeting places and the event chat** (Event Manager 0.1.15 + #738): events in an existing voice channel such as Chill Lounge count voice time there and get the 🙏 **Say Thanks** button once per session; events with a private event chat get the button there too. Say Thanks must be on (Skills → XP & Progression → Configure → Say Thanks).
- **Clearer channel layout** (owner 2026-12-22, Staging-checked 2026-12-22, part 1 of 3): START HERE is split into START HERE, **SET UP YOUR PROFILE** and **HELP & FEEDBACK**; MARKETPLACE is now **DEALS & SHOPPING**, `#create-event` → `#suggest-event`, `#server-promotion` → `#vote-for-gamerhq`; categories and channels get a fixed order. `#newbies` is no longer created (merged into `#introductions`, the old channel stays until the owner archives it). **Apply Template** does this once for existing servers: the preview lists every rename and move, channels keep ID, history, pins and permissions, and one **Undo** in the Owner Change Log restores the old layout.
- **One `#events` channel** (owner 2026-12-22, Staging-checked 2026-12-22, channel layout part 2 of 3): `#public-events` is now `#events` and holds every event card, including streamer slots. **Announce Event** still needs the owner's **Send** and then posts to `#events`. `#community-events` and `#event-announcements` are no longer created; existing ones move to the end of EVENTS and stay until the owner archives them. `#event-calendar` comes first.
- **Streamers and archive** (owner 2026-12-22, Staging-checked 2026-12-22, channel layout part 3 of 3): `#streamer-calendar` is now `#streamer-schedule`; the streamer guide and its buttons are in the pinned post of `#streamer-lounge`. New owner step **Archive Merged Channels** (Server Structure): preview, **Confirm Archive**, Undo; channels move into a staff-only 📦 ARCHIVE and are never deleted.
- **Production release by approval**: a new version on `main` waits in GitHub for **Approve and deploy**; the server builds, switches and checks itself ([guide](docs/PRODUCTION_RELEASE_BUTTON.md)).

## [1.0.0-beta.2-rc51] - 2026-12-22

Host-only on the RC50 image; Skills unchanged. Code of #732, #731, #734 and #733 on RC50, Staging-checked by the owner 2026-12-22 (Bronze IV shown). No bot post yet (announce after acceptance).

- XP tuning: new values for voice, chat, events, hosts, official events and Say Thanks, flatter level curve. Apply Template writes them once, only over unchanged old values.
- Rank steps IV–I for Bronze to Diamond as profile roles (not hoisted); the hoisted rank role stays for the member list. Master, Grandmaster and Legend stay single.
- Profile role groups sort on the first Apply Template, and never ask Discord for a position at or above the GamerHQ role (fixed 400/50013 Missing Permissions).
- Apply Template deletes the retired 🔔 LFG ping roles before creating the rank roles (250-role limit).

## [1.0.0-beta.2-rc50] - 2026-12-21

Fix release, host-only on the RC49 image; Skills unchanged. Code of #727 on RC49, Staging-checked by the owner (profile of a team member, 2026-12-21). No bot post.

- Profile role groups: two more headings, `🛡️ Team` above the team roles (Staff, Moderator, Event Manager, Commentator, Streamer) and `🏅 Rank` above the XP rank roles. These roles stay where they are; only the divider is placed. A hand-made `Other Games` role sits at the end of the Games group.

## [1.0.0-beta.2-rc49] - 2026-12-21

Fix release, host-only on the RC48 image; Skills unchanged. Code of #724 on RC48 (owner: this once directly in Production, next time Staging first). No bot post.

- Profile role groups: divider roles get longer `━` lines on both sides so each fills a profile row like a heading, instead of short inline `━━ … ━━` pills. **Apply Template** renames the old dividers; the **Update Server** preview lists them.

## [1.0.0-beta.2-rc48] - 2026-12-21

Fix release, host-only on the RC47 image; Skills unchanged. Code of #721 on RC47. No bot post.

- Profile role groups: the **Update Server** preview also lists group colours to remove and roles out of order, so **Apply Template** stays clickable (RC47 Production: it was grey once all dividers existed).

## [1.0.0-beta.2-rc47] - 2026-12-21

Fix release, host-only on the RC46 image; Skills unchanged (Progression 0.7.0, Event Manager 0.1.13). Code of #718 on RC46; still without the rules gate / tutorial (#688, frozen). No bot post.

- Profile role groups (owner 2026-12-21 after RC46): **no group colours any more**. Discord colours a member's name by the highest coloured role, so the coloured game/platform/profile roles turned many names green or purple. **Apply Template** removes exactly those group colours again; owner colours, ranks, Staff and VIP keep theirs.
- Sorting the dividers leaves roles of other bots/integrations where they are (Discord refused the full reorder); a refusal names Discord's status, code and text. The divider step checks Discord's role limit (250) first and says so instead of "check Manage Roles".
- **Cleanup Roles** (server at 249/250 roles) also offers unlinked roles named like an archived game and the retired per-game `🔔 … LFG` ping roles. Role sync no longer creates LFG ping roles (the LFG system was removed in RC41).

## [1.0.0-beta.2-rc46] - 2026-12-21

Host-only release on the RC45 image; Skills unchanged (Progression 0.7.0, Event Manager 0.1.13). Cherry-picks #715, #711, #714 on RC45; still without the rules gate / tutorial (#688, frozen; #711's change to `services/newcomer_gate.py` is not part of it). Bot post `2026-12-calendar-rules-rc46.md` for the accepted RC45 member features plus the new rules.

- Bot post `2026-12-calendar-rules-rc46.md`: event calendar, profile role groups, new rules (checked against the announcements already posted).
- Rules layout (owner 2026-12-21 after RC45): rule titles are small headings like in `#guide`; the bold titles showed an empty line before their text in Discord. Same wording. Owner: **Rules → Reset to Default → Confirm Reset** once after the release.
- Admin UX step 2 (owner choice 2026-12-21): `/server manage` starts with **Update Server** for the owner (full template preview in one click, nothing changes before **Apply Template**); Server Templates, Integrations and Optional Modules get a Back button; button words follow one rule (*Review* = read-only, *Preview* = planned changes): **Preview Fixes**, **Preview Duplicate Cleanup**, **Preview Booster Setup**, **Preview Profile Repair**, **Skills**. Bot hints name the new menu paths. `docs/ADMIN_MENUS.md` updated.

## [1.0.0-beta.2-rc45] - 2026-12-21

Host-only release on the RC44 image; Skills unchanged (Progression 0.7.0, Event Manager 0.1.13). Cherry-picks #705, #707, #709, #710 on RC44; still without the rules gate / tutorial (#688, frozen). Optional new bot permission **Manage Events** for the Discord event list (owner granted it 2026-12-21). The release brings the bot post for RC41–RC44 instead of an own announcement.

- Bot post `2026-12-server-update-rc44.md`: member announcement for what the owner accepted in RC41–RC44 (one guide, `#faq`, events, SUPPORT GAMERHQ, achievements); previewed after the next deploy, owner presses Send.
- **Rules → Reset to Default** brings the current rules (RC44 Production: the rules board adopted on 11.12. stored its own old text as default, so the reset showed the old seven rules). Opening Managed Messages upgrades the stored default; the live message changes only after **Confirm Reset**.
- **Role groups in the profile** (owner 2026-12-21: roles were "lying around wildly"): **Apply Template** creates the divider roles `━━ 👤 Profile ━━`, `━━ 🖥️ Platform ━━`, `━━ 🎮 Games ━━`, `━━ 🎨 Hobbies ━━` and `━━ 🔔 Notifications ━━` (no permissions), sorts gender/age, platforms, game roles, hobbies and pings under them and gives each group one colour (only roles without a colour). Members get exactly the dividers of the groups they have roles in, kept current on every role change. See `docs/SERVER_STRUCTURE.md`.
- **📅 Event calendar** (owner 2026-12-21): new read-only `#📅・event-calendar` in EVENTS, right after `#public-events`. The bot creates (or adopts) it on its own once the Event Manager runs and keeps one pinned message current: every public event session of the next 14 days, grouped by day (server time), each time in the member's own time zone, marked 🏆 official / 🎥 streamer / 🔁 weekly, with host, players and a **Join** link to the event card. Updates only when something changes. `#guide` and FAQ point to it. `services/event_calendar.py`. **Discord server events** (owner choice 2026-12-21): every public event also appears in Discord's own **Events** list (top of the channel list, **Interested** button, Discord notifications) at its next session; the bot moves it to the following session afterwards, edits it when the event changes and deletes it when the event ends, is paused or made private. Voice events point to their voice channel, others link the event card. Needs the optional **Manage Events** permission (now requested by the invite link, never required); only Discord events the bot created are touched. `services/discord_scheduled_events.py`.

## [1.0.0-beta.2-rc44] - 2026-12-21

Host-only release on the RC43 image; Skills unchanged (Progression 0.7.0, Event Manager 0.1.13). Cherry-picks #703, #702, #704 on RC43; still without the rules gate / tutorial (#688, frozen). No announcement file (acceptance first).

- **Friendlier default Rules** (owner request 2026-12-21): same 8 topics in a more relaxed tone. Rule 2 now says GamerHQ is international, public chats stay in English, a few words in another language are fine in moderation. Servers with customized Rules keep their text; to adopt it use **Managed Messages** → Rules → **Reset to Default**.
- **Boost thank-you** (owner 2026-12-21): every boost (repeated ones too) posts a thank-you in `#server-boosters` that mentions the booster, with 2,500 XP, the VIP role and the boost count. Each boost is thanked once.
- **SUPPORT GAMERHQ fix** (RC43 Production: `#server-promotion` was not created by Apply Template): Apply Template now creates a missing support channel itself inside 💜 SUPPORT GAMERHQ, or says which public same-name channel elsewhere blocks it (never moves it); a private same-name channel such as a staff-only `#server-promotion` in STAFF is ignored. The three channels are sorted Boosters, Promotion, Donations.
- `#guide` polish (owner 2026-12-21 after RC43): links to channels outside START HERE/COMMUNITY now work (`#server-boosters`, `#server-promotion`, marketplace `#gaming-news` / `#gaming-deals` / `#free-games` were plain text), the cramped last line became a short **💡 More** list, and **Apply Template** refreshes the guide after it creates SUPPORT GAMERHQ (the guide was refreshed on start, before those channels existed).

## [1.0.0-beta.2-rc43] - 2026-12-21

Host-only release on the RC42 image; Skills unchanged (Progression 0.7.0, Event Manager 0.1.13). Cherry-picks #694, #696, #695, #697 on RC42; the rules gate / tutorial / private voice (#688) are not included (Staging test open). No release announcement file: owner rule 2026-12-21, announce only after acceptance via `data/bot_posts/`.

- **Warhammer 40,000 as one game** (owner 2026-12-21): **Group Game Franchises** now offers *Warhammer 40,000*. It renames the Dawn of War IV chat and role to `warhammer-40-000` / Warhammer 40,000 (IDs and history stay) after Darktide and Space Marine 2 are hidden; **Review Compact Catalog** proposes hiding those two. A franchise can now list several variants. Default selection: 142 games.
- **`#guide` is one message** (owner 2026-12-21: "everything mixed up, several messages", the old main guide from September was still shown). The bot keeps a single **📘 GamerHQ Guide** (get started, play together, XP, streamers, support) and edits it on every start; the separate feature guide posts (`data/guides/*.md`) are gone and the bot deletes its other old messages in `#guide` once (member messages stay). An old editor customization of the main guide is dropped once so the current text applies. FAQ topics stay in `#faq`. AGENTS.md: every feature change updates the guide, FAQ and its own channel text; announcements only after acceptance.
- `/applications configure`: **Confirm recruitment settings** answers at once with *⏳ Saving…* and ends with *✅ … saved* (owner 2026-12-21: "nothing happens" while the role check and event request access refresh ran for up to ~30 s).
- **💜 SUPPORT GAMERHQ** (owner 2026-12-21): new template category with read-only `#server-boosters` (live boost count, "help us hit 14 boosts" for a custom invite link, rewards), `#server-promotion` (vote buttons) and `#donations` (buttons; "not open yet" until payment is set up). Link buttons come from `data/support/links.json`. **Apply Template** creates them; texts refresh on every start and when the boost count changes. Short section in the `#guide` message, docs `docs/SUPPORT_AREA.md`.
- **Booster rewards**: Server Booster gives **2,500 XP** per boost (Apply Template raises the untouched Skill default 250) and the **VIP** role while boosting (created/adopted by Apply Template; removed when the boost ends, only if the bot gave it).
- **`#xp-progression`**: the explainer was cutting off most achievements (2000-character limit). All visible achievements now have their own message, grouped (General, Events, Voice, Community), and both messages refresh on every start.
- Table of channel text sources in `docs/SERVER_STRUCTURE.md` (linked from AGENTS.md).

## [1.0.0-beta.2-rc42] - 2026-12-21

Host-only fix release on the RC41 image; Skills unchanged (Progression 0.7.0, Event Manager 0.1.13). Release branch: announcement `1.0.0-beta.2-rc42.md` (RC41 text; skip the RC41 preview), snapshot.

- Images ship `data/faq/` (RC41 Production: **Apply Template** stopped with `FileNotFoundError: /app/data/faq/faq.md`, `#faq` stayed empty). All four Dockerfiles and `.dockerignore` copy it; a test now checks that every `data/` folder ships in every image. A missing FAQ text is logged and skipped instead of breaking Apply Template.

## [1.0.0-beta.2-rc41] - 2026-12-21

Host-only release on the RC40 image; Skills unchanged (Progression 0.7.0, Event Manager 0.1.13). Release branch: announcement `1.0.0-beta.2-rc41.md`, snapshot.

- Cleanup Roles: the preview stays under Discord's 2000-character limit when many roles are offered (#685).
- **Event Manager vs Staff** (owner 2026-12-21): the mapped Event Manager role now manages **all** events, not only its own: edit, delete, sessions and attendance of member events, and (through the Host actor authority) every official event including **Assign Organizer**. Event Managers are still never Staff: the role must keep no Discord permissions and no access to Staff, Mod or support channels (unchanged check when the role is linked). Deleted-event cleanup stays with administrators. `/applications configure` explains each position in one line (Moderator = Staff; Event Manager, Commentator, Streamer = not Staff) and says that confirming only links the role; members get it when their application is accepted.
- `#guide` cleanup, part 2 (owner Staging feedback 2026-12-20): new read-only **`#faq`** in START HERE right after `#guide` (server blueprint; Apply Template creates it, the bot keeps the FAQ message from `data/faq/faq.md` current on every start). The FAQ message in `#guide` and old bot messages there (**🔊 Temporary Voice**, the old **🎥 Streamer Hub** guide with `{stream-schedule}`, a second **📘 GamerHQ Guide**) are deleted once; member messages and current guides stay. The main **📘 GamerHQ Guide** is now also refreshed on every start, not only by Server Structure. **`#looking-for-group` is retired**: no longer in the blueprint or the START HERE health list, welcome text, tour, `#general` and the guide point to `#gaming-chat` / `#public-events` instead. An existing channel keeps working until the owner deletes it; the bot then never recreates it.
- **Split Games by Letter** also moves the chats of hidden games (e.g. Brawl Stars) into a staff-only **📁 Game Archive** category, created on first use; history and IDs stay, and showing a game again brings its chat back to its letter range (owner 2026-12-20).

## [1.0.0-beta.2-rc40] - 2026-12-20

Host-only release on the RC38 image (RC39 was prepared but never activated; its `#guide` cleanup ships here). Skills unchanged (Progression 0.7.0, Event Manager 0.1.13). Release branch: announcement `1.0.0-beta.2-rc40.md` (includes the RC39 text), snapshot.

- **Game library follows PatchBot** (owner rule 2026-12-20: a game belongs in the library only if PatchBot can post its news). `data/games_seed.json` grows from 60 to 220 games: every game in PatchBot's *PC Games* list (snapshot 2026-12-20). Parts of one series count as one game; the other titles are aliases (e.g. Battlefield 6/2042 → Battlefield, Minecraft Java/Bedrock → Minecraft, WoW Classic/Forever → World of Warcraft, Diablo II/III → Diablo IV, Forza Horizon 5/6, EA SPORTS FC 26/27, Old School RuneScape/Dragonwilds → RuneScape, ELDEN RING NIGHTREIGN → Elden Ring). Aliases also improve the Game match for events. New games start hidden like every seed entry; admins show them with **Manage Visible Games**. The reviewed 70-title manifest now resolves completely to existing seed rows. See `docs/GAME_CATALOG_EXPANSION.md`.
- **Games split by letter** (owner wish 2026-12-20, about 145 game chats): new owner action **Split Games by Letter** in Game Management renames the Games category to **🎮 Games A–D** and creates **🎮 Games E–L**, **🎮 Games M–R** and **🎮 Games S–Z** (Discord allows 50 channels per category). Existing game chats move with history and access; new chats are sorted into their range automatically. The selectable limit rises from 45 to 150, the default selection (**Initialize Default Games**) has 144 PatchBot games, and **Review Compact Catalog** now proposes hiding the 12 games without PatchBot news plus the AoE IV / CoD Mobile variants. See `docs/GAME_SYSTEM.md`.
- `#streamer-lounge` gets a pinned bot welcome post like `#hobbies` (owner wish 2026-12-20): share setups and tools, find collab partners, *together we grow*. Created once by `/lfg streamer-hub-setup` (or Apply Template), only re-pinned afterwards.
- Role cleanup (owner 2026-12-20): `/server manage` → **Server & Structure** → **Roles & Permissions** → **Cleanup Roles** now also lists (1) the role of every game that is no longer selectable and whose chat is hidden or gone (for example the games hidden by **Review Compact Catalog** because PatchBot has no news). Deleting it removes the role from members, frees a slot towards Discord's 250-role limit and clears the game's stored `role_id`; the hidden chat and its history stay, and showing the game again creates a fresh role. Legacy game areas, roles above the bot, roles shared with another game or a managed feature are never offered. (2) Duplicate moderator roles next to the mapped Moderator role (now also *Community Mod(s)*/*Community Moderators*): they are merged, not just deleted (members, reviewed moderation permissions and channel access move over first, same as Server Structure). Nothing changes until **Delete Selected Roles**.
- Event cards no longer show the technical footer `GamerHQ LFG • <id>` (owner wish 2026-12-20). The bot recognises its cards by their own button IDs; older cards keep working and lose the footer on their next update (every card is refreshed once).
- Owner feedback 2026-12-20 (after RC38): **Co-hosts** per event (Title & Details → *Co-hosts (optional)*, up to 3, Host-only `event_cohosts:<guild>:<event>`, no extra rights) are named with the organizer on the public card (**Hosts**), in **Details** and in **Announce Event**. Sent bot posts and event announcements keep an **Edit Posted Message** button in the Staff preview; the owner's edit changes the posted message in place (older sent previews get the button once on the next start). `@name` typed in the Edit form becomes a real member link when exactly one member matches (posts still never ping). Deleted old Twitch-beta channels (`#stream-updates`, `#streamer-commands`, `#choose-streamers`) are forgotten on start while the beta is off, so Server Check no longer reports them.

## [1.0.0-beta.2-rc39] - 2026-12-20

Host-only fix release on the RC38 image; Skills unchanged (Progression 0.7.0, Event Manager 0.1.13).

- `#guide` cleanup (owner 2026-12-20): feature guides never show raw `{channel}` placeholders any more. A channel that does not exist yet reads as plain `#name`, and the guides are refreshed (edit only) when **/lfg streamer-hub-setup**, the first **Announce Event** or **Server Structure** creates the linked channels; before, they only synced on startup, so the Streamer guide showed `{streamer-calendar}` in Production. The main **📘 GamerHQ Guide** is now a short index (start steps, play together, XP, music bots, ideas, support) without the outdated `/lfg create` commands; feature guides are shorter and a new **❓ FAQ** message closes `#guide` (instead of a separate FAQ channel that existing members would not see). `#looking-for-group`, `#create-event` and `#community-events` texts explain that Event Managers run events and members suggest them.

## [1.0.0-beta.2-rc38] - 2026-12-20

Host-only release on the RC37 image; Skills unchanged (Progression 0.7.0, Event Manager 0.1.13). Events V2, Streamer area, Dailies, more achievements. Release branch: guides `45-events.md` and `50-streamers.md`, announcement `1.0.0-beta.2-rc38.md`.

- Staging feedback 2026-12-20 (2): `#streamer-lounge` tags get emojis (🎛️ Setup, 🛠️ Tools, 📈 Growth, 🤝 Collab), also added to an existing forum on **/lfg streamer-hub-setup**; the 👍 default reaction repair now really targets the forum (it ran on the text channels before). An **Applications** board registered before the Streamer role keeps its old buttons; opening **Managed Messages** now upgrades its stored defaults, so **Reset to Default** → **Confirm Reset** adds **Apply as Streamer** and the Streamer text.
- New channels reach members (owner 2026-12-20): Discord never adds new channels to existing members' channel list (tested on Staging). **Server Structure → Apply Template** now adds new public Core channels, forums included, to Discord's onboarding default channels for members who join later (additive, only while onboarding is on). Forums are accepted as default channels in **Preview Native Setup**. Release announcements can list `new_channels:` for linked channels plus a **Show All Channels** hint, and `#guide` gets **👀 Missing a channel?**. See `docs/MEMBER_ONBOARDING.md`.
- Staging feedback 2026-12-20: `/applications configure` Streamer no longer fails with *unexpected channel permission grant* (the reviewed `#streamer-lounge` / `#streamer-guide` grants are recognised before the permission mask check). `#streamer-lounge` gets 👍 as default reaction (new and on repair). Event **Details** adds the event type (recurring/one-time) and always shows **My Options**, greyed out as *My Options (join first)* until the member joins.
- Event card UX (owner Staging feedback 2026-12-20): **Join Voice** on the public card is player-only (non-players get *Join the event first*). **Details** now tells about the event (full description, host, game, next session in local time, schedule, voice, who is in) instead of opening settings; players and the host get **My Options**. Members see their few options directly without submenus or Switch Event. **Share** shows the bare link in a box to copy (Discord has no copy button for bots). **Game** in Title & Details is matched to the game library by name or alias (the Discord role picker listed only a few, unrelated roles, owner feedback 2026-12-20); a matched game also gets the event card also appears as a copy in that game's channel (`services/event_game_link.py`, one copy per session, removed with the card). **DM Reminder: On/Off** per member in the event menu (`event_dm_reminders_off:<guild>:<member>`); the event chat reminder stays. Note: the Staging two-server pilot blocks all bot DMs (`GuildAdmissionError`); Production has no pilot.
- Staging auto-deploy: a deep active image (more than 40 layers) is flattened before the overlay build. Stacked overlays had failed with `mount options is too long` (2026-12-20, BUILD_FAILED for ac66a98). Needs the updater reinstalled once.
- Events V2 polish (owner 2026-12-20): **Voice channel per event**: Title & Details (renamed from Title) has an optional voice channel select, e.g. Chill Lounge; empty keeps the temporary event voice. The choice is Host-only (`event_voice_place:<guild>:<event>`), shown on the public card (**Voice** field + **Join Voice** link) and used by **Join Event Voice**. **Reminder DMs** say the time in the member's local time and always carry a link: **Join Voice** for a fixed channel, **Open Event Chat** for private events and now **Open Event** (public card) for public events without a private chat, which previously got no link. Public cards show the description and the start as date plus countdown in each member's own time zone. **Announce Event** (event team, public events, Organizer & Team menu) prepares an announcement for the new read-only `#event-announcements` in EVENTS (the bot creates it on first use, owner wish 2026-12-20) as a Staff preview in `server-log`; the owner can **Edit**, **Send** or **Skip** it like release announcements, one per session.
- Streamer area (owner 2026-12-17): `/lfg streamer-hub-setup` builds the 🎥 STREAMERS category with `#streamer-guide` (streamers only; **Set up Streamer Card**, **Request a Streamer Slot**), public `#streamer-calendar`, `#streamer-events` (streamer slot cards move here from Public Events) and `#streamer-cards`, plus the streamers-only forum `#streamer-lounge`. **Apply as Streamer** joins the applications board and grants the Streamer role on acceptance. The calendar replaces the earlier `#stream-schedule`; the streamer `#guide` entry waits for the full release. See `docs/STREAMER_HUB.md`.
- **Recent XP** for every member with Progression 0.7.0: complete XP history, ten per page with date and time, **Older** / **Newer** only when there is such a page (owner wish 2026-12-17). Dailies awards show as 📅 Dailies.
- GamerHQ Legend also needs Server Booster (owner 2026-12-17, one boost is enough): Progression 0.6.1 (shipped as part of 0.7.0); Apply Template updates an existing Legend.
- My Progression is cleaned up for members: only **Refresh**, **My Achievements** and **Close**. The greyed-out **Leaderboard** / **Join Leaderboard** buttons and **Recent XP** are gone for members; staff (Manage Server) still see Recent XP, and the leaderboard buttons only while the leaderboard is enabled (owner fix 2026-12-17).
- `/profile member:<name>` shows that member's card from `#membercards` privately, with a link to it. Members without a posted card still get the old profile view.
- **Dailies** (owner wish 2026-12-17): four simple tasks per day, reset at midnight Berlin time: react to someone else's post, write 10 messages, post in the `#hobbies` forum, 30 minutes in voice with at least one other member (same rule as Voice XP). 10 XP per task plus 10 XP bonus for all four (owner decision, max 50 XP/day). Host-only: progress in the new table `member_daily_tasks` (created on first use, kept 7 days), XP through the new Progression source `dailies` via `progression.record-activity.v1` (one dedupe key per member, day and task). Server Structure → Apply Template adds the source once; later owner changes stay.
- `#xp-progression` guide: Dailies section and the persistent buttons **My Progression** and **My Dailies** (private answers).
- More achievements with Progression 0.6.0 (owner wish 2026-12-17): Server Structure → Apply Template adds the extended catalogue once (`progression.catalog-setup.v1`, Host-only, denied on the Web). New Host signals for hidden achievements and for 10 games in the profile (Collector). Hidden and special unlocks are celebrated in `#xp-progression` without the requirement and without pings. The XP guide mentions GamerHQ Legend once it exists.
- Release-tag workflow accepts versions like `1.0.0-beta.2-rc36` (the hyphen in `-rc36` was rejected, so RC35/RC36 could not be tagged).
- Posted announcements and bot posts no longer show the footer `GamerHQ post · …`; it stays only on the staff preview, where its buttons need it (owner wish 2026-12-17).

- Events V2 + Streamer Hub (owner 2026-12-17): only the owner, administrators and Event Managers create events; everyone else gets **Suggest an Event** (Create Event redirect and Need Support). The private request form (Game, title, time, *How often* select with Weekly recommended, description) has no level gate; the level is shown to the team only. Event Managers press **Create Event** in the request chat for a prefilled builder with the requester as member. Streamer role holders send a *Streamer Slot* request, may be assigned as official organizers and appear in the new pinned `#stream-schedule` (`/lfg streamer-hub-setup`). `/lfg creation-policy` switches back to everyone. Based on #638 (E1); see `docs/EVENT_REQUESTS.md`, `docs/STREAMER_HUB.md`.

## [1.0.0-beta.2-rc37] - 2026-12-18

Fix release on RC36 with only #652 and #655 (Progression 0.5.0 → 0.7.0): My Progression without greyed-out buttons, complete Recent XP for every member, `/profile member` shows the member card. Entries are listed under Unreleased above.

## [1.0.0-beta.2-rc36] - 2026-12-17

Host-only release on the RC35 image; Skills unchanged (Progression 0.5.0, Event Manager 0.1.13).

- Board repair keeps `#suggestions` in START HERE (it still moved it back to COMMUNITY). The gaming-chat guide points to upcoming events in `#public-events` instead of "create an event", because event creation will become a request to the event team.
- `#suggestions` belongs to START HERE (after `#xp-progression`, Duy moved it by hand); health no longer flags it there. Neighbouring channels get distinct emojis: `🌱・newbies`, `🎮・gaming-chat`, and `📇・membercards` (🪪 showed as an empty box). Apply Template renames only channels that still carry the exact old default name.
- Progression board: own channel `🏅・leaderboard`, for now privately in 🔒 STAFF (owner wish 2026-12-17). The board shows only the opt-in leaderboard; XP sources and ranks stay in the `#xp-progression` guide (no duplicate text). Apply Template moves an existing board there.

- Member cards no longer show the technical footer `GamerHQ · Profile · …` (owner wish 2026-12-17); existing cards lose it on their next refresh.
- Member list: all other bots (Amazon, DISBOARD, Discadia, DS.ME, PatchBot, Top.gg, GamerHQ, …) are grouped under a new permissionless **🛠️ Server Bots** role by Server Structure → Apply Template.
- `#gaming-chat` daily post is a reminder what the channel is for: ping the game role there and say what you want to play (game, mode, rank, when); the bot itself pings nobody. Apply Template updates the existing post only while it still shows the previous default text (owner wording 2026-12-17).

- Release announcements: **Send** posts only the community text; the technical part stays in the staff preview in `server-log`. RC35 announcement title and intro without "big"/"biggest" (owner wish 2026-12-17).

- Bot post previews in `server-log` have an **Edit** button: the owner changes title, community text and technical part in a form, the preview updates, **Send** posts the edited version (stored per server, `bot_post_override:<guild>:<post>`). An open preview from before this button is offered once more with Edit.
- One Moderator role: Server Structure → Apply Template merges other plain moderator roles (for example `🔨 Moderator`) into the bot's mapped Moderator role (members and channel access move over, only reviewed moderator permissions are carried, the duplicate is deleted, the mapped role takes its name). Shown in the preview first.
- Production Skill overlay now ships the reviewed `requirements-skills.lock`, so the self-test compares installed Skills with the released pins (RC35 showed "Version 0.5.0, lock pins 0.3.0" although 0.5.0 was correct).
- Host-only overlay ships `requirements-skills.lock` too, so the Production self-test compares installed Skills with the released pins.
- Member card button, member-card guide and announcement use 📇 instead of 🪪; gaming-chat guide heading 🎮.
- Release announcement RC36 includes the RC35 text (RC35 was never sent): member cards emoji, leaderboard pointer removed, `#suggestions` in START HERE.

## [1.0.0-beta.2-rc35] - 2026-12-17

Skills: XP & Progression 0.3.0 → 0.5.0, Event Manager 0.1.12 → 0.1.13 (reviewed Skill upgrade, `deploy/production/skill-upgrade.json`).

### Added

- `#xp-progression` now lives in 👋 START HERE (after `#guide`) instead of COMMUNITY; Server Structure moves an existing channel there, it stays read-only.

- Role colours (Duy 2026-12-16): Server Structure gives rank roles their rank colours (Bronze bronze … Legend purple), Staff pink-red, Moderators green, 🎵 Music Bots teal and 🤖 Gaming Bots blue-grey. Only roles without a colour are changed; owner-chosen colours stay.

- XP feedback (Duy, Staging 2026-12-16): chat now gives a little XP (Host adapter for `chat`: 2 XP at most every 10 minutes, max 40/day; bots, webhooks and system messages never count; the Skill enforces the cooldown again). Every server boost gives XP, also repeated boosts (one signal per Discord boost system message; the booster-role transition is only used when boost messages are off). Server Structure applies both over untouched Skill defaults only. `#xp-progression`: "How you earn XP" lists boosting and unlocking achievements instead of First game, and the achievements section mentions hidden achievements and that more are coming.

- Admin UX step 1: `/server manage` now opens 5 areas (Server & Structure, Members, Community Features, Logs, Help) instead of 15 buttons; all existing actions keep their screens and checks. The *Features* text became a Help screen ("what do I click for …"). `/server dev` drops the duplicate *Raw Diagnostics* and *Resource Mappings* buttons and starts with Self-Test. Button list: `docs/ADMIN_MENUS.md`.
- Member list grouping: Server Structure (and Repair) now shows Staff, Moderators, the rank roles Bronze … Legend and the bot groups (🎵 Music Bots, 🤖 Gaming Bots) as separate groups in Discord's member list (hoist). Only the hoist flag changes on existing roles; bot groups are only filled when their roles exist, and missing bots are reported as information.
- Template setup (`/server setup`, Server Structure) now runs the same follow-up as Update/Repair for resources it set up: XP explainer and board in `#xp-progression`, rank roles and rank rewards, forum default reaction and welcome posts. Nothing is created outside the template's reviewed rows.
- Update/Repair finishes the Discord forum checklist for `discussions` and `hobbies`: default reaction 👍 when none is set, and one pinned, tagged bot welcome post per forum (stored ID, never duplicated). Health now checks `#xp-progression` (read-only) and the rank roles (`XP rank roles`, read-only).
- XP & Progression structure: owner setup/repair (`/server manage` → Update/Repair) now creates the read-only `#xp-progression` channel in COMMUNITY with a pinned explainer (real XP sources, Say Thanks, ranks, visible achievements) and moves the public Progression board there; creates the permissionless rank roles Bronze … Legend once, orders them below Staff/team roles and above member roles, and links them as `rank-*` level rewards in the Progression configuration (`progression.update-config.v1`). Owner-disabled ranks and unrelated rewards are kept. The `#guide` XP entry is now a short pointer to `#xp-progression`.
- Opt-in hobby roles (Movies & TV, Anime & Manga, Music, Tech & Coding, Sports & Fitness, Food & Cooking, Travel, Books, Art & Creativity, Photography) in `#choose-your-roles` → Interests & Notifications, matching the `#hobbies` forum tags. Created by the existing role sync during setup/repair; permissionless, no channel access, no pings. Guide `20-hobbies`.
- Feature self-test (stage 1, read-only): after every new version/commit the bot checks Skills and lock versions, rank roles, Progression board, Say Thanks, profile storage, guides and the real XP/rank state of configured test accounts, and posts one report to the Staff `server-log` (also `/server dev` → Self-Test). See `docs/development/STAGING_SELFTEST.md`.
- Bot posts and feature guides: release announcements (`data/release_announcements/<VERSION>.md`) and one-off posts (`data/bot_posts/`) are previewed privately in `server-log`; only the server owner can Send or Skip, each post at most once, no pings. Feature guides (`data/guides/`) are kept in sync in `#guide` on every start, edited in place without duplicates. First guide: XP & Ranks; RC34 and RC35 (draft) announcement texts.
- My Progression → **Recent XP**: the member's own latest 10 XP awards (source, XP, time) from Progression 0.5.0 `progression.xp-history.v1`; hidden on older packages. Progression pinned to 0.5.0 (wheel SHA256 `a8ad8f6a5a0804b6a11c40b2397c9bd61f25cb1550d988ade6885b555ece070e`). Awards before the upgrade are not back-filled.
- Automatic Staging updates: a root-installed systemd timer follows every `develop` head with green required CI, builds a Host overlay on the active Staging image (changed public Skill pins and SHA-256-pinned private wheels included), snapshots the data, swaps the image and rolls back automatically (`tools/staging_auto_deploy.py`, `deploy/staging/AUTO_DEPLOY.md`). Production unchanged.
- Community Ranks (#511 R1): enabled Progression level-role rewards form a rank ladder; members keep only their highest rank role, and My Progression shows current rank, next rank and all ranks. No XP, Skill or permission change.
- My Progression shows a private XP breakdown by source (owner idea 2026-12-16).
- Public Progression board (#511 R1, roadmap P02): admin publishes and refreshes one pinned message with XP sources, ranks and the opt-in leaderboard.
- Native Community forums `discussions` and `hobbies` (tags, guidelines, list layout, 7-day archive, required tag) in the reviewed template setup, adoption, restore and read-only health; moderator `/community post`, `/community poll` and `/community forum-post` with preview, one-time confirmation and private audit. Ported from archived #454 onto the RC33 base with recovery regression #569 (#466/#568). Planned for RC36; Staging acceptance pending. No new Core permission, no scheduled posts.
- The Discord authorization link now also requests **Manage Threads** (optional, never a gate) so the bot can pin its forum welcome posts; Host Permission Check lists it as optional and offers the one-click authorization (owner wish 2026-12-17).
- `#gaming-chat` is now part of the template (owner wish 2026-12-17): Apply Template creates it in COMMUNITY after #general (an older copy in GAMES is moved there once) and, with Recurring Posts enabled, adds a daily "Find teammates" reminder (ping a game role or friends) at 18:00 Europe/Berlin. Created once; owner edits or deletion are kept.
- Fix: the rank ladder was always empty in the real runtime because the management router answers with a read-only mapping, not a dict; ranks, rank cleanup, My Progression ranks and the self-test now read it (Staging 2026-12-17).
- Rank backfill: every 10 minutes the bot gives up to 25 members per server the rank role for the level they already have (Progression grants rank roles only on level-up, so existing level-1 members never got Bronze; Staging 2026-12-17). Read-only status call, adds one cosmetic role at most; lower ranks are removed by the existing reconcile.
- Server Structure: **Apply Template** stays available while the XP follow-up is open (move `#xp-progression` from COMMUNITY to START HERE after `#guide`, create or colour rank roles, link ranks to Progression levels); the preview lists these steps. Staging 2026-12-17: the button was grey although `#xp-progression` was still in COMMUNITY.
- Member cards show the member as a clickable mention at the top that opens the Discord profile (no ping); no separate title, so the name is no longer shown twice (owner feedback 2026-12-17). Existing cards update on the next sync.
- Member cards are automatic (#502, owner decision): the bot creates and refreshes a card in `#membercards` for every non-bot member (join, role/name/avatar change, Update Profile, 10-minute backfill of 25 members). Update Profile only saves the About Me form; **Preview member card** replaces Show on member card.
- Profile V2 simplified after the first Staging test (#502): **Update Profile** opens About Me directly; new **Show on member card** button previews, posts, updates or removes the card; **Personal Details** keeps the age/gender flow. Cards move to a new bot-created read-only `#membercards` channel (setup/repair); `#introductions` is a normal chat again. Setup problems now show a clear staff hint instead of "Profile settings are unavailable". New member guide `20-member-cards`.
- Opt-in Member Profiles V2 (#502): private editor, selected gaming fields and native avatar, exact preview/consent, one verified Introductions card with update/withdraw, separate draft deletion and departure cleanup. Additive tenant schema and read-only directory permissions; no public Progression data or photo upload. Staging acceptance pending.

### Changed

- Member-facing texts reworked for clarity and one community tone (owner request 2026-12-16): default Rules (8 short rules incl. English, no advertising, privacy), Welcome (first steps incl. rules, introductions, `#xp-progression`, `#guide`), the main `#guide` (new XP & Ranks section, shorter music part, hidden Streamer Hub line removed) and a link to `#xp-progression` in the Get Started tour. Customized boards stay as saved; to adopt the new Rules use **Managed Messages** → Rules → **Reset to Default**.
- RC35 announcement final: XP and ranks, achievements and Say Thanks, member cards, hobbies and forums, gaming chat, grouped member list.

### Fixed

- Staging/pilot mode: the per-guild startup work (deployment notice, feature-guide sync to `#guide`, bot-post previews, after-deploy self-test) never ran, because the process-wide ready listener is held in pilot mode. It now runs once per admitted guild inside its tenant scope after admission. Single-guild Production is unchanged.

### Documentation

- `docs/ADMIN_MENUS.md`: binding list of every button in `/server manage` and `/server dev` with what it does; AGENTS.md requires checking it before click-by-click guides (there is no "Update/Repair" button) and a test keeps it in sync with the code. Roadmap: new item *Admin UX simplification* with a proposed structure (owner request 2026-12-16).
- `docs/ROADMAP.md`: short live / in progress / next view for people and AI agents; README status brought to RC34; AGENTS.md makes roadmap, README and docs upkeep part of every PR and release (owner request 2026-12-16).
- RC35 R0 inventory for XP activation and Community Ranks: existing Progression 0.3.0 surfaces, default XP/curve, rank gaps and read-only live check (#511, #458, #468).

## [1.0.0-beta.2-rc34] - 2026-12-16

### Fixed

- Deleting an event from its own chat no longer fails with Discord 10003 Unknown Channel when the final private notice has no channel left; the completed deletion is unchanged (#503).
- Keep game titles whose first letter uppercases to several characters in the Other (#) section (#564).
- Distinguish event invitation DM delivery, Discord 50007/other rejection, skipped sends and uncertain delivery in private organizer feedback; retain saved invitations and existing single-attempt rules (#597).
- Connect Awin dialog opens again: access-token field limited to Discord's 4000-character maximum (ported from #171).

### Changed

- Re-establish `develop` from accepted `main` (RC33); previous history archived as `archive/develop-2026-12-16`.

### Added

- Say Thanks (#511 R3/R4): one persistent Say Thanks button in each event voice chat; after 60 confirmed minutes in a session's voice a member privately thanks others from that session (until 2 hours after the scheduled end). The giver gets the configured XP (default 5, max 100 per day); the thanked member gets no XP but counts toward private Appreciation achievements. Admin switch under Progression → Say Thanks. Needs Event Manager 0.1.13 and Progression 0.4.0.
- My Achievements (#511 R2): private achievement collection in My Progression with filters, categories, progress, unlock dates and Say Thanks counters; hidden achievements stay hidden until earned; unlocks from thanks arrive as a private DM.

### Improved

- Actionable read-only Server Health dashboard: four verdicts, at most three prioritized actions, paged findings and separate technical detail; existing scanner unchanged (ported from #482, refs #164).
- Server Health flags missing, shared or unassignable game roles and reports when members cannot choose any game yet (ported from #227).

### Tests

- Integrated two-member profile and games journey regression (ported from #567, refs #566).

### Safety

- Host-only release on RC33: Skill packages, requirements locks and `compose.yaml` unchanged. Build with `deploy/production/Dockerfile.host-overlay` on the active RC33 image (no package install, no pull) and activate only with owner-run `scripts/update-reviewed-image.sh`. Rollback image and stop backup are kept by that script.

## [1.0.0-beta.2-rc33] - 2026-12-13

### Fixed

- Improve native Event Voice join and synchronization messages; retire only a verified empty event-owned voice room after the last departure and a short safety guard (#418/#503).
- Bound private profile game-list rendering and retain requester-private download when permitted (#523).

### Improved

- Directional game range navigation, private Manage Voice guidance, and member guide discoverability (#520/#522).
- Owner-only repair report download and streamlined managed-message review, with existing preview and save safeguards (#524/#526).

### Safety

- Paired published Event Manager 0.1.12 (wheel SHA256 `3171a854321c49133bd04565e795dffd38a26673d664ae720cd99b259c93b685`); reverify downloaded wheel and SHA256SUMS before sealing. SDK 0.3.3, Progression 0.3.0 and unrelated Skill pins unchanged. Retain pending joins, existing event data, attendance, XP, chat and reminders; retain conservative periodic cleanup for uncertain gateway evidence. RC32 is the verified Staging/Servertest fallback. Exact final Host CI, immutable image qualification, dual-tenant restore, protected activation and actual Discord acceptance remain mandatory. No Production change.

## [1.0.0-beta.2-rc32] - 2026-12-13

### Fixed

- Qualify event-scoped temporary voice independent of the scheduled occurrence: accepted participants share one event-owned room, created on demand and safely retired when empty (#503/#418). Keep reminders independent of voice availability.

### Safety

- Intended paired Event Manager 0.1.11; publication and exact private wheel verification pending. SDK 0.3.3, Progression 0.3.0 and unrelated Skill pins unchanged. Preserve existing voice opt-outs, event membership, attendance, XP, chat history and legacy occupied rooms. RC31 is the last verified Staging/Servertest fallback. No automatic wheel downgrade after new Discord effects; isolated dual-tenant restore, protected activation and actual functional acceptance required.

## [1.0.0-beta.2-rc31] - 2026-12-13

### Fixed

- Run the existing native Lobby Administration board repair from the native Event Manager's tenant-bound polling lifecycle; verify actual extension startup and admitted-tenant isolation (#539).

### Safety

- Supersedes unactivated RC30; the installed RC29 remains the Staging/Servertest fallback. No new Skill version, role grant, schema, event mutation or automatic provisioning. Exact CI, sealed-image qualification and protected acceptance are still required.

## [1.0.0-beta.2-rc30] - 2026-12-13

### Fixed

- Refresh existing native Lobby Administration boards with the persistent private Event Manager entry instead of an obsolete legacy event count; repair stale controls without provisioning or event mutations (#539).

### Safety

- Host-only board correction. Keep Event Manager 0.1.10, SDK 0.3.3, Progression 0.3.0 and unrelated Skill pins unchanged. Existing managed channel identity and private ACLs remain required; no event deletion, schema changes or role expansion. Exact CI, sealed-image qualification, protected activation and actual Discord acceptance remain mandatory.

## [1.0.0-beta.2-rc29] - 2026-12-12

### Fixed

- Restore native owner/administrator Lobby Admin access and independent deleted-event cleanup review without changing moderator authority or Skill versions (#539).

### Safety

- Host-only access correction. Preserve Event Manager 0.1.10, SDK 0.3.3, Progression 0.3.0 and unrelated Skill pins; reuse existing native lifecycle and retained-chat cleanup. No new deletion semantics, role grants, schema or XP-policy changes. Exact CI, sealed-image qualification, protected activation and functional acceptance remain required. Organizer assignment remains subject to existing trusted authorization.

## [1.0.0-beta.2-rc28] - 2026-12-12

### Fixed

- Restore the persistent Moderator Lobby Admin entry when the native Event Manager starts; existing boards work without republication (#503).

### Safety

- Host-only correction; keep Event Manager 0.1.10, SDK 0.3.3, Progression 0.3.0 and unrelated Skill pins unchanged. No ACL, schema or XP-policy changes. Exact CI, sealed-image qualification, protected activation and functional acceptance remain required.

## [1.0.0-beta.2-rc27] - 2026-12-12

### Fixed

- Qualify the Event Manager 0.1.10 correction for immutable management requests in moderator lobby closure, direct invitation notification, voice join and reminder reservation (#503).

### Safety

- Retain the RC26 Host application and all existing role, revision and tenant guards; no SDK, Progression or other Skill changes. Published private wheel provenance, exact image qualification, successor controller and protected acceptance are separate gates. No event XP epoch/backfill, Production role retirement or automatic activation.

## [1.0.0-beta.2-rc26] - 2026-12-12

### Added

- Event Experience Patch (#503): role-aware event navigation, Moderator Lobby Admin, direct event invitations, on-demand occurrence voice controls and improved reminder delivery; preserve existing official-event organizer assignment and Phase 5 completion controls.

### Fixed

- Make `/profile` replies private to the requester, including selected-member lookup; retain the self-only My Progression entry (#513).

### Safety

- Qualify Event Manager 0.1.9 with unchanged SDK 0.3.3 and published Progression 0.3.0; preserve existing Skill pins, XP receipts and tenant data. The 60-minute attendance policy and Say Thanks XP remain separate #511/#458 work; do not activate the old event-XP epoch. Exact final-head CI, independently approved Skill publication, sealed image/restore and protected Staging/Production gates remain required.

## [1.0.0-beta.2-rc25] - 2026-12-11

### Added

- Phase 5: private My Progression view, configurable XP and achievements, cosmetic rewards, optional opt-in leaderboard, and revision-reviewed admin configuration (#458).
- Confirmed native event attendance and successful hosting integrate with durable, tenant-scoped XP receipts; voice interval and replay guards protect awards.

### Safety

- Pin the published Progression 0.3.0 wheel by SHA256; qualify exact published Event Manager 0.1.8 and SDK 0.3.3 independently. Preserve Recurring Posts and AWIN pins. No automatic activation, historical event backfill or permission-bearing reward role grants. Separate capability admission, tenant cutover, sealed image/restore and protected Staging/Production gates remain required.

## [1.0.0-beta.2-rc24] - 2026-12-11

### Fixed

- Reuse the reviewed fresh channel inventory for recruitment role validation when Discord returns an opaque ServerHome resource (#496). Retain role permission limits, tenant checks, private-area restrictions and reciprocal Progression role protection; check fresh parent ACLs as well as existing privacy checks.

## [1.0.0-beta.2-rc23] - 2026-12-11

### Fixed

- Reuse the reviewed fresh channel inventory for Skill destination discovery when Discord returns an opaque ServerHome resource (#445). Preserve per-channel effective permission and tenant checks; unknown or malformed resources still fail closed.

## [1.0.0-beta.2-rc22] - 2026-12-11

### Fixed

- Keep the reviewed dedicated Moderator recruitment role assignable after managed board setup and repair by excluding incompatible thread-creation grants (#480); retain strict role validation and unrelated Staff policy.

- Separate reviewed team role bindings from existing Progression 0.2.0 reward configuration and grant/removal effects; no Phase 5 activation (#458).

### Safety

- Qualify actual installed source-pinned Progression 0.2.0 against the Host with synthetic Discord, including reciprocal mapping denial, safe rewards and replay. No new Skill versions or automatic role revocation. Keep legacy role audit and immutable package provenance open until verified. Exact candidate CI and protected live gates required.
- Shared AI worker coordination documentation (#479); no runtime or authority expansion.

## [1.0.0-beta.2-rc21] - 2026-12-10

### Added

- Managed recruitment for Moderator, Event Manager and Commentator/Caster via existing private applications and staff decisions.
- Official event classification, actor-bound organizer authorization and reviewed reassignment; preserve existing event flows.

### Safety

- SDK 0.3.3 and Event Manager 0.1.7 independently published; paired CI PASS. Public Skills unchanged. No new automatic role grants, voice/broadcast access or Web authority. Exact release-head and protected live qualification remain required.

## [1.0.0-beta.2-rc20] - 2026-12-10

### Added

- Add reviewed text-only Managed Rules publication, registration and template support (#438); preserve manual rules and native screening.
- Extend the existing Event Builder, invitations, public card and My Events with optional private participation applications for native one-time events (#453); Direct Join remains default.
- Current event host reviews applications; atomic admission preserves event/resource identities, existing membership, and private answers. Best-effort private decision notice uses the existing delivery path.

### Safety

- Reviewed Event Manager 0.1.6 private overlay; SDK 0.3.2 and three public Skill pins unchanged. Generic Web application operations remain disabled. No automatic Rules migration or legacy cleanup. Exact candidate CI, paired image/restore rehearsal, protected Staging and owner acceptance required before Production.

## [1.0.0-beta.2-rc19] - 2026-12-10

### Fixed

- Discover eligible private and public Recurring Posts text destinations from current Discord channel, role and membership data; provide searchable, paginated options and refresh.
- Validate effective destination permissions on preview, save and delivery; deny unavailable destinations without modifying Discord role or channel grants. Keep read-only capability separate from send rights.
- Scope authenticated web channel resource projection to actor/bot visibility, retaining the existing trusted actorless service contract.

### Safety

- Host-only correction (#445 / #447); preserve RC18 functionality, existing schedules and immutable SDK/Skill pins. Exact candidate CI and live Staging acceptance required. Production activation not authorized.

## [1.0.0-beta.2-rc18] - 2026-12-10

### Added

- Compact public platform and interest/notification launchers open the existing private selection without changing roles on entry.
- Direct Popular and alphabetical game selector entry points; Browse Games retains the existing Select Games custom ID.
- Owner-reviewed compact selector migration and bounded read-only diagnostics of unregistered Games pins. Verified new Core template board creation uses the same compact layout.

### Safety

- Preserve existing pin identities, custom role-board copy, current role assignments, legacy callbacks and unrelated channels. Recheck stored and live controls before explicit migration; uncertain or unregistered boards remain protected. Compact defaults survive refresh and reconciliation.
- Host-only release; unchanged external Skill/SDK pins and no schema changes. Live Staging acceptance and reviewed image qualification required before Production.

## [1.0.0-beta.2-rc17] - 2026-12-09

### Changed

- Place the managed Temporary Voice information pin and existing Manage Voice action in a dedicated Host text channel in the verified Voice Channels category. The default Guide links to the channel; preserve customized Guide text for an explicit content edit.
- Provide an owner-only preview for this channel and recheck ownership, permissions and fresh Discord inventory before creation. Do not mutate the shared parent, generator or Skill rooms.

## [1.0.0-beta.2-rc16] - 2026-12-09

### Fixed

- Return a report without confirmation controls for unchanged, conflicting or review-only content imports.
- Review and register exact existing managed pins without editing their live content, components, pin state or identity.
- Offer explicit scoped repair of the verified retired Stream Updates notification control, replacing it with Public Events only when the current assignable role and live controls are verified; preserve all member role assignments.
- Align the portable content pack's notification wording with the active role catalog.

### Added

- Owner-reviewed information pin setup limited to Public Events and Temporary Voice in the existing Host channels.
- Permit the Guide to describe the exact Host Create Voice generator under a verified shared Event Manager voice parent without permitting mutations to that parent, generator or Skill rooms.

### Safety

- No new Skill packages, migrations, permissions, channels, or automatic legacy cleanup. Ambiguous history and unverified mappings stay in review. General is not automatically recreated.
- Staging acceptance is limited to the changed editor, notification control and information pins; accepted baseline functionality is not repeatedly exercised.

## [1.0.0-beta.2-rc15] - 2026-12-09

### Added

- Reviewed JSON export, preview and batch content-only updates for registered managed messages, including a portable reference-community copy pack.
- Expanded editor coverage for mapped community entry points and existing informational pins, preserving prior moderator text and live controls.
- Independent Public Events information pin and a persistent Manage Voice entry in the existing Guide channel, using existing room authorization.

### Safety

- Preserve message identity, versions, existing components, tenant mappings, custom copy and Skill-owned resources; uncertain delivery remains pending for normal recovery.
- No new external Skill packages or channel permissions; new pins require reviewed setup and live acceptance.

## [1.0.0-beta.2-rc13] - 2026-12-07

### Fixed

- Handle the narrowly verified opaque ServerHome resource in supported Host inventory operations without adopting, deleting or changing it.
- Review and bind a missing Event Manager policy through the existing owner-confirmed Server Template; preserve existing policies and require separate public-event authorization.
- Prevent ordinary rebuilds from losing reviewed external Skill packages; add an immutable-image Host-only update path with unchanged Skill inventory and verified backup/rehearsal.

## [1.0.0-beta.2-rc12] - 2026-12-06

### Added

- Add a paginated Staff archive for closed support tickets, original private history links and reviewed permanent deletion with a persisted recovery checkpoint (#404, #406).
- Add actual private temporary-voice invitations, explicit confirmed room-scoped player blocks and Unblock restoring previous access without broadening category permissions (#405, #406).

- Add owner-reviewed native Discord onboarding publication, managed question synchronization, recovery and bounded additive undo in existing Member Onboarding management.
- Add owner-reviewed missing game chat batches with role-gated access and mapped overflow Games categories, preserving existing chat IDs and hidden game policy.
- Add a grouped Host Permission Check with guild-bound authorization guidance and core setup prerequisites.

- Added an owner-reviewed staging Host source promotion to the existing scoped controller, retaining the installed Skill and using the shared backup/health/rollback state machine. The one pinned Host commit requires a separate protected deployment-security workflow; production is excluded.

- Integrated Progression 0.2.0 external member signals through the public `progression.record-signal.v1` contract, emitting replay-safe `discord/server_boosted` and `profile/first_game_added` events from trusted Host observations.
- Added `/tickets overview`, a staff-only active ticket overview showing assignment/status and safe links to existing private ticket channels without mutating ticket state.
- Integrated the reviewed standalone Awin Affiliate 0.9.0 Skill as an immutable bundled external package with host-side setup, Creative Library, preview-confirmed Post Now, campaign management/history and safe diagnostics through public Management contracts only.
- Added public `http.external` and `secrets.skill` Skill capabilities with host-mediated HTTPS access and encrypted, guild-and-Skill-scoped secret storage.
- Introduced the lightweight GamerHQ Software Development Lifecycle, Definition of Done, AI-assisted development SOP and architecture decision guidance.
- Added public SDK 0.2.0 read-only scoped Scheduler job inspection via `ctx.scheduler.get_job(key=...)`, returning a sanitized `SchedulerJobStatus` without payload, lease or claim-token data.
- Added GitHub feature/bug Issue forms and an architecture-aware Pull Request template.
- Added portable platform compilation and `gamerhq-skill-sdk` wheel-build CI gates.
- Added Skill ecosystem governance for immutable release review, Marketplace publication and host deployment boundaries.
- Added a read-only release preflight for semantic version metadata, the active changelog section and immutable external Skill pins.
- Added a machine-readable release readiness report that composes preflight and reviewed Skill deployment metadata without automating release or deployment.
- Added Progression extraction-readiness gates that freeze its public identity, Management APIs, capabilities and storage namespace before standalone packaging.
- Made the managed Community Events board a second entrypoint into the existing game-independent event builder without adding a parallel event system.

### Changed

- Restored the compact Discord event builder for installed Event Manager creation and editing, reusing date/time/player controls, weekday toggles and preview/confirmation. Player pickers and advanced settings retain the public Skill API, revision checks and retry-safe resource identity.
- Established progressive enhancement guidance across Host, Skills and Web: preserve working behavior and established UX by default.

- Updated the reviewed immutable XP & Progression Skill pin from the 0.1.0 baseline to the released 0.2.0 commit and documented explicitly authorized cross-repository work with target-repository branches/PRs and independent release ownership.
- Standardized new branch and commit naming guidance while preserving existing branch history.
- Documented independent Host, SDK, Runtime API, external Skill and web versioning/release responsibilities.

### Fixed

- Make personal role controls use member-bound current state and idempotent explicit selections.
- Publish support ticket opening messages using the confirmed created channel rather than assuming Gateway cache convergence; report destination and binding failures.
- Recover saved Event Manager events in degraded resource state without permitting new creation, verify immediate scoped public LFG card synchronization, and keep required EVENTS board conflicts visible in setup.
- Recognize managed Create Voice by ID, reuse a member's own tracked room after a failed move, recheck current voice state before moving, and retain uncertain creation reservations for review.
- Derive core install permissions from actual core feature contracts, including Manage Messages, Manage Server and temporary voice rights.

- Read release notes from the exact versioned changelog section for released candidates, retaining the canonical Unreleased fallback for legacy candidates and development.

- Progression first-game observation now works for existing community members: adding any new selectable game after Progression is enabled emits the same stable one-time `first_game_added` signal, so pre-existing game roles no longer block the achievement.
- Fixed `/server health` area selection so rebuilding the dashboard no longer detaches the active selector before the response is rendered.
- Reduced Owner Change Log noise by grouping only unambiguous category deletions with their pure child-channel moves while preserving every history row.

### Security

- Restricted external Skill HTTP to public HTTPS targets with bounded timeouts/request sizes/responses; Skill secret storage fails closed unless the host encryption key is configured.

> Older dated `[Unreleased]` headings below are retained as historical development snapshots. New work belongs only in this top section until it is promoted to a versioned release.


## Recurring Posts 1.1 integration

- Pin the standalone Recurring Posts Skill to reviewed immutable commit `8317d854f0a39811804b9f28eff9b7061a5417e8`.
- Add review-before-save create/edit flows, including name, message, schedule type/settings and destination-channel changes.
- Show the 15-minute interval minimum in the Discord form while keeping Skill-side validation authoritative.
- Use the Skill's validation and delete-preview Management APIs instead of importing Skill internals.
- Preserve existing post IDs, `posts.v1` storage and `post:<post-id>` scheduler identities during compatible edits.

## Game-independent event scheduling

- Create Event no longer requires a selected game or game role; public events post to the central LFG board and private events keep their existing invite-only space.
- Event cards offer a one-click Google Calendar link; event duration is intentionally not a user setting.
- Only the event creator can edit, reschedule, invite/remove participants, open voice, close or cancel the event. Event voice is created under the shared VOICE CHANNELS category; private event voice stays hidden from non-participants.
- Existing legacy game-linked events remain readable and joinable for backwards compatibility.

## Personal game selector polish

- Personal selection uses direct green/neutral game buttons, immediate role toggles and stable pages.
- Popular Top 25 opens first; A–Z ranges and 0–9 / Other keep the full catalog reachable without nested dropdowns.
- Keep the public Select Games / Suggest Game guidance; unavailable roles show a friendly error with private diagnostics.

## Personal games and shared game channels

- Choose Your Games opens personal Popular Top 25 / A–Z browsing with immediate role choices, independent of channel existence.
- One shared GAMING category holds optional role-gated text channels; staff approve durable threshold candidates in games-log.
- Preview legacy chat migration and recover game metadata/roles on production copies without replacing newer runtime state or reviving old areas.

## Server administration and production recovery

- Use Server Management for structure, integrations, managed messages and features; first-time setup guides owners through reviewed changes.
- Private STAFF Server Log announces deployments once and directs owners to settings that need attention.
- Compare runtime database snapshots without exposing private rows; divergent imports require a reviewed comparison and verified backup.

## Runtime database reconciliation

- Recover missing/stale canonical message mappings, including Giveaways, before posting; stop for duplicate candidates and incomplete history inspection.
- Add owner/admin confirmed identical-message pair cleanup with revalidation, reference checks and audit; preserve unknown content.
- Reuse safe existing channels/roles, preserve modern welcome identity on a fresh DB, and stop selector refresh from deleting duplicates.
- Add offline whole-DB import with compatibility checks, schema versioning, additive migrations, explicit shutdown attestation and mandatory production backup.
- Document runtime state inventory, divergent DB limitations and the single active bot requirement.

## Security hardening

- Revalidate game role mappings, hierarchy, bot permissions and current membership before changes; reject stale confirmations and preserve unrelated roles.
- Recheck current Staff membership for tickets, temporary voice and legacy streamer edits; recheck suggestion review access after waiting.
- Serialize full owner repairs, add durable suggestion/LFG submission throttles and prevent duplicate game/LFG confirmations and rapid voice creation.
- Refuse temporary voice creation when a linked game category is missing or moved; escape untrusted LFG mentions and reject control characters in public URLs.
- Keep LFG and managed-change maintenance running after transient SQLite inventory failures.
- Add private application-command error replies and regression coverage; retain existing managed IDs, private access, recovery mechanisms and default-off Twitch beta.
- Update command/security documentation and stale Marketplace acceptance instructions. Repository clone examples already use the official URL.

## Interactive read-only boards and community events

- Distinguish static information feeds from interactive read-only boards in the existing permission helpers. Repair selectors, onboarding, suggestions, LFG and support/offer interactions without enabling member chat or threads.
- Add managed Community Events above Tournaments and Giveaways, retaining IDs, history and canonical pins across repairs. Existing tournament/giveaway behavior stays unchanged.
- Extend read-only Health diagnostics and offline regression coverage for permissions, ordering, privacy, reuse and repeated Repair.

## Internal maintenance and reliability

- Batch managed channel order settings without changing adopted layout, resource IDs or permissions; reuse the shared HTTPS link policy and channel alias normalization.
- Recheck current administrator membership for role sessions and Game Library confirmations, including after their initial Discord acknowledgement; preserve authorized flows and existing controls.
- Close remaining bot resources even when earlier shutdown cleanup fails. Declare the existing locked aiohttp version directly; retain deployment, feature flags and public behavior.
- Add offline regression coverage for order planning, settings batches, revoked sessions, public URLs and shutdown failures.


## Marketplace Electricity service

- Reuse the existing partner category and household-check channel as 🛒 MARKETPLACE and 🇩🇪・electricity; preserve IDs, history, custom pins and unrelated integrations.
- Provide English electricity-only copy and private `ELECTRICITY_REQUEST` tickets; retain historical ticket types and disable old entry actions.
- Update navigation, editor, setup/repair and read-only health. Explicit Repair migrates persisted channel/adoption mappings with conflict checks and retry safety; custom legacy pins require owner review.


## [Unreleased] - 2026-09-23

- Polish Profile Settings: personal onboarding/correction is Gender → Age → Review → Save only; keep platform/interests quick toggles, hide inactive playstyles, remove language selection for the English-language server, and explicitly retire the owned About You pin/legacy language mappings during Repair without removing existing roles or memberships.

- Refine Profile Settings into grouped About You, Gaming Setup and Interests & Notifications; reuse existing message IDs, move Suggest Role to the last board, and add a preselected member-bound Gender → Age → Language → Platform → Playstyle → Interests → Review → Save flow. Preserve retired playstyles/game roles, support Diverse and no-visible-role gender privacy, and keep quick controls independent.

- Add confirmed owner/admin GoCDKeys batch import: strict supplied partner URLs, conservative editable slug titles, paginated preview, paced individual posts and durable normalized-URL deduplication through existing curated delivery records. Preserve correct referrals and reject conflicts; automated lookup remains disabled.

- Add confirmed owner/admin curated deals with strict manual links/prices and durable delivery claims. Disable unsupported automatic GoCDKeys scraping/backfill despite legacy opt-in; retain manual referral links.
- Repair legacy Instant Gaming identity resolution and uncached direct sync; diagnose effective Affiliate Stats parent/child access without granting private access to Gaming Bots. Preserve unknown synced children for manual review.
- Paginate the managed Staff Command Guide, retaining the original page ID and adding `/deals` without exceeding Discord message limits.

- Add owner/admin `/deals backfill` with bounded read-only preview, confirmed shared-provider processing and durable live/backfill duplicate prevention. Repair explicit Instant Gaming partner-category discovery denies and report its/GamerHQ gaming-deals access without widening private access.

- Prepare hidden Twitch Streamer Hub beta: approved-role Device OAuth, outbound EventSub, durable session deduplication, confirmed disconnect, private setup/health and default-off role selection; retain inactive legacy profile data.
- Fix embed-only gaming-deals comparisons blocked by price detection; trust configured application identities, update/delete only mapped GamerHQ companions, and report posting permission/intent readiness.
- Reuse GoCDKeys for trusted paid Instant Gaming/DealGecko posts; skip free/unknown offers, update owned companions on price edits, and repair scoped Gaming Bots/DealGecko paid-channel access.

- Fix third-party bot grouping with central public IDs, repair-only exact-member fetch fallback, per-bot outcomes and read-only membership checks; preserve Instant Gaming identity and scoped private access.

- Add optional GoCDKeys comparison replies scoped to managed Instant Gaming deals, validated product pages, persistent duplicate protection and read-only health status.
- Preserve News/Deals and insert gift-emoji Free Games for DealGecko; migrate existing private IG IDs to AFFILIATE STATS purchases/buyer-ranking. Owner Repair ensures hoisted, least-privilege Music Bots/Gaming Bots groups using verified bot IDs, with read-only health checks and manual external configuration.

- Separate optional gender/age onboarding from game selection and five independent settings boards. Add managed Gaming News/Deals opt-ins and per-game LFG notification roles, persistent controls, narrow migration and read-only health checks; retain existing IDs and retire global playstyle/LFG preferences without deleting member roles.

- Detect persisted support/partner/Instant Gaming channel drift with private owner/admin approval buttons, exact self-change suppression and four-second coalescing. Persist decisions and deletion tombstones, immediately repair private/bot access drift, and report unresolved records in read-only health. Public posting-policy adoption is limited to the managed @everyone Send Messages bit.

- Default support channel name is 💜・support-gamerhq, retaining its stored ID. Add explicit owner/admin `/server adopt` previews and confirmation for selected public board names, parents and order; store overrides in existing settings and respect them in repair/sync/health. Permissions remain outside adoption.

- Explain direct support and partner/deal support in the existing Support GamerHQ pin; safely retire the managed direct-support channel during owner Repair without recreating it.

- Extend Instant Gaming to four persisted feeds: news/deals at the top of the existing PARTNERS & BENEFITS category, followed by Amazon, AI Tools and Haushaltscheck and private purchases/buyer ranking in existing STAFF. Reuse the partner deals pin/affiliate button, respect Staff-category posting policy, report per-channel health/duplicates and log missing bot configuration without blocking setup.

- Prepare persisted public gaming-news and staff-only ig-purchases destinations with managed pins, the existing INSTANT_GAMING_BOT_ID configuration, targeted permission repair, setup inventory and health checks. See `docs/INSTANT_GAMING.md` for configuration and acceptance.

- Refine Partners & Benefits defaults to lead with useful offers and neutral disclosures. Explicit owner Repair safely retires recorded legacy finanzberatung after full dependency/content/thread checks; health reports repair availability or exact review reasons. Preserve custom messages, IDs, household privacy and historical records.

All notable GamerHQ Bot changes are tracked here from the stable-release workflow onward.

## [Unreleased] - 2026-09-22

- Polish partner defaults in English while keeping Haushaltscheck German. Simplify Amazon/Gaming Deals/PixVerse copy and add concise disclosures beside unchanged affiliate links; retain manual Ctrl + D guidance and remove public integration wording. Preserve custom edits and all ticket behavior. Retire obsolete active legacy channel/message mappings while retaining historical IDs for manual review.

- Replace standalone energy, finance and course public flows with Haushaltscheck and private `HOUSEHOLD_CHECK_REQUEST` tickets. Preserve historical tickets and custom/manual content; journal legacy cleanup for retry and report retained channels for manual review. Update five-channel navigation, editor actions, setup and health.
- Prepare optional official Instant Gaming bot posting in gaming-deals with a verified bot ID and scoped permissions; document marketing/release configuration with purchase notifications and buyer ranking disabled. No scraper or live integration activation.
- Complete deployment/restore documentation and self-contained release acceptance checks; fix the health test's POSIX process probe isolation on Windows.

- Prepare AlmaLinux deployment with locked container dependencies, external persistent storage, local health checks, verified backups/retention, offline migration preflight, owner-run updates and a systemd backup timer. Align deployment and rollback instructions with `/opt/gamerhq/{app,data,backups}`; host image build and live Discord acceptance remain owner gates.
- Replace the generic `/server pinned-messages` flow with an owner/admin editor for registered public boards, including both Strom & Gas messages. Add Markdown drafts, structured link/allowlisted action buttons, inert previews, in-place confirmed saves and confirmed Reset to Default.
- Persist custom content/buttons through restart and repair using the existing managed-message helper. Add version conflicts, shared edit/refresh locks, metadata/hash audits, pending-delivery recovery and read-only registry health checks.
- Use the friendly Support GamerHQ affiliate disclosure and document editor permissions, supported boards, recovery and owner acceptance steps.

## [Unreleased] - 2026-09-12

- Added ID-based Music Bots role configuration and least-privilege access sync in
  owner setup, plus automatic access for game areas and gaming temporary voices.
- Added `/server cleanup-game-areas`: private preview, one-area confirmation,
  fresh dependency/topology checks, resource coordination and per-deletion logs.
  Game records/roles remain intact; setup never invokes deletion.
- Added 20 offline music/cleanup regressions (60 total passing). See
  `MUSIC_CLEANUP_REPORT.md` for scope, safety rules and owner acceptance steps.

- Focused owner setup update: migrate old welcome to COMMUNITY/newbies, establish
  a read-only START HERE/welcome, and standardize community-commands as bot-commands.
- Replace the long member command pages with one concise command/music guide;
  use the registered `/game` and `/lfg` commands and verified music command names.
- Stop regenerating Introductions guides; remove only identifiable obsolete bot
  onboarding pins from introductions/newbies. Preserve conversation and unrelated pins.
- Add persistent channel identity, guarded pin recovery, posting permission changes
  and ten offline migration/permission/idempotency tests. See `ONBOARDING_REPORT.md`.

## [Unreleased] - 2026-09-11

- Added active lobby dashboard cards, host/member action panels, post-creation invitations,
  safe editing, participant removal and host-approved time proposals.
- Preserved private event channels, public/per-game discovery posts and existing share flows.
- Made final joins transactional and invitation-aware; retained occupied voice and failed
  cleanup mappings; show final event state before delayed cleanup.
- Added four event columns and the indexed `lfg_time_proposals` table through additive startup
  migrations. Back up the runtime DB before deployment; no live migration was run here.
- Added offline permission, migration, concurrency, dashboard and voice regressions.
  See `ACTIVE_LOBBY_REPORT.md` for acceptance steps and limitations. Not yet live-tested.

## [1.0.0-beta.1-rc4] - 2026-09-04

### Games
- `/game-admin rename` accepts an optional `emoji` argument.
- Omitting or leaving `emoji` empty preserves the current game emoji.
- Emoji-only changes are supported by keeping the existing game name.
- Confirmed changes update and roll back the DB/catalog, seed entry, linked role, linked category and Choose Your Games consistently.

### Hosting and workflow
- Added a non-root Docker image and Compose service with persistent database and backup mounts.
- Added read-only production preflight and verified SQLite backup commands.
- Pinned direct Python dependency versions used by the tested release candidate.
- Replaced legacy overwrite-in-place deployment notes with a Git/tag-based Linux VPS deployment and rollback workflow.

## [1.0.0-beta.1-rc3] - 2026-09-04

### Stability
- Fixed an event-join regression where `Add Game & Join` refreshed Choose Your Games without component views and removed every public game button.
- Role assignment during event join no longer refreshes the selector because its content is unchanged.
- Selector refresh now rejects missing category/intro views before reading or editing Discord messages.
- Startup safely restores the current DB-driven game buttons using the required persistent views.

## [1.0.0-beta.1-rc2] - 2026-09-03

### Stability
- Fixed both event-creation entry points: the builder registered six buttons in row 4, exceeding Discord's five-button row limit before `_rebuild()` could run. Removed the unused builder Cancel button; cancellation remains in the preview.
- Game create, add-area preview and area confirmation now acknowledge interactions before database access or structure scans.
- Removed the automatic V27 channel migration from startup. Legacy game memes links are reported for staff review without deleting channels or clearing DB links.

### Performance
- Area creation no longer refreshes Choose Your Games, since selector membership is unchanged.
- Selector refresh reuses messages loaded from history and skips edits when content and components already match. Stored-ID fetch remains available for older messages.
- Added an offline profiler using a read-only snapshot of the runtime DB and mocked Discord calls. No production benchmark writes or Discord login.

### Validation and release status
- Added offline regression tests for both event entry points, builder/preview navigation, early acknowledgements and selector refresh.
- No schema change; runtime DB and `.env` remain byte-identical. Code-only rollback snapshot is stored locally under `backups/` and is excluded from releases.
- Remains a release candidate pending Discord smoke tests and hosting acceptance. See `STABILITY_REPORT.md` for measurements, remaining risks and rollback instructions.

## [1.0.0-beta.1-rc1] - 2026-09-03

### Stability
- Introduced the first release-candidate baseline for the new versioned deployment workflow.
- `Create Event` now acknowledges Discord immediately before loading the event builder, preventing interaction timeouts caused by slow work before the first response.
- `/lfg create` uses the same acknowledged builder flow.
- Final event creation now defers before creating private channels, posting event messages and sending invites.
- Event builder errors are logged and return a user-visible error instead of Discord's generic "application did not respond" message.

### Games
- Game Library, game-role visibility and dedicated Discord areas remain separate states.
- Existing custom games can be recovered from matching Discord resources without recreating them.
- Dedicated multiplayer areas use `chat`, `looking-for-group` and `create-voice`.
- Solo areas use `chat` and `create-voice`.
- Legacy per-game `memes` channels are no longer part of the desired game-area structure.

### Events
- Public and private LFG events are supported.
- Public events expose a shareable Discord event-post link.
- Private events support host-managed invite access, private event channels and participant-scoped voice access.
- Discord-only private sharing remains a Beta flow until a future GamerHQ web endpoint provides one-click event links.

### Community
- `community-commands`, `streamer-commands` and `mod-commands` are separate automatically refreshed command references.
- `tournaments` and `giveaways` replace the old community memes/clips channels with Coming Soon messaging.

### Deployment safety
- Runtime database files are not shipped in releases.
- `.env` is not shipped in releases.
- `GAMERHQ_DB_PATH` can point to a persistent database outside the application/release directory.


## Core structure and private suggestions — 2026-09-13

- Preserve channel IDs while moving LFG to START HERE and tournament/giveaway channels to EVENTS.
- Add one central guide and read-only suggestion entrypoint; shorten the bot-command pin.
- Persist private staff suggestions and restart-safe status buttons; route game/role suggestions privately.
- Preserve existing lobby, selector, voice and music behavior; exclude staff/core boards from music posting grants.


## Voice owner controls and Area management — 2026-09-13

- Rename/reuse 📘・guide and publish concise member instructions.
- Add persisted-owner `/voice manage` controls without direct creator management grants.
- Add paginated `/area manage` batches with shared safety checks and single-use removal confirmation.
- Route legacy area removal through the same checks; preserve games, roles and LFG availability.


## Acceptance preparation — 2026-09-14

- Add read-only health classifications/details and setup repair previews.
- Recover core guides by persisted identity; preserve unknown resources.
- Deduplicate rapid suggestions and validate staff status transitions.
- Harden expired LFG actions, scheduler isolation, dashboard authors and departed participant cleanup.
- Reduce implicit startup migrations; retain ambiguous Voice records for review and ignore unchanged-channel events.
- Add consistent private failure handling, audit logs and generated command inventory.


## Affiliate support board — 2026-09-16

- Add owner-repaired, read-only Support GamerHQ category/channel with stable resource IDs.
- Maintain one canonical affiliate pin for Instant Gaming, PixVerse and Amazon, plus a short guide reference.
- Include support in setup inventory/health and add eight offline regressions; no payment or donation feature.

## Private support tickets — 2026-09-16

- Add separate Need Support and Support GamerHQ entries in START HERE; move the existing affiliate channel without changing its ID or deleting the old category.
- Add private ticket forms, current Staff role access, assignment, waiting state and confirmed closure with readable history.
- Persist ticket metadata/audit, limit open tickets, serialize actions and recover canonical controls after restart without blindly recreating channels.
- Reconcile creator departure and Staff permission changes, including access to historical ticket logs.
- Add owner setup/health diagnostics, capacity safeguards and offline ticket regressions. No automatic ticket deletion, donations or live migration.

## Public repository preparation — 2026-09-17

- Expand Git/Docker privacy exclusions and add redacted working-tree/index/history auditing.
- Document portable local setup, actual command inventory, architecture, security and contribution guidelines; leave licensing to the owner.
- Add an isolated offline test entrypoint and credential-free test-only CI workflow.
- Validate essential startup settings without echoing values; resolve relative DB paths from the repository and create runtime directories only on database use.
- Copy only explicit application sources into Docker; keep private data mounts separate from the public seed catalog.
- Retain pinned dependencies and existing product behavior; no deployment, commit, push or live migration.

## Support navigation polish — 2026-09-19

- Put each managed partner channel mention directly in its Support GamerHQ list item; remove the repeated footer and simplify referral disclosure.
- Omit missing/deleted mappings from navigation and flag them in health for owner setup repair; preserve canonical messages and unrelated pins.
- Update the README server tree, command count, setup/architecture references and contribution documentation policy.
