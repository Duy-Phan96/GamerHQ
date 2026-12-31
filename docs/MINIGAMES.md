# 🎲 MINIGAMES

Owner idea 2026-12-24: a category for small community games: **Counting**, **Monster Hunt** and **Coin & Dice**.

## Counting (`#counting`)

Members count up together, one number per message, as far as they get. There is no end.

| Situation | What happens |
| --- | --- |
| Next number, nothing else in the message | ✅ (💯 at every hundred) |
| Wrong number | 💥 back to 0, next number is **1** |
| Same member twice in a row | 💥 back to 0 |
| Two people send the same number | The second one is wrong: 💥 back to 0 (owner 2026-12-24) |
| A member's number arrives just before the bot's own same number | The member counts, the bot deletes its number |
| Any number except 1 while the count is 0 | 1️⃣, no reset |
| Last number deleted or edited | The bot says once which number is next |
| Text, pictures, "12 lol" | Ignored |
| **1,000**, 2,000, … | Bot celebrates, the count goes on; private note in `#server-log` |

- The bot joins in after **8 to 18 right numbers** from members, a new random number each time (owner 2026-12-29).
  Two members may count in turns, but have to watch out for the bot's number.
- Whoever sends the same number within 3 seconds after the bot gets 🤖 instead of a reset: both typed at the same time.
- On quiet days the bot also counts along three times a day, at one random time in each third of 08:00–22:00 UTC.
  It never counts twice in a row, waits when nobody has counted since, and leaves
  every full thousand to a member.
- The rules are pinned and posted again once a day (from 16:00 UTC), because a pin gets
  overlooked. Yesterday's copy is deleted. When the text changes, the copy is removed, the pin edited and the copy posted again the same day. No new post when nobody wrote since the last one.
- Numbers written while the bot was offline are read afterwards and count normally.
- The public texts do not mention a gift (owner 2026-12-24). The staff note at every full
  thousand reminds the team that a surprise would fit.

## Monster Hunt (`#monster-hunt`)

Owner idea 2026-12-24: monster cards appear, members beat them together and get XP.

- One monster at a time. **Hit** on the card or `/hit` in the channel, once **every hour** per member, **twice from Gold** (owner 2026-12-31). The rest also counts for the next monster. (Owner 2026-12-25; before that 2 hours.)
- Every hit gives **2 XP** at once (owner 2026-12-29).
- When it falls, **everyone who hit it gets the same XP** on top (owner 2026-12-24), no matter how much damage. The next monster appears after a random break of 10–60 minutes.
- Damage is random and grows by 1 per rank: Bronze 1–6, Silver 2–7, Gold 3–8, Platinum 4–9, Diamond 5–10, Master 6–11, Grandmaster 7–12, Legend 8–13. It follows the rank role; without one it is 1–6.
- The card counts down until the monster gets away (owner 2026-12-24): a random 2 to 3 hours, the same for every rank. Then its card is removed, nobody gets XP, and a new monster appears within a minute. The card of a beaten monster counts down to the next one.
- Hits are answered privately; the card shows health, hunters and the last 5 hits. Nobody is pinged.
- A card that chat has pushed up is posted again at the bottom, at most once an hour.

| Rank | Chance | HP | XP for everyone | Monsters |
| --- | --- | --- | --- | --- |
| F | 31 % | 12–18 | 10 | Lag Snail, Crumb Goblin, Cable Worm, Pixel Blob, Lost Sock, Burnt Toast, Dust Moth, Mute Mushroom, Sticky Note, Crumpled Can |
| E | 22 % | 20–30 | 15 | Tilt Toad, Spam Bat, Popup Imp, Autocorrect Parrot, Low Battery Bug, AFK Sloth, Loading Turtle, Double Click Mouse, Notification Bee |
| D | 18 % | 35–45 | 25 | Queue Crab, Cooldown Golem, Rubberband Eel, Salty Cactus, Open Mic Walrus, Captcha Robot, Ping Hedgehog, Hungry Loot Chest |
| C | 13 % | 55–70 | 40 | Glitch Fox, Camper Spider, Rage Boar, Backseat Raven, Password Mummy, Phishing Angler, Alarm Rooster, Newbie Shark |
| B | 6 % | 80–100 | 60 | Crash Wolf, Overheat Salamander, Grind Ogre, Memory Leak Jelly, Spoiler Yeti |
| A | 4 % | 120–150 | 90 | Firewall Wyvern, Blackout Owl, Desync Hydra, Trojan Rhino, Paywall Gargoyle |
| S | 3 % | 170–210 | 130 | Bluescreen Kraken, Server Titan, Midnight Reaper, Subscription Vampire |
| SS | 2 % | 240–280 | 200 | Zero Day Dragon, Packet Leviathan, Error Sphinx, Legacy Mammoth |
| SSS | 1 % | 330–400 | 300 | The Last Update, Infinity Loop, The Unpatched One |

### Call Boss

Owner 2026-12-31. From **Platinum**, once in 7 days per member: **Call Boss** on the card makes the next monster one of rank C or B. Everyone can hit it, the card names who called it. It comes at once when the current monster has fallen or left; one boss waits at a time. Below Platinum the button explains the perk.

### Own monster

From **Diamond**: `#xp-progression` → **Rank Perks** → **Design a Monster** (name, look, one line), one per member. It arrives in `#staff-suggestions` as *Monster design: …*. The team draws it with `tools/monster_cards.py` and adds it to `MONSTERS`. The game never shows the member's name. After **Decline** the member can send a new one.

### Adventures, knives and nets

Owner 2026-12-29, simpler since 2026-12-30. The card has the buttons **Adventure**, **Bag** and **History**; each opens a private screen that explains itself. A beaten monster's card keeps all three.

- **Adventure**: a member sends their hunter away for **1, 3, 6 or 12 hours**. It cannot hit or use items until it is back.
- Every hour brings **2 XP**, a **50 %** chance for a 🔪 throwing knife and, separately, a **50 %** chance for a 🕸️ net. A trip of 12 hours brings about 6 of each. Every hour is worth the same, whatever the length.
- **Call Back** (once per trip): the way home takes as long as the hunter was gone, at most 30 minutes (owner 2026-12-29): called back after 5 minutes, it is home in 5. XP counts for the time before turning around, rounded down; only full hours can bring items. Not possible when it would be home sooner anyway.
- **Bag**: a **Throwing Knife** is one more hit at once, with normal damage and 2 XP, also while the member rests. There is no wait between knives; each throw uses one up. It counts for the Daily and does not change the time of the next **Hit**.
- A **Net** keeps the monster 1 hour longer; several members can add nets, each member one per hour.
- What the hunter brought is shown on the next **Hit**, **Adventure** or **Bag**. Nobody is pinged.
- **History** (owner 2026-12-30): the member's own last 10 hits, knives, nets and trips with what they brought, and the server's last 5 monsters, beaten or got away. It starts with the update; own actions are forgotten after 30 days (`HISTORY_ACTIONS`, `HISTORY_MONSTERS`, `HISTORY_KEEP`).
- Knives replace the potions from RC73 to RC75; every potion a member still had became a knife.
- The app can show the monster and hit it by the same rules ([public API](public-api.md#monster-hunt)); adventures, knives, nets and the history stay in Discord.
- To change the values: `ADVENTURES`, `TRIP_XP`, `ITEM_CHANCE`, `HIT_XP`, `WAY_HOME` in `services/monster_hunt.py`.

56 monsters; the common ranks have the most, so they repeat less often (owner 2026-12-24, more for F to C since 2026-12-30). Names and pictures are our own, never from existing games. To add one: `MONSTERS` in `services/monster_hunt.py`, a drawing in `tools/monster_cards.py`, then run that tool.

XP goes through Progression as the source `minigames` (1 unit = 1 XP, no daily limit). **Apply Template** adds the source once; an owner's later change stays. If Progression is unavailable, the XP is delivered later (tried for 7 days), never twice. Progression 0.8.0 shows this XP as *Other* in Recent XP; My Progression names it *Minigames*.

Setup: `/server manage` → **Update Server** → **Apply Template** creates the channel, posts the rules and adds the XP source. The first monster appears within a minute. No Message Content Intent needed. Deleting the channel ends the game.

## Coin & Dice (`#coin-and-dice`)

Owner idea 2026-12-24: flip a coin or roll one or two dice, by button in the channel or by command anywhere on the server.

| Button | Command | Result |
| --- | --- | --- |
| **Flip a Coin** | `/roll coin` | Heads or Tails |
| **Roll 1 Die** | `/roll dice1` | 1 to 6 |
| **Roll 2 Dice** | `/roll dice2` | Both numbers and their sum, "Doubles!" for two equal ones |

- Members cannot write in the channel, and only they see their result, with a picture of the coin side or the dice (owner 2026-12-24: public results flooded the channel). Playing again from the private result replaces it.
- **Get Link** (owner 2026-12-25) gives the member a link to send to anyone on the server. Behind it the bot posts the result with the date and time of the roll in the thread *Shared Results* under the pinned rules, so the channel itself stays empty. The bot keeps the roll itself: each one gets one link, only for the member who rolled it. Nobody is pinged.
- 30 seconds between two links of one member. Links keep working after a restart of the bot; older private results can then no longer get one.
- The bot creates the thread with the first link, and a new one if staff deletes it (older links then stop working). Members cannot write in it. If the bot itself may not open threads there, it first allows it for itself in this channel only. Every side has the same chance.
- No XP and nothing to win or lose, so there is no reason to press over and over.

Setup: **Apply Template** creates the channel, makes it read-only and pins the rules with the buttons. Deleting the channel ends the game.

## Achievements

Owner idea 2026-12-24: many hidden achievements should become something GamerHQ is known for, a few good ones at a time.
The visible ones live in `ACHIEVEMENTS` in `services/minigame_achievements.py`; **Apply Template** adds missing ones once and
nothing counts before that. Older numbers and monsters are not counted afterwards.

| Achievement | How | XP |
| --- | --- | --- |
| 🔢 Human Calculator | 100 right numbers | 100 |
| 🐲 Monster Hunter | Help beat 100 monsters | 200 |
| ⚔️ The Last Word | 100 last hits | 300 |

Hidden finds are not posted: the member gets a direct
message at the first unlock and sees them in **My Achievements**, and the website shows
[how many percent of the members](public-api.md) have each one, without names.

To add a visible one: a row in `ACHIEVEMENTS` and, if needed, its signal in the same file. Host-only, no Progression update.

### Hidden achievements stay private

This repository is public, so names, texts and conditions of hidden achievements must not appear in code, tests, docs,
issues, pull requests or commit messages (owner 2026-12-29). The code only knows how to compare facts (a time, a typed
number, a last hit) with rules (`services/private_achievements.py`, format in its first lines). Achievements and rules
are stored per server in the database:

1. Edit the private JSON file. It lives outside every repository, in the files of the owner's development project.
2. `python -m tools.private_achievements hidden.json` prints a code.
3. The server owner pastes it under `/server dev` → **Private Achievements**.

The code replaces the stored rules and adds missing achievements to Progression. Existing achievements, unlocks and XP
stay, so a changed name or text of an existing one is not taken over. Never change the `key` of a rule: it prevents
counting the same deed twice. Without stored rules nobody can find a hidden achievement; **Self-Test** warns about it.
Rare ones listed under `notForLegend` do not count for GamerHQ Legend.

## Owner setup (Counting)

1. [Discord Developer Portal](https://discord.com/developers/applications) → the bot's app →
   **Bot** → **Privileged Gateway Intents** → **Message Content Intent** on → **Save Changes**.
   Do this before the update starts; the bot checks the switch only when it starts.
2. `/server manage` → **Update Server** → **Apply Template**: creates 🎲 MINIGAMES with
   `#counting`, places it below EVENTS and pins the rules. Other categories keep their order.

Without the switch the bot runs normally. `#counting` then says that the game is not open
yet, and Apply Template shows a hint. Deleting the channel ends the game.

## Privacy

Monster Hunt stores one setting per server: the current monster with the IDs and damage of its hunters, the time of each member's last two hits, who called a boss and when, per member ID the running adventure, the bag, the last use of each item, the last 10 actions (up to 30 days), the last 5 monsters with the IDs of their hunters, and XP not delivered yet with the member ID of the last hit.

Coin & Dice stores only the message IDs of its rules and of the thread *Shared Results*. The last 2,000 rolls (member, result, time) stay in memory only, for sharing.

With the switch on, Discord sends the bot the text of all messages in channels it can see.
The Counting code looks only at `#counting`. Stored is one setting per server: count, record, IDs of the last member
and message, today's bot times, today's mistakes per member ID (at most 5 each). Message text is never stored or logged. Prefix commands
(`!help`) are switched off, so message text never triggers a command.

## Technical notes

- `services/counting.py` (rules, texts, state), `cogs/minigames.py` (listeners, minute loop).
- `bot.py` asks for the intent only when the application flags allow it; asking without the
  switch would make Discord refuse the connection.
- `services/channel_layout.place_new` moves a newly created category to its place once, with
  **Undo** in the Owner Change Log.
- Monster Hunt: `services/monster_hunt.py` (rules, texts, state, XP), `cogs/monster_hunt.py` (button, `/hit`, minute loop), pictures in `data/monsters/`; state `monster_hunt_state:<guild>`.
- Coin & Dice: `services/coin_and_dice.py` (texts, results, buttons), `cogs/coin_and_dice.py` (`/roll`, registers the buttons at start), pictures in `data/coin_and_dice/`, drawn by `tools/coin_and_dice_pictures.py`.
- Channel names use older emoji only: Windows shows newer ones such as 🪙 as an empty box in the channel list.
- State: `counting_state:<guild>`; no database migration, no role change.
- Tests: `tests/test_counting.py`, `tests/test_monster_hunt.py`, `tests/test_coin_and_dice.py`, `tests/test_channel_layout.py`.

Not built: luck game (slots or pulls); rules and rewards are open.
