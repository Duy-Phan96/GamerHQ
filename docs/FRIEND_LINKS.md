# Friend links: own invite link for every member

Owner 2026-12-30. Code: `services/friend_invites.py`, `cogs/friend_links.py`, `hosts/gamerhq/member_invite.py`;
counting and storage are shared with the [streamer links](STREAMER_HUB.md#invite-link-per-streamer) in
`services/streamer_invites.py`. **Off by default.**

- **Turn on:** `/server manage` → **Members** → **Friend Links** → **Turn On**. Do this only after the privacy text on the
  website covers it. It also adds the achievement and refreshes `#xp-progression`. No **Apply Template** needed.
- **Members:** **Invite Friends** in `/profile` or the website ([routes](public-api.md#friend-links)) creates one own link that
  never expires. They see how many friends joined, stayed for 7 days and are in their first 7 days. Numbers, never names.
- **Streamers** can have both links. They count separately, and the team overview `/streamer-invites` shows only the streamer links.
- **Against second accounts:** returning members, bots and Discord accounts younger than 30 days do not count, and the
  achievement **Bring a Friend** (100 XP) exists once per member, after a friend has stayed for 7 days. It is not needed for GamerHQ Legend.
- Joins while the bot was offline count as joined, without a 7-day result.
- **Turn Off** keeps the links working, stops counting and deletes the stored IDs of new members. The achievement stays in the list
  until an administrator disables it under **Skills** → **XP & Progression** → **Configure** → **Achievements**.

## Limit

Discord allows 1,000 invites per server, all kinds together (API error 30016; the help page says 999). Friend links stop once the server has **900**, so
the team and the streamers still get theirs. Existing links keep working. Members then read that there is no room, and the website gets
`links_full`. Links of members who leave are deleted and make room again.

## Stored

In `settings`, together with the streamer links; no database migration:

- per link: the owner's ID, totals per week and the code, until the owner leaves the server. Then the bot deletes the link in Discord and its numbers;
  departures during downtime are caught up hourly;
- the ID of a friend who joined: until they leave, at most 7 days;
- in Progression: that the member has the achievement, without the friend's ID.

[Delete Member Data](MEMBER_DATA_DELETION.md) removes both sides.

## Permissions

Manage Server (reads the counters, deletes own links) and Create Invite, both part of the Core install. The link leads to the rules channel.
