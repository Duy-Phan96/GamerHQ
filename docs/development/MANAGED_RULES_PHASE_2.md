# Managed Rules — Phase 2 (#438)

Status: implementation for review; no CI result, live observation or deployment approval is implied.

## Base and integration boundary

Feature branch `feat/managed-rules-board` starts at develop `37e0e733c53a6dd3738e498cfe0ed2217e5721ce`.
At the start of this work, main was RC18 `44446b81e575994b08aaa674972f6324948e8902`,
RC19 release PR #448 was frozen at `3816966f9d51c6aeff8d5da39ca39e654af9fcae`,
and protected controller PR #450 was at `ab9695536cca85615940cc0d7001fc2f1b5572d4`.
GitHub compare returned **No common ancestor** between develop and RC19.
Normal feature PRs target develop per AGENTS.md. After RC19 is accepted, the main
release coordinator must transfer only the reviewed Phase 2 diff to the accepted
application baseline, preserving RC19's newer pin registration, compact selectors,
voice/information pin workflows and controller history. Do not merge unrelated
histories or rebuild the frozen RC19. Rerun the exact successor CI and all existing
qualification/backup/rollback gates. No protected workflow or release change here.

## Architecture and lifecycle

One guild-local key `rules_board:<guild-id>`, one existing
`managed_channel:<guild-id>:rules` mapping. The existing managed_message_content,
settings, locking and editor services remain authoritative; there is no new DB
schema, Skill, dependency, channel type or parallel content registry. Rules is
text-only; no buttons, links-as-buttons, or callbacks are allowed. The admin
editor's private Review Rules action is not a public message component.

The destination must be the unique mapped public read-only Rules text channel in
START HERE; private, renamed, duplicate, unmapped, removed or Skill-owned
destinations are blocked. Existing permission checks require View Channel and
Read Message History; publishing also requires Send Messages and Pin Messages.
No Rules-specific permission grant or automatic ACL repair is introduced.

The default is the owner's seven English headings/body in issue #438's first
comment, with the verified mapped need-support channel mentioned if available.
No arbitrary channel ID or name-only reference is guessed. Adopted and migrated
copy is preserved, including custom edits; its initial body is its reset default
and noncanonical copy is protected from portable bulk replacement.

| Evidence | Owner review outcome |
| --- | --- |
| Valid registered Host pin | REGISTERED; verify current identity, no write |
| One unlinked plain pinned Host rules message with recognized heading | ADOPT, preserving message ID/body/pin |
| One plain human-authored recognized Rules message | MIGRATE, exact Host copy; original unchanged |
| No normal messages in complete bounded history | CREATE with default text |
| Multiple, unsupported, stale, inaccessible, incomplete or unidentifiable evidence | REVIEW_REQUIRED, no writes |
| Durable pending create and unique exact already-sent Host message | RESUME pin/registration, no second send |
| Pending editor update with matching previous/desired fingerprint | RESUME_EDIT after owner preview |

Unknown send outcome without a verified message remains held, even if a bounded
scan appears empty. Never remove the pending intent just to retry. A definite
Discord 400/401/403/404 send rejection releases only the unfulfilled creation
intent. A send/pin/registry interruption retains durable identity/evidence; reopen
Review Rules. Creation intent is stored before send, exact returned ID before pin.
Verification reads the pin back before final registration. Concurrent template
and editor confirmations use the existing guild-operation and board locks.
A changed preview, expired confirmation, actor or guild mismatch is rejected.

## Owner/admin operation

1. Owner: `/server pinned-messages` → **Review Rules**. Review the exact draft,
   channel mapping, existing identity and status. No Discord write at preview.
2. Owner: **Confirm Rules** only for CREATE/ADOPT/MIGRATE/RESUME/RESUME_EDIT.
   Reopen Review Rules and verify REGISTERED, the official message ID and pin.
3. For manual migration, open the official and previous messages in Discord,
   compare the content and verify the bot author and pin. The owner may then
   explicitly remove the obsolete manual message using Discord's own delete or
   unpin confirmation. No Host operation removes it; generic duplicate cleanup
   is blocked for the Rules board. Leave the old message if there is any doubt.
4. Owner/admin: select the Rules channel in the normal editor → Edit Content →
   Preview → Save Changes. Ordinary members and moderators without Administrator
   are denied. Use existing JSON export/import with guild/snapshot binding; the
   portable content pack recognizes the logical board `rules`. It never creates
   a board and protects customized text.
5. For existing guilds with a missing mapping, resolve the existing channel via
   the existing reviewed setup/reconcile flow before Review Rules. Do not create
   a second channel. New Gaming Community setup includes Rules in entry points;
   its normal owner preview creates the single pin when the new channel is
   verified. Repeated setup must not republish or overwrite a registered pin.

## Manual acceptance (Mainchat only, after integration and approved test scope)

- Inventory channel, pin IDs/authors, original text and native Rules Screening
  and Onboarding settings read-only before testing. Verify the support mapping.
- On approved Servertest, perform fresh setup, verify exactly one plain Host pin,
  native screening unchanged, no extra resources, and repeat setup with no
  additional Rules send or ID change.
- On approved Staging, use an existing manually authored rule fixture, verify
  the preview leaves it untouched, confirm the official copy, compare both, then
  owner explicitly removes only the verified obsolete fixture. Verify original
  content remains until that separate step.
- Test owner/admin editing, JSON round-trip, stale preview and moderator/member
  denial. Verify permission denial and multiple candidates are fail-closed.
- Test a send/pin interruption offline or in a separately authorized disposable
  fixture, not by interrupting live Production. Verify retry identity and two
  independent tenant DBs. Review unrelated pin and template regressions.
- Before any future Production action, check actual release identity and live
  Rules history read-only. Require owner preview/confirm, separate legacy
  cleanup approval and normal protected release gates.

## Rollback / existing installations

There is no SQL schema migration. No startup or automatic live conversion is
added. Roll back the application via the existing accepted release/backup
procedure; do not remove the registry mapping or Discord message as an automatic
consequence. A prior application may report the new board as unsupported; its
message and content remain. Record the new message ID and export the text before
rollback. Preserve the previous manual message until owner acceptance; if already
removed, restoration is a separate owner-approved operation using the reviewed
copy. Never restore an unrelated tenant's DB or discard an unresolved creation
intent to force publication.

No native Rules Screening, onboarding settings, role/category setup, Skill
contracts, release metadata, workflows or deployment authorization are changed.
