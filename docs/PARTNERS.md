# Support and Marketplace

> 2026-12-18: `💜・support-gamerhq` is retired and no longer created (only with
> `SUPPORT_BOARD_ENABLED=true`). The #guide Marketplace section replaces it. The
> `support-gamerhq` notes below describe the legacy board.

```text
🆘 HELP & FEEDBACK
└─ 🆘・need-support
🛍️ DEALS & SHOPPING
├─ 📰・gaming-news
├─ 🔥・gaming-deals
├─ 🎁・free-games
├─ 🌸・anime-deals
├─ 🎧・headset-deals
├─ 🖱️・mouse-keyboard-deals
├─ 🎮・controller-deals
├─ 🖥️・monitor-deals
├─ 🔧・pc-parts-deals
├─ 🤖・ai-news
└─ 🎟️・random-coupons
```

Twelve canonical messages across the overview and eleven partner channels, all in English. The electricity offer in Random Coupons is for users in Germany.

Owner decision 2026-12-25: no `#amazon` channel; Amazon offers are posted by topic. `#pc-gear-deals`, `#ai-news` and `#random-coupons` are the renamed `#amazon`, `#ai-tools` and `#electricity`. IDs, history and the stored keys (`amazon`, `ai-tools`, `electricity`) stay; **Apply Template** renames and sorts them once (`services/deals_area.py`). Owner decision 2026-12-29: gaming-specific names. `#pc-gear-deals` becomes `#headset-deals`, `#setup-deals` becomes `#mouse-keyboard-deals`, `#tech-deals` becomes `#pc-parts-deals`; keys stay (`amazon`, `setup-deals`, `tech-deals`), again once per server. `#controller-deals` and `#monitor-deals` are new. Members can view/read/use buttons but cannot post or create threads. Staff and GamerHQ retain their existing access. The optional configured external Instant Gaming bot can post in gaming-deals; see [external setup](INSTANT_GAMING.md).

## Owner rollout and migration

Explicit owner Repair renames the existing PARTNERS & BENEFITS category to 🛍️ DEALS & SHOPPING and haushaltscheck to electricity, retaining their Discord IDs/history. The internal category key `partners-benefits` and canonical pin key `partner_message:<guild>:household` deliberately remain stable. Active channel/adoption mappings move from `haushaltscheck` to `electricity` before the rename for safe retries. An old adopted display name is discarded for this explicit rename; other adopted properties remain. Conflicting mapped/named destinations require manual review, never a merge or duplicate. Intentionally removed channels remain removed.

Generated pin defaults update in place. Customized legacy pins remain preserved and health requests editor review or confirmed Reset to Default; the retired household action is disabled and unavailable for new editor actions. Old ticket records are never rewritten. Startup does not perform structural migration.

The existing 🛍️ DEALS & SHOPPING category keeps the managed order shown above:
as listed, by default. Explicitly adopted layout overrides are respected; other children retain their relative order.
Its existing channel/message IDs, customization and affiliate button are retained.
The overview still links it. Partner repair and Instant Gaming sync share the
same defaults and message key; neither moves it back to START HERE.
Purchases and Buyer Ranking are separate private AFFILIATE STATS feeds; see INSTANT_GAMING.md.

Back up SQLite and deploy reviewed code, then follow [production operations](PRODUCTION_OPERATIONS.md): health, reconcile existing IDs, review duplicates, repair known resources, health. Generic repair does not migrate/delete retired legacy partner channels. Legacy migrations require separate owner review; never infer ownership from a legacy name alone.

A durable `household_migration:<guild>` journal captures recorded legacy message IDs and pending earlier reorder/split generations before renaming. Only after all replacement messages are pinned are recognized, bot-owned default energy/course/finance messages removed. Failures retain the journal for retry without duplicate replacement pins. Historical managed-content/audit records remain in SQLite, marked retired and excluded from the active editor. Completed migrations move old channel/message IDs from active settings to `retired_partner_channel` / `retired_partner_message` settings. This also cleans up mappings left by the previous release, while keeping renamed legacy channels discoverable for manual review. Ticket rows retain their original data and type.

Legacy finance/direct-support channels and customized legacy pins remain for separate owner review. Generic setup, repair and reconciliation do not invoke legacy deletion. Existing specialized migration helpers retain their ownership, dependency, history and thread checks; a health finding is not deletion authorization. No replacement direct-support channel is created.

Existing custom overview/Gaming Deals copy remains customized. Repair updates defaults without overwriting it; use the editor's confirmed Reset to Default to adopt new navigation/copy. `/server sync-support` refreshes adopted boards and can resume a previously authorized migration, but never creates missing channels. Missing navigation mappings are omitted and flagged by health.

## Final message texts

Affiliate disclosures are the last line of the same message body, immediately above the Discord link button.

Mentions below are documentation placeholders. Runtime substitutes persisted Discord channel mentions once per bullet. Customized boards retain saved text until explicitly reset.

### support-gamerhq

```text
# 💙 Support GamerHQ

Find useful deals, tools and services in **🛍️ DEALS & SHOPPING**.

Explore the offers below and choose what is useful to you.

- 📰 <gaming-news channel mention> — Gaming News
- 🔥 <gaming-deals channel mention> — Gaming Deals
- 🎁 <free-games channel mention> — Free Games
- 🌸 <anime-deals channel mention> — Anime Deals
- 🎧 <amazon channel mention> — Headset Deals
- 🖱️ <setup-deals channel mention> — Mouse & Keyboard Deals
- 🎮 <controller-deals channel mention> — Controller Deals
- 🖥️ <monitor-deals channel mention> — Monitor Deals
- 🔧 <tech-deals channel mention> — PC Parts Deals
- 🤖 <ai-tools channel mention> — AI News
- 🎟️ <electricity channel mention> — Random Coupons

Some links may be affiliate or referral links.
```

The existing pin is updated in place. No new payment link or duplicate pin is created.

### headset-deals (key `amazon`)

```text
# 🎧 Headset Deals

**Anzeige · Ad** · As an Amazon Associate I earn from qualifying purchases.

Amazon offers for gaming headsets, microphones and more.
```

Button: [🛒 Open Amazon](https://amzn.to/4dnxPXh).

### anime-deals

```text
# 🌸 Anime Deals

**Anzeige · Ad** · As an Amazon Associate I earn from qualifying purchases.

Amazon offers for figures, manga, merch and more.
```

Button: [🛒 Open Amazon](https://amzn.to/4dnxPXh).

### pc-parts-deals (key `tech-deals`)

```text
# 🔧 PC Parts Deals

**Anzeige · Ad** · As an Amazon Associate I earn from qualifying purchases.

Amazon offers for graphics cards, storage, memory and other PC parts.
```

Button: [🛒 Open Amazon](https://amzn.to/4dnxPXh).

### mouse-keyboard-deals (key `setup-deals`)

```text
# 🖱️ Mouse & Keyboard Deals

**Anzeige · Ad** · As an Amazon Associate I earn from qualifying purchases.

Amazon offers for gaming mice, keyboards and mouse pads.
```

Button: [🛒 Open Amazon](https://amzn.to/4dnxPXh).

### controller-deals

```text
# 🎮 Controller Deals

**Anzeige · Ad** · As an Amazon Associate I earn from qualifying purchases.

Amazon offers for controllers, racing wheels and joysticks.
```

Button: [🛒 Open Amazon](https://amzn.to/4dnxPXh).

### monitor-deals

```text
# 🖥️ Monitor Deals

**Anzeige · Ad** · As an Amazon Associate I earn from qualifying purchases.

Amazon offers for gaming monitors and monitor arms.
```

Button: [🛒 Open Amazon](https://amzn.to/4dnxPXh).

### random-coupons (key `electricity`)

```text
# 🎟️ Random Coupons

**Anzeige · Ad** · We earn a commission if you buy through our links or switch your electricity contract.

Coupons and vouchers from our partners. Each post says where it is valid and when it ends.

⚡ **Living in Germany?** Press the button to compare electricity tariffs. You decide if you want one.
```

Button: ⚡ Compare Electricity Tariffs → `ELECTRICITY_REQUEST`.

**Weekly electricity offer** (owner 2026-12-29, `services/electricity_offer.py`): a card with a picture, the three steps and the same button. It is posted every Sunday at 18:00 (Berlin) and the old card is removed, so there is never more than one. **Apply Template** posts the first card once. Afterwards `/server manage` → **Community Features** → **Electricity Offer** has the day, **Post Now**, **Preview** and **Turn Off** (removes the card). It is marked as an ad and names the commission, but not the electricity partner; that name comes up only in the private ticket (owner 2026-12-29). It offers the €10 voucher (Amazon or Instant Gaming, the member chooses), which GamerHQ sends once its commission has arrived, usually about a month after the contract is signed (owner 2026-12-29). The picture is our own drawing (`tools/electricity_picture.py`).

**Coupons** come from the separate Awin bot (own repository). Select it once under `/server manage` → **Community Features** → **Integrations** → **Awin Coupons**, then run **Update Server** → **Apply Template**: it may then post in `#random-coupons` only. Without this selection the next repair takes the right away again.

### gaming-deals

```text
# 🔥 Gaming Deals

**Anzeige · Ad** · We earn a commission if you buy through our link. You pay nothing extra.

Find current gaming deals, promotions and special offers here.
```

Button: [🎮 Open Instant Gaming](https://www.instant-gaming.com/?igr=gamer-0a9671a). External posts require owner configuration.

### ai-news (key `ai-tools`)

```text
# 🤖 AI News

News about AI tools and features worth knowing.

## PixVerse

**Anzeige · Ad** · We earn a commission if you buy through our link. You pay nothing extra.

Create AI-generated videos and visual content with PixVerse.
```

Button: [🤖 Open PixVerse](https://motivaiprivatelimited.sjv.io/c/7668488/3811144/49478).

## Partner pictures

`services/partner_pictures.py` shows official advertising pictures of our Awin partners in `#controller-deals`, `#mouse-keyboard-deals`, `#ai-news` and `#random-coupons`. Off by default; `/server manage` → **Community Features** → **Partner Pictures** → **Turn On** posts the first picture in each channel.

- At most one picture per channel and week, at 18:00 (Berlin): controllers on Tuesday, mouse and keyboard on Wednesday, AI news on Thursday, coupons on Friday. The next picture replaces the last one, and after the last picture the list starts again.
- The list is `data/support/partner-pictures.json`. Picture and link are the addresses from Awin, unchanged: Discord loads the picture from there, the bot does not copy, crop or write on it. No prices, they change.
- The ad label stands at the top of each post. The title and the button lead through the partner link.
- When a partner ends a campaign or the partnership, remove its entries. **Turn Off** removes the posted pictures at once.
- The GamerHQ bot posts them, so the Awin bot keeps its right for `#random-coupons` only.

## Ad label

Owner 2026-12-29: paid links are labelled clearly. The one wording lives in `services/ad_label.py` and stands at the top of every post with a partner link: pinned texts, the electricity card, partner pictures, deal cards, GoCDKeys posts and price replies.

- `**Anzeige · Ad**` plus one sentence that we earn a commission. "Affiliate link", "sponsored by" or "ad" alone is not enough in Germany; "Anzeige" or "Werbung" is ([media authorities' guide, May 2025](https://www.lfk.de/fileadmin/PDFs/Dokumente_und_Rechtsgrundlagen/Leitfaeden/leitfaden-medienanstalten-werbekennzeichnung-online-medien-Mai-2025.pdf), [IT-Recht Kanzlei on BGH I ZR 2/11](https://www.it-recht-kanzlei.de/affiliate-links-korrekte-kennzeichnung.html)).
- Amazon texts carry Amazon's [required sentence](https://affiliate-program.amazon.co.uk/help/node/topic/GPXFHVYZMTGPUMPE) word for word.
- A new post with a partner link uses `ad_label`; the label goes to the beginning, never only into the footer.
- Posts of external bots (Amazon, Awin, Instant Gaming) are not ours to edit; their own projects set the label.
- This is a careful reading of the public rules, not legal advice.

## Private requests

`ELECTRICITY_REQUEST` uses existing private tickets, per-user/per-type limits, Staff take/wait/close controls, audit and restart recovery. The entry checks canonical message/channel identity before creation. The user describes their electricity comparison request in the private conversation.

```text
# ⚡ Electricity Tariff Request

Your private request has been created.

Tell us here:
- your current provider and tariff (a photo of the contract or last bill is fine)
- your yearly consumption in kWh
- your address or meter number

We look for up to 5 better offers through our partner teleson and send them here. You decide if you want one. We earn a commission if you switch. If you prefer to talk, ask for an appointment.

Status: OPEN
```

Creator, authorized Staff and GamerHQ can access it; unrelated members cannot (Discord administrators retain their platform permissions). Closing retains readable history. `GENERAL_SUPPORT` remains unchanged. Historical `HOUSEHOLD_CHECK_REQUEST`, `ENERGY_SUPPORT`, `ENERGY_COURSE_REQUEST` and `FINANCE_REQUEST` tickets retain their type and lifecycle; new requests of those types are rejected.

## Acceptance

Run `python -m pytest`. Live checks: compare IDs across two repairs; inspect all ten pins and exact links; create a electricity ticket with user A and confirm user B cannot view it; take/wait/close/restart; confirm customized pins survive; inspect each MANUAL_REVIEW finding. Verify external posting permission and attribution separately. Offline tests do not imply live Discord verification.

## Free Games default (member benefit, not affiliate promotion)

```text
# 🎁 Free Games

Free games and limited-time free-to-keep offers will be posted here automatically.

Keep an eye on the channel so you don't miss them. 🎮
```

DealGecko posts here using its configured user ID and scoped posting rights. It is separate from Instant Gaming's discounted/commercial offers in Gaming Deals and releases/news in Gaming News.
