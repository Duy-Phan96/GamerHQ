"""Follow a member from their card (owner 2026-12-29).

Followers get one private message when the member joins or hosts a public event.
Streamers have the same button on their Streamer Card (owner 2026-12-30). A member
can only be followed after turning **Let members follow me** on; turning it off
removes every follower. The whole feature needs the server-wide switch in
``contact_switch``. One setting per guild holds everything::

    {"followers": {member: [follower, ...]},   # only members who allow it
     "events": {member: {event: state}},       # what was already announced
     "since": {member or follower: time}}      # to notice who left and came back unseen

An event state is the time the join was first seen, or the followers who still
have to be told; an empty list is done. A member without an "events" entry was
just switched on: their current events count as known.
"""
import json
import logging
import time

import discord

from database import db, tenants
from services.contact_switch import available, followable

log = logging.getLogger(__name__)
CUSTOM_ID = "gamerhq:follow:"
FOLLOW_LIMIT = 25
DELAY_SECONDS = 60  # a wrong click on Join tells nobody
MAX_MESSAGES = 25  # per 30-second event cycle; the rest follows in the next one
UNAVAILABLE = "Follow is unavailable right now. Please try again."


class FollowError(ValueError):
    """A member-facing reason why nothing changed."""


def _key(guild_id):
    return f"member_follows:{int(guild_id)}"


def _load(guild_id):
    return json.loads(db.get_setting(_key(guild_id)) or '{"followers": {}, "events": {}}')


def _people(data):
    return {*data["followers"], *(who for ids in data["followers"].values() for who in ids)}


def _save(guild_id, data):
    tenants.require_guild(guild_id)
    since, people = data.get("since", {}), _people(data)
    data["since"] = {who: since.get(who, int(time.time())) for who in people}
    db.set_setting(_key(guild_id), json.dumps(data))


def restart(guild_id):
    """Forget what was announced; current event joins count as known again."""
    data = _load(guild_id)
    data["events"] = {}
    _save(guild_id, data)


# No function below awaits between _load and _save, so changes never overlap.

def allowed(guild_id, member_id):
    return available(guild_id) and str(member_id) in _load(guild_id)["followers"]


def count(guild_id, member_id):
    return len(_load(guild_id)["followers"].get(str(member_id), ()))


def set_allowed(guild_id, member_id, value):
    data, member = _load(guild_id), str(member_id)
    if value:
        data["followers"].setdefault(member, [])
    else:
        data["followers"].pop(member, None)
        data["events"].pop(member, None)
    _save(guild_id, data)


def forget(guild_id, member_id):
    """A departed member follows nobody and is followed by nobody."""
    data, member = _load(guild_id), str(member_id)
    if member not in data["followers"] and not any(member in ids for ids in data["followers"].values()):
        return
    data["followers"].pop(member, None)
    data["events"].pop(member, None)
    for ids in data["followers"].values():
        if member in ids:
            ids.remove(member)
    _save(guild_id, data)


def ended(guild_id, present):
    """Who in ``present`` (member: join time, 0 if unknown) left and came back since they were stored."""
    data = _load(guild_id)
    since = data.get("since", {})
    return {who for who in _people(data) & present.keys() if present[who] > since.get(who, present[who])}


def people(guild_id):
    return _people(_load(guild_id))


def toggle(guild_id, follower_id, member_id):
    """Follow or unfollow; returns whether the follower follows now."""
    data, follower = _load(guild_id), str(follower_id)
    ids = data["followers"].get(str(member_id))
    if ids is None or not available(guild_id):
        raise FollowError(f"<@{member_id}> can't be followed at the moment.")
    if follower in ids:
        ids.remove(follower)
        _save(guild_id, data)
        return False
    if sum(follower in others for others in data["followers"].values()) >= FOLLOW_LIMIT:
        raise FollowError(f"You can follow up to {FOLLOW_LIMIT} members. Unfollow someone first.")
    ids.append(follower)
    _save(guild_id, data)
    return True


class FollowButton(discord.ui.DynamicItem[discord.ui.Button], template=CUSTOM_ID + r"(?P<member>[1-9][0-9]{0,19})"):
    """Survives restarts: the custom ID names the member of the card."""

    def __init__(self, member_id, label="Follow"):
        super().__init__(discord.ui.Button(label=label[:80], emoji="⭐", style=discord.ButtonStyle.secondary,
                                           custom_id=f"{CUSTOM_ID}{member_id}"))
        self.member_id = member_id

    @classmethod
    async def from_custom_id(cls, _interaction, _item, match):
        return cls(int(match["member"]))

    async def callback(self, interaction):
        guild, user = interaction.guild, interaction.user
        if guild is None or not isinstance(user, discord.Member) or user.bot:
            return await interaction.response.send_message("Use Follow on the server.", ephemeral=True)
        if not followable(guild.id, guild.get_member(self.member_id)):
            return await interaction.response.send_message(
                f"<@{self.member_id}> can't be followed at the moment.", ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none())
        if user.id == self.member_id:
            from services.contact_settings import ContactSettingsView
            view = ContactSettingsView(guild.id, user.id)
            return await interaction.response.send_message(view.text(), view=view, ephemeral=True)
        try:
            if toggle(guild.id, user.id, self.member_id):
                text = (f"⭐ You follow <@{self.member_id}>. You get a private message when they join or host a public event. "
                        "Press **Follow** again to stop.")
            else:
                text = f"You no longer follow <@{self.member_id}>."
        except FollowError as exc:
            text = str(exc)
        except Exception as exc:
            log.warning("Follow failed guild=%s error=%s", guild.id, type(exc).__name__)
            text = UNAVAILABLE
        await interaction.response.send_message(text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


# ---------------------------------------------------------------- messages

def upcoming(guild_id, snapshot, now):
    """Public events with sessions that have not started: {event: {"name", "start", "players": {member: first start}, "hosts": set}}.

    Organizer and co-hosts count as players: followers hear about an event they only host, too."""
    from services.event_cohosts import get as cohosts, ordered
    events = {event["id"]: event for event in snapshot["events"]}
    result = {}
    for row in sorted(snapshot["occurrences"], key=lambda item: item["startAt"]):
        event = events.get(row["eventId"])
        if (event is None or event["status"] != "active" or event["config"]["visibility"] != "public"
                or row["status"] not in ("scheduled", "active") or row["startAt"] <= now):
            continue
        found = result.setdefault(event["id"], {"name": str(event["config"]["name"]), "start": row["startAt"],
                                                "players": {}, "hosts": set(ordered(
                                                    event.get("ownerId"), cohosts(guild_id, event["id"])))})
        for player in (found["hosts"] | set(row["participants"])) - set(event.get("revokedAccess", ())):
            found["players"].setdefault(player, row["startAt"])
    return result


def plan(data, public, linked, known_ids, now):
    """Update the event states in place: new joins wait, waited joins get their followers.

    An event without its public card (``linked``) keeps waiting until there is something to open.
    """
    for member, followers in data["followers"].items():
        joined = {event for event, item in public.items() if member in item["players"]}
        states = data["events"].get(member)
        if states is None:
            data["events"][member] = {event: [] for event in joined}
            continue
        for event, state in list(states.items()):
            if event not in known_ids or (event not in joined and not isinstance(state, list)):
                del states[event]  # deleted, or left again before anyone was told
            elif event not in joined:
                states[event] = []  # joining again later is no news
        for event in joined:
            state = states.setdefault(event, int(now))
            if event in linked and not isinstance(state, list) and now - state >= DELAY_SECONDS:
                states[event] = [who for who in followers if who not in public[event]["players"]]


def message(guild, member, event, start_at, event_url, card_url, *, hosts=False):
    from cogs.event_editor import safe
    text = (f"⭐ **{safe(member.display_name, 100)}** {'hosts' if hosts else 'joined'} **{safe(event, 100)}** on {safe(guild.name, 100)}.\n"
            f"Starts <t:{start_at}:R> · <t:{start_at}:F> (your local time).\n"
            "-# You get this because you follow them. Press **Follow** on their card to stop.")
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Open Event", url=event_url))
    if card_url:
        view.add_item(discord.ui.Button(label="Open Card", url=card_url))
    return text, view


async def sync(runtime, guild, *, now=None):
    """Tell followers about new event joins; returns the number of messages tried."""
    if guild.unavailable or not available(guild.id) or not _load(guild.id)["followers"]:
        return 0
    from services.event_calendar import read_snapshot
    from services.event_reminders import public_card_url
    from services.profile_directory_service import card_link
    from services.streamer_area import card_url as streamer_card
    snapshot = await read_snapshot(runtime, guild)
    if snapshot is None:
        return 0
    now = time.time() if now is None else now
    public = upcoming(guild.id, snapshot, now)
    links = {event: url for event in public if (url := public_card_url(guild, event))}
    known_ids = {event["id"] for event in snapshot["events"] if event["status"] != "deleted"}
    data = _load(guild.id)
    plan(data, public, links, known_ids, now)
    _save(guild.id, data)
    due = [(member, event, who) for member, states in data["events"].items()
           for event, state in states.items() if event in links and isinstance(state, list) for who in state]
    for member_id, event, who in due[:MAX_MESSAGES]:
        # Taken off the list before sending: a lost answer never leads to a second message.
        data = _load(guild.id)
        waiting = data["events"].get(member_id, {}).get(event)
        if not waiting or who not in waiting:
            continue
        waiting.remove(who)
        _save(guild.id, data)
        if who not in data["followers"].get(member_id, ()):
            continue
        try:
            member, follower = await guild.fetch_member(int(member_id)), await guild.fetch_member(int(who))
            if not followable(guild.id, member):
                continue  # no longer a streamer
            text, view = message(guild, member, public[event]["name"], public[event]["players"][member_id],
                                 links[event], streamer_card(guild, member.id) or await card_link(guild, member.id),
                                 hosts=member_id in public[event]["hosts"])
            await follower.send(text, view=view, allowed_mentions=discord.AllowedMentions.none())
        except (discord.NotFound, discord.Forbidden):
            continue  # left the server or closed their private messages
        except Exception as exc:
            log.warning("Follow message unconfirmed guild=%s error=%s", guild.id, type(exc).__name__)
    return len(due[:MAX_MESSAGES])
