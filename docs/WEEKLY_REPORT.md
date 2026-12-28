# Weekly team report

Owner 2026-12-28. Code: `services/weekly_report.py`, `cogs/weekly_report.py`. **Off by default.**

`/server manage` → **Logs** → **Weekly Report**: choose the channel and the day, look at **Preview**, then **Turn On**.
Without a choice it uses the private server log and Monday. The report comes from 10:00 (Berlin) and covers the last full
calendar week, Monday to Sunday. If the bot was offline at that time, it comes later in the same week.

| Line | What is counted |
| --- | --- |
| New members | People who join for the first time; returning members and bots do not count |
| Members who left | Everyone who leaves, also by kick or ban |
| Still here after a week | Of those who joined in the week before, how many are members now |
| Hours together in voice | Each person's time with at least one other person, without the AFK channel and bots; checked once per minute |
| Event sessions, event sign-ups | Sessions that started, and the players signed up at that moment, private events included |
| Joined through streamer links | Only while the [streamer links](STREAMER_HUB.md#invite-link-per-streamer) are on |

- Every number is compared with the week before, as soon as two full weeks were counted.
- Counting starts with **Turn On**; turning it off and on again starts over, because a gap would look like a quiet week.
- **Privacy:** only totals per week are stored (`settings`, 60 weeks), never who joined, talked or played. "Still here" is read from Discord's join
  dates when the report is written.
- The channel must be private: if normal members can see it, it is refused, and nothing is posted if it becomes public later.
- While the bot is offline nothing is counted. No new permission, role or channel, no database migration.
