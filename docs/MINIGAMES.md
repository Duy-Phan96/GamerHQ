# 🎲 MINIGAMES

Owner idea 2026-12-24: a category for small community games. First game: **Counting**.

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

- The bot counts along three times a day, at one random time in each third of 08:00–22:00 UTC.
  It never counts twice in a row, waits when nobody has counted since, and leaves
  every full thousand to a member.
- The rules are pinned and posted again once a day (from 16:00 UTC), because a pin gets
  overlooked. Yesterday's copy is deleted. No new post when nobody wrote since the last one.
- Numbers written while the bot was offline are read afterwards and count normally.
- The public texts do not mention a gift (owner 2026-12-24). The staff note at every full
  thousand reminds the team that a surprise would fit.

## Owner setup

1. [Discord Developer Portal](https://discord.com/developers/applications) → the bot's app →
   **Bot** → **Privileged Gateway Intents** → **Message Content Intent** on → **Save Changes**.
   Do this before the update starts; the bot checks the switch only when it starts.
2. `/server manage` → **Update Server** → **Apply Template**: creates 🎲 MINIGAMES with
   `#counting`, places it below EVENTS and pins the rules. Other categories keep their order.

Without the switch the bot runs normally. `#counting` then says that the game is not open
yet, and Apply Template shows a hint. Deleting the channel ends the game.

## Privacy

With the switch on, Discord sends the bot the text of all messages in channels it can see.
The Counting code looks only at `#counting`. Stored is one setting per server: count, record, IDs of the last member
and message, today's bot times. Message text is never stored or logged. Prefix commands
(`!help`) are switched off, so message text never triggers a command.

## Technical notes

- `services/counting.py` (rules, texts, state), `cogs/minigames.py` (listeners, minute loop).
- `bot.py` asks for the intent only when the application flags allow it; asking without the
  switch would make Discord refuse the connection.
- `services/channel_layout.place_new` moves a newly created category to its place once, with
  **Undo** in the Owner Change Log.
- State: `counting_state:<guild>`; no database migration, no role change.
- Tests: `tests/test_counting.py`, `tests/test_channel_layout.py`.

Not built: luck game (slots or pulls); rules and rewards are open.
