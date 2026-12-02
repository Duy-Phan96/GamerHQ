# Compact Games catalog — owner direction 2026-12-02

## Decision and current state

The owner observed a Games 2 category in active RC6 Staging and wants a clean, single Games category instead. This supersedes the earlier requirement to publish separate chats for all 60 seed games. Proposed target: at most 45 selectable game/franchise entries with one role-gated chat per entry under the primary Games category. Discord's 50-child hard limit includes hidden and utility channels; five slots are a planning reserve, not a claim about actual inventory. Existing overflow is expected behavior of frozen RC6 and must not be extended.

This proposal is for GamerHQ's own community/default gaming template, not an instruction to rewrite unrelated customers' catalogs. The full catalog is retained in the library. Existing game IDs, Discord roles/chats and event records are authoritative. No automatic deletion, mass role revocation, startup migration or production mutation.

## Proposed curated preset (45 entries)

Derived from the existing 60-entry seed, not from measured player popularity. Revalidate actual tenant catalog and local member demand before applying; preserve custom games the owner prefers. Two franchise groups replace four individual seed selections.

| Proposed group | Entries |
| --- | --- |
| Strategy and competitive | Age of Empires, Civilization VII, StarCraft II, Warcraft III, League of Legends, Dota 2, Teamfight Tactics, Hearthstone, Valorant, Counter-Strike 2, Overwatch 2, Marvel Rivals |
| Shooters and action | Call of Duty, Apex Legends, Battlefield, Escape from Tarkov, Fortnite, Helldivers 2, Hunt: Showdown 1896, PUBG: Battlegrounds, Rainbow Six Siege, THE FINALS, Dead by Daylight |
| MMO/RPG | World of Warcraft, Final Fantasy XIV, Guild Wars 2, Diablo IV, Path of Exile 2, Monster Hunter Wilds, GTA Online |
| Survival/co-op | Minecraft, ARK: Survival Ascended, Rust, Valheim, Terraria, Project Zomboid, Palworld, Among Us, Lethal Company, Phasmophobia |
| Sports/fighting/mobile | Rocket League, EA Sports FC, Tekken 8, Street Fighter 6, Brawl Stars |

### Franchise consolidation

- Age of Empires II + Age of Empires IV → Age of Empires / #age-of-empires.
- Call of Duty: Warzone + Call of Duty: Mobile → Call of Duty / #call-of-duty.
- Keep franchise aliases for discovery while preserving version/platform-specific matchmaking. Do not equate unrelated games or silently rewrite historical events.

### Proposed reserve/hidden entries (13)

Brawlhalla, Clash of Clans, Clash Royale, Fall Guys, Formula 1, Forza Horizon, Heroes of the Storm, League of Legends: Wild Rift, Mobile Legends: Bang Bang, Party Animals, Pokémon GO, SMITE 2, Wuthering Waves.

These are a proposed editorial reduction for the current community's gaming focus, not a verified ranking of global popularity. Some may already be hidden. Custom entries or demonstrably active communities may replace less-used retained entries within the cap.

## Implementation and live migration requirements

1. Read the actual guild-scoped catalog, canonical chat mappings, primary/overflow inventory and existing dependencies. Show counts and member demand only from existing authorized observations. No broad Production audit.
2. Enforce the curated cap before enabling new entries/default initialization, and do not create new numbered categories for the compact preset. Existing over-cap state remains visible for reviewed migration; no startup removal. Reuse existing visibility service and management UI rather than add another subsystem.
3. Preview each retained, hidden and grouped game with exact current role/chat identities. Choose canonical existing IDs where feasible; preserve old game/event identity and old role membership. Existing legacy rename edits the shared seed and is disabled in the tenant pilot; the new tenant-local canonical rename uses the existing database and a persisted source-ID marker instead. Verify both pairs and re-seeding before live use.
4. Review Compact Catalog reuses the existing batch Hide preview for the exact 15 reserve/secondary variant names, never hides custom games by omission, and preserves their roles and messages. Hide alone cannot reclaim slots.
5. Compact Games Layout reuses the one verified overflow category as a private Game Archive, moving already-hidden rooms there first and active overflow chats into the primary category. Revalidate exact IDs, dependencies, current visibility/overwrites, physical capacity and owner authorization; no unrelated channels, no new category and no deletion. Rename/restrict the old overflow only after all active rooms leave, retire the overflow mapping and save the archive mapping. Multiple/unknown destinations or insufficient capacity require review. The archive is staff-visible, not a second member-facing Games category.
6. Verify one member-facing Games category, at most 45 selectable entries, one chat per entry, no new overflow; member A/B access separation, admin visibility, event/version discovery, no duplicates or lost history, repeat preview. Keep generic portable library flexibility.

## Current status

CI_VERIFIED and integrated: draft PR #374 initial cap/default/no-overflow CI passed 46893349087/46893349045; preset review, private archive layout and health checks passed 46901113185/46901113181. Owner-reviewed canonical franchise rename and aliases, seed/manual recreation guards, resume and regression tests added at ba00664280070dbe7b84a368539afd9fe530f18c; exact CI 46905249622/46905249603 PASS; #374 merged at d881178acd7064c0be52da93919e64412b089e0e with identical tested source tree. Candidate RC7 #375 frozen at a81e8bbbafdb66c89b0c9de13e1759149d426240; exact candidate CI 46911496933 and source/archive qualification 46917153206 PASS; schema unchanged, archive ca51bb4f63e5a73a6c8b7aa74a5821eb3514f60593776a357eb1640ecee922e2. Protected controller extension #376 implemented, exact controller CI and registration pending. No live capacity assumption or retention increase. No new schema, shared seed edit, member-role transfer or history merge. Secondary-only members must select the shared role. Historical IDs and event titles remain intact, but the canonical display name becomes franchise-wide; no new version-specific event field. The cap is currently a Host configuration default, not a per-customer setting. No live migration or deployment. The user has approved the compact design direction; the exact proposed preset and cap are engineering choices, not a verified live inventory or confirmation of deletion. RC6 remains active. The new reviewed compact actions are not deployed yet. Existing RC6 bulk visibility selector can stage safe hides, but cannot itself complete franchise consolidation or category retirement. Do not launch another deployment for a partial change. Track #357 and L04; complete the coherent source migration/acceptance slice and keep other #134 member paths moving.
