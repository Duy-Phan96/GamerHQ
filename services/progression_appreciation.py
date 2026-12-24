"""Say Thanks Host bridge (#511 R3/R4).

The Host owns Discord identity, gateway observation and delivery. Event
Manager 0.1.13 owns presence, receipts and counters; Progression 0.4.0 owns
XP and achievements. Every Skill call here is actorless (trusted Host) and
the Web transport denies these namespaces. No new scheduler: the existing
progression minute cycle calls :func:`cycle`.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
import logging
import math
import re
import time

import discord

from database import db, tenants
from services.progression_board import NO_DAILY_LIMIT

log = logging.getLogger(__name__)
EVENT_SKILL = "event-manager"
XP_SKILL = "progression"
QUALIFIED_SECONDS = 3600
MAX_SEGMENT_SECONDS = 60
MAX_SAMPLE_GAP_SECONDS = 65
ENTRY_CUSTOM_ID = "gamerhq:say-thanks"
HEX = re.compile(r"[0-9a-f]{64}")
OCCURRENCE = re.compile(r"[a-zA-Z0-9-]{1,64}:[1-9][0-9]{0,18}")
EVENT_ID = re.compile(r"[a-zA-Z0-9-]{1,64}")
FIELDS = {"receiptId", "guildId", "occurrenceId", "giverId", "recipientId", "acceptedAt", "epoch"}
TERMINAL = ("awarded", "capped", "duplicate", "recorded")


def em(op):
    return f"event-manager.appreciation-{op}.v1"


AWARD = "progression.appreciation-award.v1"
SETUP = "progression.appreciation-setup.v1"
CONFIG = "progression.get-config.v1"
EVENT_CONTRACTS = frozenset(em(op) for op in (
    "authorities", "presence", "candidates", "accept", "pending", "ack", "stats"))
XP_CONTRACTS = frozenset({AWARD, SETUP, CONFIG})


def activation_key(guild_id):
    return f"progression_appreciation_not_before:{int(guild_id)}"


def entry_key(guild_id, channel_id):
    return f"appreciation_entry:{int(guild_id)}:{int(channel_id)}"


def cutover(guild_id, *, now=None):
    """The explicit per-guild Say Thanks epoch, or None when switched off."""
    tenants.require_guild(guild_id)
    value = db.get_setting(activation_key(guild_id))
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,9}", value):
        return None
    instant = int(value)
    now = int(time.time()) if now is None else now
    return instant if instant <= min(now, 4_102_444_800) else None


def supports(bot):
    runtime = getattr(bot, "skill_runtime", None)
    registry = getattr(runtime, "registry", None)
    if registry is None:
        return False
    for skill, contracts in ((EVENT_SKILL, EVENT_CONTRACTS), (XP_SKILL, XP_CONTRACTS)):
        if not registry.contains(skill):
            return False
        manifest = registry.get(skill).manifest
        if ("storage.atomic" not in manifest.permissions
                or not contracts <= {item.id for item in manifest.management_apis.exposes}):
            return False
    return True


def places_supported(bot):
    """Event Manager 0.1.15+ counts presence in Host fixed meeting places."""
    try:
        version = bot.skill_runtime.registry.get(EVENT_SKILL).manifest.version
        return tuple(int(part) for part in version.split(".")[:3]) >= (0, 1, 15)
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


async def running(bot, guild_id):
    if not supports(bot):
        return False
    for skill in (EVENT_SKILL, XP_SKILL):
        status = await bot.skill_runtime.status(guild_id=guild_id, skill_id=skill)
        if not (status.installed and status.enabled and status.running):
            return False
    return True


async def _call(bot, guild_id, skill, contract, payload):
    return await bot.skill_runtime.call_management(guild_id=guild_id, skill_id=skill,
                                                   contract_id=contract, payload=payload)


async def ready(bot, guild_id, *, now=None):
    """Return the active epoch when both Skills agree Say Thanks is on."""
    epoch = cutover(guild_id, now=now)
    if epoch is None or not await running(bot, guild_id):
        return None
    result = await _call(bot, guild_id, XP_SKILL, CONFIG, {})
    config = result.get("config") if isinstance(result, Mapping) else None
    policy = config.get("appreciationXp") if isinstance(config, Mapping) else None
    if (isinstance(policy, Mapping) and policy.get("enabled") is True
            and type(policy.get("epoch")) is int and policy["epoch"] == epoch):
        return epoch
    return None


async def status(bot, guild_id):
    """Admin projection: supported, enabled, epoch and XP policy."""
    if not await running(bot, guild_id):
        return {"supported": supports(bot), "enabled": False, "epoch": None, "xp": None, "dailyCap": None}
    result = await _call(bot, guild_id, XP_SKILL, CONFIG, {})
    policy = dict(((result or {}).get("config") or {}).get("appreciationXp") or {})
    epoch = cutover(guild_id)
    return {"supported": True, "enabled": bool(policy.get("enabled")) and epoch is not None
            and policy.get("epoch") == epoch, "epoch": epoch,
            "xp": policy.get("xp", 5), "dailyCap": policy.get("dailyCap", 100)}


async def set_enabled(bot, guild_id, enabled, *, now=None):
    """Owner/admin switch. Turning on starts a fresh epoch (no retroactive
    presence or thanks); turning off keeps every receipt and achievement."""
    tenants.require_guild(guild_id)
    if not await running(bot, guild_id):
        raise ValueError("Say Thanks needs the current Event Manager and Progression Skills enabled.")
    now = int(time.time()) if now is None else now
    if enabled:
        payload = {"enabled": True, "epoch": now}
        config = await _call(bot, guild_id, XP_SKILL, CONFIG, {})
        if not ((config or {}).get("config") or {}).get("appreciationXp"):
            payload["dailyCap"] = NO_DAILY_LIMIT  # First time on: no daily limit (owner 2026-12-24).
        result = await _call(bot, guild_id, XP_SKILL, SETUP, payload)
        db.set_setting(activation_key(guild_id), str(now))
    else:
        db.set_setting(activation_key(guild_id), "")
        result = await _call(bot, guild_id, XP_SKILL, SETUP, {"enabled": False})
    return result


# ---------------------------------------------------------------- presence

@dataclass(frozen=True)
class Authority:
    """One active native occurrence with its current event voice channel."""
    event_id: str
    start_at: int
    end_at: int
    channel_id: int
    event_revision: int
    revision: int
    members: frozenset
    fixed_place: bool = False

    @classmethod
    def parse(cls, raw):
        if not isinstance(raw, Mapping):
            raise ValueError("Invalid Say Thanks authority.")
        members = raw.get("members")
        channel = raw.get("channelId")
        values = (raw.get("startAt"), raw.get("endAt"), raw.get("eventRevision"), raw.get("revision"))
        if (not isinstance(raw.get("eventId"), str) or not EVENT_ID.fullmatch(raw["eventId"])
                or not isinstance(channel, str) or not channel.isdecimal() or not 0 < int(channel) < 2**64
                or not all(type(v) is int and 0 < v < 2**63 for v in values)
                or not raw["startAt"] < raw["endAt"] <= raw["startAt"] + 86400
                or not isinstance(members, (list, tuple)) or len(members) > 500
                or not all(isinstance(m, str) and m.isdecimal() and 0 < int(m) < 2**64 for m in members)):
            raise ValueError("Invalid Say Thanks authority.")
        return cls(raw["eventId"], raw["startAt"], raw["endAt"], int(channel),
                   raw["eventRevision"], raw["revision"], frozenset(int(m) for m in members),
                   raw.get("fixedPlace") is True)

    def payload(self, member_id, observed_from, observed_until, epoch):
        return {"eventId": self.event_id, "startAt": self.start_at, "memberId": str(member_id),
                "channelId": str(self.channel_id), "eventRevision": self.event_revision,
                "revision": self.revision, "observedFrom": observed_from,
                "observedUntil": observed_until, "epoch": epoch,
                **({"fixedPlace": True} if self.fixed_place else {})}


def fixed_places(guild):
    """Host fixed meeting places {eventId: channelId} for this guild (bounded).

    Only places whose voice or stage channel still exists are sent, so Event
    Manager 0.1.15+ can count presence there instead of a temporary voice.
    """
    from services import event_voice_place
    prefix = event_voice_place.key(guild.id, "")
    with db.connect() as conn:
        rows = conn.execute("SELECT key,value FROM settings WHERE key >= ? AND key < ? ORDER BY key LIMIT 200",
                            (prefix, prefix + "\uffff")).fetchall()
    places = {}
    for key, value in rows:
        event_id = key[len(prefix):]
        if (key.startswith(prefix) and EVENT_ID.fullmatch(event_id) and isinstance(value, str)
                and value.isdecimal() and 0 < int(value) < 2**64
                and isinstance(guild.get_channel(int(value)), (discord.VoiceChannel, discord.StageChannel))):
            places[event_id] = value
    return places


def confirmed_humans(guild, authority):
    """Allowed non-bot members currently connected to the exact channel."""
    channel = guild.get_channel(authority.channel_id)
    if (not isinstance(channel, (discord.VoiceChannel, discord.StageChannel))
            or channel.guild.id != guild.id):
        return frozenset()
    humans = set()
    for member in channel.members:
        if (member.id in authority.members and member.bot is False
                and getattr(getattr(member.voice, "channel", None), "id", None) == channel.id):
            humans.add(member.id)
    return frozenset(humans)


class PresenceSampler:
    """Process-local pairs of gateway observations, never durable state.

    A member earns a segment only when two consecutive samples (<= 65 s apart,
    wall and monotonic clocks agreeing) see them in the same channel of the
    same unchanged occurrence authority without an observed move between.
    A restart, reconnect, gap or authority change starts a new pair.
    """

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._last = {}

    def clear(self, guild_id=None):
        if guild_id is None:
            self._last.clear()
        else:
            for key in [key for key in self._last if key[0] == guild_id]:
                self._last.pop(key, None)

    def voice_transition(self, member, before, after):
        if getattr(before.channel, "id", None) == getattr(after.channel, "id", None):
            return
        for key, (authority, wall, mono, members) in tuple(self._last.items()):
            if key[0] == member.guild.id and member.id in members:
                self._last[key] = (authority, wall, mono, members - {member.id})

    def sample(self, guild, authorities, *, now):
        previous = {key: value for key, value in self._last.items() if key[0] == guild.id}
        self.clear(guild.id)
        mono = self.clock()
        if not isinstance(mono, (int, float)) or not math.isfinite(mono) or guild.unavailable:
            return ()
        segments = []
        seen = set()
        for authority in authorities:
            if authority.channel_id in seen or not authority.start_at <= now <= authority.end_at:
                continue
            seen.add(authority.channel_id)
            humans = confirmed_humans(guild, authority)
            key = (guild.id, authority.channel_id)
            if humans:
                self._last[key] = (authority, now, mono, humans)
            old = previous.get(key)
            if old is None or old[0] != authority:
                continue
            elapsed, mono_elapsed = now - old[1], mono - old[2]
            if (not 0 < elapsed <= MAX_SAMPLE_GAP_SECONDS
                    or not 0 < mono_elapsed <= MAX_SAMPLE_GAP_SECONDS
                    or abs(elapsed - mono_elapsed) > 2):
                continue
            seconds = min(elapsed, math.floor(mono_elapsed), MAX_SEGMENT_SECONDS)
            for member_id in sorted(humans & old[3]):
                segments.append((authority, member_id, now - seconds, now))
        return tuple(segments)


# ---------------------------------------------------------------- delivery

def member_id(raw):
    if (not isinstance(raw, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", raw)
            or int(raw) >= 2**64):
        raise ValueError("Invalid appreciation member identity.")
    return int(raw)


def parse_evidence(raw, guild_id, *, epoch, now):
    if not isinstance(raw, Mapping) or set(raw) != FIELDS:
        raise ValueError("Invalid appreciation receipt.")
    if type(raw["guildId"]) is not int or raw["guildId"] != guild_id:
        raise PermissionError("Appreciation belongs to another guild.")
    occurrence = raw["occurrenceId"]
    if not isinstance(occurrence, str) or not OCCURRENCE.fullmatch(occurrence):
        raise ValueError("Invalid occurrence.")
    start = int(occurrence.rsplit(":", 1)[1])
    accepted = raw["acceptedAt"]
    if (type(raw["epoch"]) is not int or raw["epoch"] != epoch or type(accepted) is not int
            or not 0 < epoch <= start <= accepted <= min(now + 60, 4_102_444_800)):
        raise ValueError("Invalid appreciation acceptance or epoch.")
    giver, recipient = member_id(raw["giverId"]), member_id(raw["recipientId"])
    expected = sha256(f"{guild_id}:{occurrence}:{giver}:{recipient}".encode()).hexdigest()
    if giver == recipient or raw["receiptId"] != expected:
        raise ValueError("Invalid appreciation identity.")
    return dict(raw)


def terminal_result(result, evidence):
    """Only acknowledge a matching, internally consistent terminal result."""
    if (not isinstance(result, Mapping) or result.get("receiptId") != evidence["receiptId"]
            or type(result.get("memberId")) is not int
            or result["memberId"] != int(evidence["giverId"])
            or type(result.get("awardedXp")) is not int):
        return None
    amount, reason = result["awardedXp"], result.get("reason")
    if reason == "awarded" and 0 < amount <= 1_000_000:
        return reason
    if reason in ("capped", "recorded") and amount == 0:
        return reason
    if reason == "duplicate" and amount == 0:
        original = result.get("originalAwardedXp")
        if type(original) is int and 0 <= original <= 1_000_000:
            return reason
    return None


async def deliver_page(bot, guild, *, epoch, after="", now=None, limit=5):
    """Forward committed receipts unchanged; ack only verified terminal results."""
    now = int(time.time()) if now is None else now
    if not isinstance(after, str) or (after and not HEX.fullmatch(after)):
        after = ""
    response = await _call(bot, guild.id, EVENT_SKILL, em("pending"),
                           {"after": after, "limit": limit, "epoch": epoch})
    if not isinstance(response, Mapping):
        raise ValueError("Invalid appreciation pending page.")
    rows, cursor = response.get("receipts"), response.get("nextCursor")
    if (not isinstance(rows, (tuple, list)) or len(rows) > limit
            or (cursor is not None and (not isinstance(cursor, str)
                or not HEX.fullmatch(cursor) or cursor <= after))):
        raise ValueError("Invalid appreciation pending page.")
    for raw in rows:
        try:
            row = parse_evidence(raw, guild.id, epoch=epoch, now=now)
            result = await _call(bot, guild.id, XP_SKILL, AWARD, row)
            terminal = terminal_result(result, row)
            if terminal is None:
                continue
            ack = await _call(bot, guild.id, EVENT_SKILL, em("ack"),
                              {"receiptId": row["receiptId"], "epoch": epoch, "terminal": terminal})
            if (not isinstance(ack, Mapping) or ack.get("receiptId") != row["receiptId"]
                    or ack.get("acknowledged") is not True):
                raise ValueError("Appreciation acknowledgement not verified.")
            await notify_unlocks(bot, guild, result.get("unlockedAchievements") or ())
        except Exception as exc:
            log.warning("Appreciation delivery retained guild=%s error=%s", guild.id, type(exc).__name__)
    return cursor or ""


async def notify_unlocks(bot, guild, unlocked):
    """Private DM for newly unlocked achievements; failures never block."""
    for item in unlocked[:10]:
        try:
            member = guild.get_member(int(item["memberId"]))
            if member is None or member.bot:
                continue
            await member.send(f"{item.get('emoji') or '🏆'} Achievement unlocked in **{guild.name}**: "
                              f"**{item['name']}**. See it under My Progress → My Achievements.")
        except Exception as exc:  # For example closed DMs, or DMs refused in two-server mode.
            log.info("Achievement DM skipped guild=%s error=%s", guild.id, type(exc).__name__)


# ---------------------------------------------------------------- entry

ENTRY_TEXT = ("🙏 **Say Thanks**\nPlayed together for an hour? Thank the people who made this "
              "session great. The button works once you have spent 60 minutes in this voice "
              "channel during the session, until 2 hours after it ends.")
CHAT_ENTRY_TEXT = ("🙏 **Say Thanks**\nPlayed together for an hour? Thank the people who made this "
                   "session great. The button works once you have spent 60 minutes in the event's "
                   "voice channel during the session, until 2 hours after it ends.")


def entry_event_key(guild_id, message_id):
    return f"appreciation_entry_event:{int(guild_id)}:{int(message_id)}"


def entry_event(guild_id, message_id):
    """Event of a Say Thanks entry posted in a fixed place or an event chat."""
    tenants.require_guild(guild_id)
    value = db.get_setting(entry_event_key(guild_id, message_id))
    return value if isinstance(value, str) and EVENT_ID.fullmatch(value) else None


def event_chat(guild, event_id):
    """The Event Manager's current private text chat of this event, if any."""
    import json
    with db.connect() as conn:
        row = conn.execute("SELECT state_json FROM skill_managed_resources WHERE guild_id=? AND skill_id=? "
                           "AND kind='text' AND resource_key=?", (guild.id, EVENT_SKILL, "event:" + event_id)).fetchone()
    try:
        state = json.loads(row[0]) if row else None
        channel_id = int(state["channelId"]) if isinstance(state, dict) else None
    except (KeyError, TypeError, ValueError):
        return None
    if channel_id is None or any(state.get(flag) for flag in ("creating", "retiring", "retired")):
        return None
    channel = guild.get_channel(channel_id)
    return channel if isinstance(channel, discord.TextChannel) else None


async def _post_entry(guild, channel, key, text, event_id=None):
    if db.get_setting(key) or channel is None or guild.me is None:
        return False
    rights = channel.permissions_for(guild.me)
    if not (rights.view_channel and rights.send_messages):
        return False
    from cogs.progression_appreciation import SayThanksEntry
    message = await channel.send(text, view=SayThanksEntry(), allowed_mentions=discord.AllowedMentions.none())
    if event_id is not None:
        db.set_setting(entry_event_key(guild.id, message.id), event_id)
    db.set_setting(key, str(message.id))
    return True


async def ensure_entry(bot, guild, authority):
    """Say Thanks entry in the event voice chat and in the event chat.

    A temporary event voice gets one message for its lifetime. A fixed place
    (e.g. a lounge) and the event chat outlive sessions, so they get one
    message per session; the message id names the event there.
    """
    posted = False
    voice = guild.get_channel(authority.channel_id)
    if authority.fixed_place:
        if isinstance(voice, (discord.VoiceChannel, discord.StageChannel)):
            posted = await _post_entry(guild, voice, f"{entry_key(guild.id, voice.id)}:{authority.start_at}",
                                       ENTRY_TEXT, authority.event_id)
    elif isinstance(voice, discord.VoiceChannel):
        posted = await _post_entry(guild, voice, entry_key(guild.id, voice.id), ENTRY_TEXT)
    chat = event_chat(guild, authority.event_id)
    if chat is not None:
        posted = await _post_entry(guild, chat, f"{entry_key(guild.id, chat.id)}:{authority.start_at}",
                                   CHAT_ENTRY_TEXT, authority.event_id) or posted
    return posted


async def cycle(bot, guild, sampler, cursors, *, now=None, event_voice=None):
    """One bounded pass inside the existing minute loop.

    ``event_voice`` (an EventVoiceTracker) turns the same confirmed presence into
    XP for time in the event voice.
    """
    now = int(time.time()) if now is None else now
    epoch = await ready(bot, guild.id, now=now)
    if epoch is None:
        sampler.clear(guild.id)
        if event_voice is not None:
            event_voice.clear(guild.id)
        return
    places = fixed_places(guild) if places_supported(bot) else {}
    response = await _call(bot, guild.id, EVENT_SKILL, em("authorities"),
                           {"epoch": epoch, **({"places": places} if places else {})})
    authorities = []
    for raw in (response or {}).get("occurrences", ())[:200]:
        try:
            authorities.append(Authority.parse(raw))
        except ValueError:
            continue
    segments = []
    for authority, member, start, end in sampler.sample(guild, tuple(authorities), now=now):
        try:
            stored = await _call(bot, guild.id, EVENT_SKILL, em("presence"), authority.payload(member, start, end, epoch))
            segments.append((authority, member, start, end, int((stored or {}).get("seconds", 0))))
        except Exception as exc:
            log.debug("Say Thanks presence skipped guild=%s error=%s", guild.id, type(exc).__name__)
    if event_voice is not None:
        from services import progression_event_voice
        try:
            await progression_event_voice.cycle(bot, guild, event_voice, segments, now=now)
        except Exception as exc:
            log.warning("Event voice XP skipped guild=%s error=%s", guild.id, type(exc).__name__)
    for authority in authorities:
        try:
            await ensure_entry(bot, guild, authority)
        except Exception as exc:
            log.warning("Say Thanks entry unavailable guild=%s error=%s", guild.id, type(exc).__name__)
    cursors[guild.id] = await deliver_page(bot, guild, epoch=epoch, after=cursors.get(guild.id, ""), now=now)


# ---------------------------------------------------------------- member UI

async def candidates(bot, guild, event_id, giver_id):
    epoch = await ready(bot, guild.id)
    if epoch is None:
        raise ValueError("Say Thanks is not enabled on this server.")
    result = await _call(bot, guild.id, EVENT_SKILL, em("candidates"),
                         {"eventId": event_id, "giverId": str(giver_id), "epoch": epoch})
    return epoch, result


async def accept(bot, guild, event_id, start_at, giver_id, recipient_ids):
    epoch = await ready(bot, guild.id)
    if epoch is None:
        raise ValueError("Say Thanks is not enabled on this server.")
    giver = await guild.fetch_member(giver_id)
    if giver.bot or giver.id != giver_id:
        raise PermissionError("Use Say Thanks as a current server member.")
    humans = [str(giver_id)]
    for raw in recipient_ids:
        member = guild.get_member(int(raw))
        if member is not None and member.bot is False:
            humans.append(str(member.id))
    return await _call(bot, guild.id, EVENT_SKILL, em("accept"), {
        "eventId": event_id, "startAt": start_at, "giverId": str(giver_id),
        "recipientIds": [str(r) for r in recipient_ids], "epoch": epoch, "verifiedHumans": humans})


STATUS = "progression.member-status.v1"
METRICS = {"given": "thanksGiven", "received": "thanksReceived",
           "distinctRecipients": "thanksDistinctRecipients", "distinctGivers": "thanksDistinctGivers"}


async def member_stats(bot, guild_id, member):
    """Event Manager knows event thanks at once; Progression also counts thanks
    from member cards. The higher number of each is the complete one."""
    if not await running(bot, guild_id):
        return None
    try:
        stats = await _call(bot, guild_id, EVENT_SKILL, em("stats"), {"memberId": str(member)})
        status = await _call(bot, guild_id, XP_SKILL, STATUS, {"memberId": str(member)})
        return {key: max(stats[key], int(status["metrics"].get(metric, 0))) for key, metric in METRICS.items()}
    except Exception:
        return None
