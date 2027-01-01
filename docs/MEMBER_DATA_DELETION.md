# Delete the data of a member

For requests such as "please delete my data". Works by Discord user ID, also when the person
has already left the server. Owner only.

## Steps

1. Check that the request really comes from this Discord account (message from the account itself).
2. `/server manage` → **Members** → **Delete Member Data** → enter the Discord user ID.
3. The preview names the account and counts the records. Nothing has changed yet. If something
   has to be finished first (hosted event, open ticket, own voice room), it says so.
4. **Delete Permanently**. All or nothing: afterwards the bot searches every column of every table
   for the ID and undoes the deletion if a single one is left.

The private server log gets one line without name or ID.

## What is deleted

- XP, levels, achievements, XP history and receipts, dailies, leaderboard entry.
- Event memberships, attendance, invitations, applications, Say Thanks. Upcoming events are left properly.
- Tickets, support and team applications, suggestions, including closed ticket chats and the staff card.
- Member card, streamer card, collab card, invite links with their numbers (streamers and friends), Twitch connection, streamer applications.
- Settings and mini games: website consent, votes, follows, Say Hi, private message topics, language, reminders, hunter bag, phones registered for messages about searches, running search for players (the post in the game's channel is updated within a minute).
- A person who is still on the server also loses the rank roles and starts at zero.

## What stays on purpose

- **Shared records without the person:** finished events keep date, game and the other players. Name and
  description of events the person hosted are removed. Team log entries stay without the person.
- **Numbers of other members**, for example how many thanks somebody received.
- **Messages in Discord channels**, written by the person or by the bot about them (level-ups, ticket log
  in the staff channel), and Discord roles other than ranks. They belong to Discord, not to the bot's storage.
- **Applications sent by e-mail through the website form**: posts in the staff channel without a
  Discord ID. They end by themselves after the days set for them.
- **Technical logs**: three files of 10 MB, overwritten in turn. They can contain IDs.
- **Bans** are kept by Discord.

## Backups

- Daily snapshots and the snapshots before updates are deleted once they are **14 days** old
  (daily job, `tools/backup_database.py --daily … --prune`). Copies made to rehearse an update are
  deleted at the end of the update.
- Only files named by this repository are touched (`gamerhq-daily-DATE.db`,
  `gamerhq-…-TIMESTAMPZ.db`). The job reports how many other `.db` files lie there; copies made by hand
  or on another machine have to be deleted by hand.
- **After restoring a backup, repeat every deletion made since that backup.** The requests are in the
  owner's mailbox or messages; the bot keeps no list of deleted people.

## For developers

`services/member_erasure.py` lists every table. `tests/test_member_erasure.py` fails for a new table
that is not listed. New settings and Skill records that contain a Discord ID in the key, as a JSON key
or as a JSON value are found without extra code. If a record needs the person to stay readable, add a case
to that test. On Staging the Self-Test runs a complete deletion for an invented member after every deploy.
