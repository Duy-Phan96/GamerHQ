# Reciprocal Progression / recruitment role qualification (#458)

Isolated follow-up on paired RC21-derived source 94e2a3f8874c6989666b3cc2131aa130a4df5811, not a release candidate. Do not merge this qualification PR into its test base; IRM owns scoped successor transfer.

- New team mapping checks all current holders using the Discord member API (not cached role.members), and rechecks on confirm. Existing unchanged mappings need not be empty; prior ownership needs separate reviewed evidence.
- Public progression.get-config.v1 protects configured role and channel_access rewards, including disabled rewards. Missing installed configuration or retained uninstalled storage blocks new mapping. No Skill-private JSON inspection. No config, XP or member-role deletion.
- Shared tenant-bound process-local lock covers team mapping confirmation and Progression configuration mutation. The host records a permanent role-use intent before any Progression Discord grant, including ambiguous outcomes and already-held roles. The marker and team mapping write use the same SQLite transaction discipline, with explicit reciprocal checks. No schema migration; use existing settings.
- Grant intent is conservative and never auto-cleared. Previously used role IDs recorded after this patch cannot become team roles. A new role must be dedicated and initially unheld. Existing roles are not removed automatically.
- Existing pre-patch mappings, historical XP role assignments, past ambiguous effects and manual Discord role changes require owner/IRM review before activation. In particular old holders may already have organizer authority; the candidate does not retroactively attribute their origin. External role changes and external writers are outside the process-local lock; normal single-writer/runtime rules still apply. No claim of live acceptance or complete retroactive history.
- Qualification VERSION/CHANGELOG are CI-only; transfer scoped source/tests onto approved successor and do not copy the development version into a release.

Offline regressions exercise actual mapping preview/confirm, late holders, permanent grant intent after a Discord timeout, reciprocal Host config routing, the lock ordering for a concurrent config write and mapping confirmation, incomplete member inventory, and scoped marker identity. Full CI is mandatory; these test definitions alone are not a PASS.
