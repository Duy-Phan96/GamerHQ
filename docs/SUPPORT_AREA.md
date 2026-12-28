# 💜 SUPPORT GAMERHQ

Owner wish 2026-12-21. Replaces the idea of the single `#support-gamerhq` board
that was retired on 2026-12-18 (#663) with a category of its own.

## What members see

- **`#server-boosters`**: the boost goals and what each is for (owner 2026-12-26), marked 🔒 or ✅,
  and the live number of boosts. **7 boosts** (Server Level 2): game icons on the game roles.
  **14 boosts** (Server Level 3): a custom invite link such as `discord.gg/gamerhq`.
  Goals live in `BOOST_GOALS` (`services/support_area.py`). The icons themselves are not built yet,
  see [ROADMAP.md](ROADMAP.md#ideas-not-scheduled). Rewards: **2,500 XP for every boost**, the **VIP** role while
  boosting, the Server Booster achievement. How to boost in one line. Every boost
  gets its own thank-you message there with a mention (owner 2026-12-21).
- **`#vote-for-gamerhq`** (key `server-promotion`): vote for GamerHQ on server lists, leave a review, invite
  friends. Link buttons per list. Below that **Follow us** with buttons for GamerHQ's Twitch, TikTok, YouTube and Reddit
  (owner 2026-12-24). A platform without a link stays hidden.
- **`#donations`**: what donations are used for (owner 2026-12-25: everything goes back into the community: server and
  bot, community events, the team) and donation buttons. Until payment is set up the channel says
  "Donations are not open yet".

All three channels are read-only for members (buttons still work).

## Owner setup

1. Release with this change, then `/server manage` → **Server & Structure** →
   **Server Structure** → **Apply Template** (creates the category, channels and the
   VIP role, posts the texts, gives VIP to current boosters, sets Server Booster XP
   to 2,500 if it was still the default 250).
2. Vote links and later donation links: add entries to `data/support/links.json`
   (`{"label": "Top.gg", "url": "https://…", "emoji": "⭐"}`, only `https://`, max 5
   per list). The next start updates the buttons.
3. **Follow us:** change the links of GamerHQ's own channels in `data/support/gamerhq_channels.json` (an empty platform
   stays hidden). The next start updates `#vote-for-gamerhq`; **Apply Template** also updates `#guide` and `#streamer-guide`.
   The same file switches on [Get Featured](STREAMER_HUB.md#get-featured) for streamers (Twitch, TikTok, YouTube).
4. Server Settings → **Roles**: the GamerHQ bot role must be above **VIP**.

## Donations (roadmap)

Payment provider (PayPal, card or another) is **not** set up. Ask the owner before
building anything: provider, account, wording, legal notes. See
[ROADMAP.md](ROADMAP.md).

## Technical notes

- Blueprint category `💜 SUPPORT GAMERHQ`, logical key `support-area`; channels
  `server-boosters`, `server-promotion`, `donations` (interactive read-only boards).
- `services/support_area.py`: texts, link buttons, VIP sync; `cogs/support_area.py`:
  `on_member_update` (boost start/end) and `on_guild_update` (boost count).
- Start-up (`server_log_service.startup`) refreshes the texts when they changed and
  syncs VIP for boosts missed while offline.
- Boost XP: `progression_structure.planned_policy` raises the `server-booster`
  achievement from 250 to 2,500 XP only while it is still the Skill default.
