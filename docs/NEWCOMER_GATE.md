# Rules gate, tutorial and private voice

_Owner decision 2026-12-21: next bigger patch = new members (accept rules, tutorial only
new members see, step-by-step first steps) + private temporary voice._

## Rules gate and tutorial

> **Frozen 2026-12-21 (owner):** the tutorial does not fit; a new concept will show what members can do on the server instead of listing channels. The menu entry is removed, the gate stays off (no new member gets the roles). Code stays for the redesign.

Code: `services/newcomer_gate.py`, `cogs/newcomer.py`, admin view `RulesGateView` in
`cogs/server_management.py`. Tests: `tests/test_newcomer_gate.py`.

| Piece | What it does |
| --- | --- |
| Role **📜 Rules Pending** (`managed_role:<guild>:rules-pending`) | No permissions. Denied `View Channel` on every channel that @everyone can see, except rules, welcome, guide, faq and `#tutorial`. |
| Role **🌱 New Member** (`managed_role:<guild>:new-member`) | No permissions. The only member role that sees `#tutorial`. |
| Channel **#🎓・tutorial** in START HERE (`managed_channel:<guild>:tutorial`) | Read-only. Hidden for @everyone; New Member, staff and the bot see it. Pinned panel (`newcomer_panel:<guild>`). |
| Panel buttons (persistent) | **Accept Rules** removes Rules Pending (server opens). **Take the Tour** opens the existing Get Started tour. **Finish Tutorial** removes both roles (channel disappears). |
| Join listener | While the gate is on (`newcomer_gate:<guild>` = `1`), every new human member gets both roles. Bots are skipped. |
| Channel-create listener | A new channel that @everyone can see is hidden for Rules Pending right away. |

Order of the steps on the panel: rules → introductions → general → choose your games →
gaming chat / events → marketplace → Finish Tutorial.

Safety:

- Existing members never get either role, so turning the gate on changes nothing for them.
- Turning it off removes both roles from everyone; the channel permissions stay but have no effect.
- **Finish Tutorial** also removes Rules Pending, so nobody can lock themselves out.
- An existing role with the same name is only adopted when it has no permissions; otherwise manual review.
- Channel permissions are additive (one overwrite for Rules Pending per channel); other overwrites are kept.
- Known limit: a channel that grants `View Channel` to a role the new member already has (for example a game role) stays visible, because Discord lets role allows win over role denies. New members have no such roles at join.

Owner path: `/server manage` → **Members** → **Rules Gate & Tutorial** → **Preview Enable** → **Confirm Enable**.
Later: **Refresh Tutorial** (re-checks channels and the panel) or **Turn Off** → **Confirm Turn Off**.

Not yet built (follow-ups): automatic end of the tutorial after some days; XP for tutorial steps.

## Private temporary voice

Code: `services/temp_voice_service.py` (`make_private`, `make_public`, `grant_private_access`),
buttons in `cogs/voice_controls.py`. Tests: `tests/test_voice_area.py`.

- **Make Private** (room owner or staff): saves the current `View Channel` value of every role
  overwrite (`temp_voice_private:<channel>`), denies `View Channel` for @everyone and those roles
  (staff and Music Bots keep access) and gives everyone already in the room a member overwrite.
- **Invite a player** in a private room gives that member `View Channel` + `Connect` and sends the
  invite DM. In a public room the invite still only sends the DM.
- **Make Public** restores the saved role values and removes the member grants it added.
- Closing or deleting the room forgets the private state.
