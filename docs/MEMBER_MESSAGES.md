# Private messages by topic

Owner decision 2026-12-29: members choose on the website what the bot writes to them privately. No
pings in channels, because Discord has its own settings for those. Everything is off until the member
switches it on; holding a notification role is not such a choice.

| Topic | Key | When | Content |
| --- | --- | --- | --- |
| New Events | `new-events` | About 10 minutes after a new public event is posted, at most one message an hour | Name, start in local time, link to the event. Not for its host and players. A recurring event only once |
| Giveaways | `giveaways` | About 10 minutes after a post in `#giveaways`, at most one message an hour | Title and link to the post |
| Gaming News | `gaming-news` | Once a day from 18:00 (Berlin) | Up to 5 titles from `#gaming-news` of the last 24 hours, each with its link, and the number of further posts |
| Gaming Deals | `gaming-deals` | Once a day from 18:00 (Berlin) | The same from `#gaming-deals`, with the [ad label](PARTNERS.md#ad-label) at the top |

Without new posts there is no message. Links lead to the post in Discord and only to channels the member
can see. Every message says why it came and has the button **Notifications**, which opens
`/me/notifications` on the website (`GAMERHQ_WEBSITE_URL`, default `https://gamerhq.app`). A button that
switches the topic off inside the message is not possible: the bot accepts buttons only on the server.

## Switches

- **Server:** `/server manage` → **Members** → **Private Messages**. Every topic is off by default. Turn one on
  only after the privacy text on the website covers it. What happens while a topic is off is never sent
  later. *Preview a message* shows the message with current content, only to the administrator.
- **Member:** the website through [`/public/v1/me/messages`](public-api.md#private-messages-of-the-bot).
  Event reminders keep their own switch (**DM Reminder**).

## Sending

`cogs/member_messages.py` runs every minute. At most 10 messages leave per run with a pause of 2 seconds,
so Discord does not take them for spam. The list of open messages survives a restart; a member is taken
off it before sending, so nobody gets a message twice. If Discord slows the bot down, the rest waits for
the next run. News and deals still open at 22:00 are dropped, giveaways after 12 hours, events once they started.

## Stored data

Only the topics a member switched on, with their join time (`member_messages:<guild>`), and for a short
time who still gets an open message (`member_messages_outbox:<guild>`). Switching a topic off deletes both.
Leaving the server deletes everything, also when the bot was offline at that moment (checked at the next start).

## Checks

Staging blocks all private messages of the bot, so there the website switches, the settings screen and the
previews are checked. The delivery itself is checked on Production after the release.
