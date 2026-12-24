# Private temporary voice

_Owner decision 2026-12-21. The rules gate and tutorial planned with it were dropped (owner 2026-12-23) and removed from the code._

Code: `services/temp_voice_service.py` (`make_private`, `make_public`, `grant_private_access`),
buttons in `cogs/voice_controls.py`. Tests: `tests/test_voice_area.py`.

- **Make Private** (room owner or staff): saves the current `View Channel` value of every role
  overwrite (`temp_voice_private:<channel>`), denies `View Channel` for @everyone and those roles
  (Music Bots keep access; staff roles without Administrator get `View Channel`) and gives everyone already in the room a member overwrite.
- **Invite a player** in a private room gives that member `View Channel` + `Connect` and sends the
  invite DM. In a public room the invite still only sends the DM.
- **Make Public** restores the saved role values and removes the member grants it added.
- Closing or deleting the room forgets the private state.
