"""Trusted, durable Discord resource adapter. Portable Skills receive no client.

Only explicitly retired native Event Manager areas may be deleted. Ambiguous or uncertain remote effects
fail closed. Deployment-owned policy selects the only allowed parent category.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import logging
import re
import secrets
import time

import discord
from services import channel_inventory, event_chat_topic, event_voice_access

from database import db, tenants
from skill_runtime.contracts.errors import CapabilityUnavailableError, InvalidHostOperationError, TransientHostError
from .skill_host import _valid_identity

MEMBER_OVERWRITE = 1  # Discord's overwrite type for a member
UNKNOWN_OVERWRITE = 10009


def event_channel_identity(channel, *, guild_id, message_id=None, control_id=None):
    """Resolve only the stored channel, guild and ownership marker."""
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild_id:
        return None
    with db.connect() as conn:
        rows = conn.execute("SELECT resource_key,state_json FROM skill_managed_resources WHERE guild_id=? "
            "AND skill_id='event-manager' AND kind='text' AND json_extract(state_json,'$.channelId')=?",
            (guild_id, channel.id)).fetchall()
    if len(rows) != 1:
        return None
    key, raw = rows[0]
    state = json.loads(raw)
    if not key.startswith("event:") or not event_chat_topic.owned(channel.topic, state.get("marker")):
        return None
    if message_id is not None and state.get("messageId") != message_id:
        return None
    if control_id is not None and control_id not in tuple(event_card_id(state["marker"], action)
            for action in ("manage", "voice", "invitation")):
        return None
    return key.removeprefix("event:")


def event_card_id(marker, action="manage"):
    if action not in ("manage", "voice", "invitation"):
        raise ValueError("Invalid event card action.")
    return "gamerhq:event:" + action + ":" + hashlib.sha256(marker.encode()).hexdigest()[:32]


def event_card_controls(marker, *, voice_join=False, invitations=False):
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="Manage", custom_id=event_card_id(marker)))
    if voice_join:
        view.add_item(discord.ui.Button(label="Join Event Voice", style=discord.ButtonStyle.success,
                                       custom_id=event_card_id(marker, "voice")))
    if invitations:
        view.add_item(discord.ui.Button(label="Review Invitation", custom_id=event_card_id(marker, "invitation")))
    return view


def event_reminder_identity(channel, message, *, guild_id, event_id, voice=False):
    """Only the currently reconciled native private event card is a destination."""
    tenants.require_guild(guild_id)
    if (not isinstance(channel, discord.TextChannel) or channel.guild.id != guild_id
            or getattr(getattr(message, "channel", None), "id", None) != channel.id
            or getattr(getattr(message, "guild", None), "id", None) != guild_id
            or channel.guild.me is None or message.author.id != channel.guild.me.id):
        return False
    with db.connect() as conn:
        rows = conn.execute("SELECT skill_id,resource_key,state_json FROM skill_managed_resources WHERE guild_id=? "
            "AND kind='text' AND json_extract(state_json,'$.channelId')=?", (guild_id, channel.id)).fetchall()
    if len(rows) != 1 or rows[0][0] != "event-manager" or rows[0][1] != "event:" + event_id:
        return False
    try:
        state = json.loads(rows[0][2])
        policy = json.loads(db.get_setting(f"skill_resources:{guild_id}:event-manager") or "{}")
        if (channel.category_id != int(policy["categoryId"]) or not event_chat_topic.owned(channel.topic, state.get("marker"))
                or state.get("messageId") != message.id or any(state.get(flag) for flag in
                ("creating", "retiring", "retired", "messagePending", "synchronizationPending", "retainLegacy"))):
            return False
        buttons = {getattr(component, "custom_id", None) for row in message.components for component in row.children}
        return (channel.overwrites_for(channel.guild.default_role).view_channel is False
                and event_card_id(state["marker"]) in buttons
                and (not voice or event_card_id(state["marker"], "voice") in buttons))
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def event_invitation_identity(channel, member, *, guild_id, event_id):
    """Check current reconciled text ownership and effective recipient ACL."""
    tenants.require_guild(guild_id)
    if (not isinstance(channel, discord.TextChannel) or channel.guild.id != guild_id
            or member.guild.id != guild_id or member.bot):
        return False
    with db.connect() as conn:
        rows = conn.execute("SELECT skill_id,resource_key,state_json FROM skill_managed_resources WHERE guild_id=? "
            "AND kind='text' AND json_extract(state_json,'$.channelId')=?", (guild_id, channel.id)).fetchall()
    if len(rows) != 1 or rows[0][0] != "event-manager" or rows[0][1] != "event:" + event_id:
        return False
    try:
        state = json.loads(rows[0][2])
        policy = json.loads(db.get_setting(f"skill_resources:{guild_id}:event-manager") or "{}")
        if (channel.category_id != int(policy["categoryId"]) or not event_chat_topic.owned(channel.topic, state.get("marker"))
                or not state.get("messageId") or any(state.get(flag) for flag in
                ("creating", "retiring", "retired", "messagePending", "synchronizationPending", "retainLegacy"))
                or str(member.id) not in state["members"]):
            return False
        overwrite = channel.overwrites_for(member)
        rights = channel.permissions_for(member)
        return (channel.overwrites_for(channel.guild.default_role).view_channel is False
                and overwrite.view_channel is True and overwrite.send_messages is True
                and rights.view_channel is True and rights.send_messages is True
                and rights.read_message_history is True)
    except (KeyError, TypeError, ValueError):
        return False


def event_voice_identity(channel, member, *, guild_id, key):
    """Verify an exact managed resource and the recipient's effective access."""
    tenants.require_guild(guild_id)
    if (not isinstance(channel, discord.VoiceChannel) or channel.guild.id != guild_id
            or member.guild.id != guild_id or member.bot or not isinstance(key, str)
            or not key.startswith("voice:")):
        return False
    with db.connect() as conn:
        rows = conn.execute("SELECT skill_id,resource_key,state_json FROM skill_managed_resources WHERE guild_id=? "
            "AND kind='voice' AND json_extract(state_json,'$.channelId')=?", (guild_id, channel.id)).fetchall()
    if len(rows) != 1 or rows[0][0] != "event-manager" or rows[0][1] != key:
        return False
    try:
        state = json.loads(rows[0][2])
        policy = json.loads(db.get_setting(f"skill_resources:{guild_id}:event-manager") or "{}")
        if (channel.category_id not in event_voice_access.parent_ids(channel.guild, policy)
                or any(state.get(flag) for flag in ("creating", "retiring", "synchronizationPending")) or str(member.id) not in state["members"]):
            return False
        overwrite = channel.overwrites_for(member)
        rights = channel.permissions_for(member)
        return (event_voice_access.closed_to_everyone(channel.overwrites_for(channel.guild.default_role))
                and overwrite.view_channel is True and overwrite.connect is True
                and rights.view_channel is True and rights.connect is True)
    except (KeyError, TypeError, ValueError):
        return False


def event_voice_departure_identity(channel, *, guild_id):
    """Read only one exact native event-scoped room; never infer by name."""
    tenants.require_guild(guild_id)
    if not isinstance(channel, discord.VoiceChannel) or channel.guild.id != guild_id:
        return None
    with db.connect() as conn:
        rows = conn.execute("SELECT skill_id,resource_key,state_json FROM skill_managed_resources WHERE guild_id=? "
            "AND kind='voice' AND json_extract(state_json,'$.channelId')=?", (guild_id, channel.id)).fetchall()
    if len(rows) != 1 or rows[0][0] != "event-manager":
        return None
    match = re.fullmatch(r"voice:([a-zA-Z0-9-]{1,64})", rows[0][1])
    if not match:
        return None
    try:
        state = json.loads(rows[0][2])
        policy = json.loads(db.get_setting(f"skill_resources:{guild_id}:event-manager") or "{}")
        grace = state.get("joinGraceUntil", 0)
        if (state.get("channelId") != channel.id or not state.get("marker")
                or state.get("reserved") is not True or type(grace) is not int
                or channel.category_id not in event_voice_access.parent_ids(channel.guild, policy)
                or any(state.get(flag) for flag in ("creating", "retiring", "synchronizationPending", "retainLegacy"))):
            return None
        return match[1], grace
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def has_publication_marker(message, marker):
    return (any(getattr(embed.footer, "text", None) == marker for embed in message.embeds) or
            any(getattr(button, "custom_id", None) == event_card_id(marker)
                for row in getattr(message, "components", ()) for button in row.children))


def review_template_event_binding(guild, actor_id, category_id, member):
    """Review a missing policy only, against the fresh Core inventory.

    The caller must have selected the category in the normal owner template
    preview. A subsequent confirmed apply requires the persisted exact mapping.
    """
    tenants.require_guild(guild.id)
    if actor_id != guild.owner_id:
        raise PermissionError("Only the server owner can bind Event Manager.")
    key = f"skill_resources:{guild.id}:event-manager"
    mapping = f"managed_category:{guild.id}:events"
    with db.connect() as conn:
        state = conn.execute("SELECT installed FROM skill_guild_state WHERE guild_id=? AND skill_id='event-manager'",
                             (guild.id,)).fetchone()
        if not state or not state[0]:
            return None
        raw = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        if raw is not None:
            return None  # Existing policies are never replaced by template setup.
        if conn.execute("SELECT 1 FROM settings WHERE key LIKE ? AND key<>? AND value=?",
                        (f"managed_category:{guild.id}:%", mapping, str(category_id))).fetchone():
            raise ValueError("Competing category mapping.")
    mapped = db.get_setting(mapping)
    if mapped is not None and mapped != str(category_id):
        raise ValueError("Core EVENTS mapping changed.")
    from services.shared_event_category import configured_parents, owned_ids
    if category_id in configured_parents(guild) or category_id in owned_ids(guild):
        raise ValueError("Category already has another Skill owner.")
    parent = guild.get_channel(category_id)
    if not isinstance(parent, discord.CategoryChannel) or parent.guild.id != guild.id or member is None:
        raise ValueError("Event category or Host identity is unavailable.")
    from services.discord_permissions import missing, snapshot_permissions
    everyone = guild.get_role(guild.id)
    if everyone is None:
        raise ValueError("Default role unavailable.")
    public = snapshot_permissions(guild, parent, everyone)
    host = snapshot_permissions(guild, parent, member)
    if missing(public, ("view_channel", "read_message_history")) or missing(
            host, ("view_channel", "manage_channels", "manage_roles",
                   "send_messages", "read_message_history", "embed_links")):
        raise ValueError("Event category permissions need review.")
    return {"categoryId": category_id, "permissions": [public.value, host.value]}


def apply_template_event_binding(guild, actor_id, reviewed, member):
    """Bind the already-confirmed Core category, never grant public discovery."""
    if review_template_event_binding(guild, actor_id, reviewed["categoryId"], member) != reviewed:
        raise ValueError("Event category binding changed; reopen setup.")
    category_id = reviewed["categoryId"]
    key = f"skill_resources:{guild.id}:event-manager"
    mapping = f"managed_category:{guild.id}:events"
    policy = json.dumps({"categoryId": category_id, "allowPublic": False, "maxResources": 100}, sort_keys=True)
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        stored = conn.execute("SELECT value FROM settings WHERE key=?", (mapping,)).fetchone()
        if not stored or stored[0] != str(category_id):
            raise ValueError("Core EVENTS mapping is not confirmed.")
        # Recheck ownership under the same write transaction, without opening a
        # second connection or altering existing policy.
        installed = conn.execute("SELECT installed FROM skill_guild_state WHERE guild_id=? AND skill_id='event-manager'",
                                 (guild.id,)).fetchone()
        if not installed or not installed[0]:
            raise ValueError("Event Manager installation changed.")
        if conn.execute("SELECT 1 FROM settings WHERE key LIKE ? AND key<>? AND value=?",
                        (f"managed_category:{guild.id}:%", mapping, str(category_id))).fetchone():
            raise ValueError("Competing category mapping.")
        for row in conn.execute("SELECT value FROM settings WHERE key LIKE ?", (f"skill_resources:{guild.id}:%",)):
            existing = json.loads(row[0])
            if any(str(existing.get(slot)) == str(category_id) for slot in ("categoryId", "voiceCategoryId")):
                raise ValueError("Competing Skill category binding.")
        if conn.execute("SELECT 1 FROM skill_managed_resources WHERE guild_id=? AND "
                        "CAST(json_extract(state_json,'$.channelId') AS TEXT)=?", (guild.id, str(category_id))).fetchone():
            raise ValueError("Skill-owned category conflict.")
        if not conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)", (key, policy)).rowcount:
            raise ValueError("Existing Event Manager policy changed.")
    return True


def review_event_public_areas(guild, actor_id):
    """Review only the current, already bound Event Manager text category."""
    tenants.require_guild(guild.id)
    if actor_id != guild.owner_id:
        raise PermissionError("Only the server owner can authorize public event areas.")
    key = f"skill_resources:{guild.id}:event-manager"
    raw = db.get_setting(key)
    mapped = db.get_setting(f"managed_category:{guild.id}:events")
    try:
        policy = json.loads(raw) if raw else {}
        if not isinstance(policy, dict) or type(policy.get("allowPublic", False)) is not bool:
            raise ValueError()
        category_id = int(policy["categoryId"])
        if category_id <= 0 or not mapped or int(mapped) != category_id:
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        raise ValueError("Event Manager category binding needs Host review.") from None
    parent = guild.get_channel(category_id)
    if not isinstance(parent, discord.CategoryChannel) or parent.guild.id != guild.id:
        raise ValueError("Event Manager category binding needs Host review.")
    if not guild.me:
        raise ValueError("Host bot membership could not be verified.")
    from services.discord_permissions import missing, permission_names
    absent = missing(parent.permissions_for(guild.me),
                     ("view_channel", "manage_channels", "manage_roles",
                      "send_messages", "read_message_history", "embed_links"))
    if absent:
        raise ValueError("Event category is missing Host permissions: " + permission_names(absent))
    return {"raw": raw, "categoryId": category_id, "allowed": policy.get("allowPublic", False)}


def enable_event_public_areas(guild, actor_id, reviewed):
    """Compare the reviewed policy/binding before writing; never change other Skills."""
    current = review_event_public_areas(guild, actor_id)
    if current != reviewed:
        raise ValueError("Event policy changed. Review it again.")
    if current["allowed"]:
        return False
    policy = json.loads(current["raw"])
    policy["allowPublic"] = True
    key = f"skill_resources:{guild.id}:event-manager"
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        mapping = conn.execute("SELECT value FROM settings WHERE key=?",
                               (f"managed_category:{guild.id}:events",)).fetchone()
        if not mapping or mapping["value"] != str(current["categoryId"]):
            raise ValueError("Event category binding changed. Review it again.")
        result = conn.execute("UPDATE settings SET value=? WHERE key=? AND value=?",
                              (json.dumps(policy, sort_keys=True), key, current["raw"]))
        if result.rowcount != 1:
            raise ValueError("Event policy changed. Review it again.")
    return True


class GamerHQManagedResources:
    def __init__(self, *, guild, skill_id, permissions, policy=None, clock=time.time,
                 voice_on_demand=False, voice_join_authorized=None, voice_observations=None,
                 direct_invites_enabled=False, voice_join_actor=None, voice_departure=None):
        _valid_identity(guild.id, skill_id)
        self.guild, self.skill_id, self.permissions = guild, skill_id, permissions
        self.policy = policy or {}
        self.clock = clock
        self.voice_on_demand = skill_id == "event-manager" and voice_on_demand is True
        self.voice_join_authorized = voice_join_authorized
        self.voice_observations = voice_observations
        self.voice_join_actor = voice_join_actor
        self.voice_departure = voice_departure if self.voice_on_demand else None
        self.direct_invites_enabled = skill_id == "event-manager" and direct_invites_enabled is True

    def _policy(self, *, voice=False):
        tenants.require_guild(self.guild.id)
        self.permissions.require("discord.resources.manage")
        parent = self.guild.get_channel(next(iter(self._voice_parents()), 0) if voice
                                        else int(self.policy.get("categoryId") or 0))
        if not isinstance(parent, discord.CategoryChannel) or parent.guild.id != self.guild.id:
            raise CapabilityUnavailableError("Managed resource category must be configured by the Host.")
        rights = parent.permissions_for(self.guild.me)
        if not rights.manage_channels or not rights.view_channel or (not voice and (not rights.send_messages or not rights.read_message_history)):
            raise CapabilityUnavailableError("Host bot lacks the managed category permissions required by this capability.")
        return parent

    def _voice_parents(self):
        if self.skill_id == event_voice_access.SKILL:
            return event_voice_access.parent_ids(self.guild, self.policy)
        return tuple(int(raw) for raw in (self.policy.get("voiceCategoryId") or self.policy.get("categoryId"),) if raw)

    async def health(self):
        parent = self._policy()
        if self.policy.get("voiceCategoryId"):
            self._policy(voice=True)
        with db.connect() as conn:
            pending = conn.execute("SELECT 1 FROM skill_managed_resources WHERE guild_id=? AND skill_id=? AND "
                "(json_extract(state_json,'$.creating')=1 OR json_extract(state_json,'$.messagePending')=1 OR "
                "json_extract(state_json,'$.synchronizationPending')=1 OR json_extract(state_json,'$.retiring')=1) LIMIT 1",
                (self.guild.id, self.skill_id)).fetchone()
        if pending:
            return {"state": "DEGRADED", "detail": "Managed resource synchronization is pending or requires reconciliation."}
        return {"state": "PASS", "categoryId": str(parent.id)}

    @contextmanager
    def _claim(self, key, kind, *, reserve=True):
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]{0,110}", key):
            raise InvalidHostOperationError("Invalid managed resource key.")
        identity = (self.guild.id, self.skill_id, key)
        token = secrets.token_hex(16)
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM skill_managed_resources WHERE guild_id=? AND skill_id=? AND resource_key=?", identity).fetchone()
            if row and row["kind"] != kind:
                raise InvalidHostOperationError("Managed resource kind cannot change.")
            if row and row["lease_until"] > int(self.clock()):
                raise TransientHostError("Managed resource reconciliation is already in progress.")
            old_state = json.loads(row["state_json"]) if row else None
            # A new event-scoped room must not coexist with an occupied or
            # uncertain old occurrence room, including a lost Skill receipt.
            if self.voice_on_demand and kind == "voice" and reserve and key.startswith("voice:"):
                base = key.split(":", 2)
                if len(base) == 2:
                    prefix = key + ":"
                    siblings = conn.execute(
                        "SELECT state_json, lease_until FROM skill_managed_resources "
                        "WHERE guild_id=? AND skill_id=? AND kind='voice' "
                        "AND substr(resource_key,1,?)=?",
                        (*identity[:2], len(prefix), prefix)).fetchall()
                else:
                    siblings = conn.execute(
                        "SELECT state_json, lease_until FROM skill_managed_resources "
                        "WHERE guild_id=? AND skill_id=? AND kind='voice' AND resource_key=?",
                        (*identity[:2], ":".join(base[:2]))).fetchall()
                for sibling in siblings:
                    existing = json.loads(sibling["state_json"])
                    if (sibling["lease_until"] > int(self.clock()) or existing.get("channelId")
                            or existing.get("creating") or existing.get("retiring")
                            or existing.get("synchronizationPending") or existing.get("retainLegacy")
                            or existing.get("reserved", True)):
                        raise TransientHostError("Previous event voice requires reconciliation before creating another room.")
            if reserve and kind == "text" and old_state and (old_state.get("retired") or old_state.get("retiring")):
                raise InvalidHostOperationError("Retired or retiring event areas cannot be recreated.")
            if reserve and (row is None or (not old_state.get("channelId") and old_state.get("reserved") is False)):
                count = conn.execute("SELECT count(*) FROM skill_managed_resources WHERE guild_id=? AND skill_id=? "
                    "AND (json_extract(state_json,'$.channelId') IS NOT NULL OR coalesce(json_extract(state_json,'$.reserved'),1)=1)", identity[:2]).fetchone()[0]
                if count >= int(self.policy.get("maxResources", 100)):
                    raise InvalidHostOperationError("Managed resource quota reached.")
            state = old_state if row else {"marker": "skill-resource:" + secrets.token_hex(24), "members": {}, "reserved": True}
            if reserve:
                state["reserved"] = True
            elif row is None:
                state["reserved"] = False
            conn.execute("INSERT INTO skill_managed_resources VALUES(?,?,?,?,?,?,?) ON CONFLICT(guild_id,skill_id,resource_key) "
                         "DO UPDATE SET state_json=excluded.state_json,lease_token=excluded.lease_token,lease_until=excluded.lease_until",
                         (*identity, kind, json.dumps(state), token, int(self.clock()) + 120))
        try:
            yield state, lambda: self._save(identity, token, state)
        finally:
            with db.connect() as conn:
                conn.execute("UPDATE skill_managed_resources SET lease_token=NULL,lease_until=0 "
                             "WHERE guild_id=? AND skill_id=? AND resource_key=? AND lease_token=?", (*identity, token))

    def _save(self, identity, token, state):
        state.pop("importBaselineHash", None)
        with db.connect() as conn:
            changed = conn.execute("UPDATE skill_managed_resources SET state_json=? WHERE guild_id=? AND skill_id=? "
                                   "AND resource_key=? AND lease_token=?", (json.dumps(state), *identity, token)).rowcount
            if not changed:
                raise TransientHostError("Managed resource lease expired; reconcile before retrying.")

    async def _members(self, ids):
        if len(ids) > 500 or any(type(value) is not int or value <= 0 for value in ids):
            raise InvalidHostOperationError("Invalid resource membership.")
        members = []
        for member_id in sorted(set(ids)):
            member = self.guild.get_member(member_id)
            if member is None:
                member = await self.guild.fetch_member(member_id)
            if member.guild.id != self.guild.id:
                raise InvalidHostOperationError("Resource members must belong to this guild.")
            members.append(member)
        return members

    async def _revoke(self, channel, member_id, *, view, speak, reason):
        """Give back the two managed fields; every other bit of the member stays.

        ``view``/``speak`` are ``(field, original value)``. A departed member keeps
        their channel overwrite in Discord, so a later rejoin would reopen the
        channel. It is changed by ID: looking the user up is not possible in
        two-server mode, which refuses requests without a server (2026-12-24:
        Staging stayed "degraded" after a player left the server).
        """
        member = self.guild.get_member(int(member_id))
        overwrite = channel.overwrites_for(member or discord.Object(int(member_id)))
        overwrite.update(**dict((view, speak)))
        if member is not None:
            await channel.set_permissions(member, overwrite=overwrite, reason=reason)
            return
        http = self.guild._state.http
        if not overwrite.is_empty():
            allow, deny = overwrite.pair()
            await http.edit_channel_permissions(channel.id, int(member_id), str(allow.value), str(deny.value),
                                                MEMBER_OVERWRITE, reason=reason)
            return
        try:
            await http.delete_channel_permissions(channel.id, int(member_id), reason=reason)
        except discord.NotFound as error:
            if error.code != UNKNOWN_OVERWRITE:
                raise  # only an overwrite that is already gone is done

    async def _channel(self, state, kind, parent, name, members, visibility="private", chat=True, save=None,
                       allow_create=True):
        # Fetch the authoritative channel inventory before creating/recovering.
        channels = await channel_inventory.fetch(self.guild, bound_ids=(parent.id, state.get('channelId')))
        owned = [c for c in channels if c.id == state.get("channelId")]
        if kind == "text":
            marked = [c for c in channels if isinstance(c, discord.TextChannel) and c.topic == state["marker"]]
            if len(marked) > 1 or (owned and marked and marked[0].id != owned[0].id):
                raise InvalidHostOperationError("Ambiguous managed resource ownership; manual reconciliation required.")
            if not owned:
                owned = marked
        if owned:
            channel = owned[0]
            expected = discord.TextChannel if kind == "text" else discord.VoiceChannel
            parents = (parent.id,) if kind == "text" else self._voice_parents()
            if not isinstance(channel, expected) or channel.guild.id != self.guild.id or channel.category_id not in parents:
                raise InvalidHostOperationError("Stored resource ownership or parent changed; manual review required.")
            if (kind == "text" and channel.topic != state["marker"] and not (
                    self.skill_id == "event-manager" and event_chat_topic.owned(channel.topic, state["marker"]))):
                raise InvalidHostOperationError("Stored resource ownership marker changed.")
            return channel
        if state.get("creating"):
            raise TransientHostError("Channel creation outcome is uncertain; Host reconciliation required.")
        if not allow_create:
            raise TransientHostError("Event voice is absent; use Join Event Voice after reconciliation.")
        if kind == "voice" and self.voice_on_demand:
            if state.get("retainLegacy") or state.get("retiring"):
                raise InvalidHostOperationError("Legacy or retiring voice identity requires Host review.")
            # Original ACL snapshots belong to the previous channel only.
            state["members"] = {}
            state.pop("hint", None)
            state.pop("open", None)
        if kind == "text" and self.skill_id == "event-manager" and state.get("channelId"):
            raise InvalidHostOperationError("The previously bound event channel is missing; Host review required.")
        if (channels.total_count >= 500 or
                sum(getattr(c, 'category_id', None) == parent.id for c in channels) >= 50):
            raise InvalidHostOperationError('Managed resource channel capacity reached.')
        overwrites = {self.guild.default_role: discord.PermissionOverwrite(view_channel=visibility == "public", send_messages=chat if visibility == "public" else False)}
        overwrites[self.guild.me] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
        state["creating"] = True
        state["reserved"] = True
        save()
        return await (self.guild.create_text_channel(name, category=parent, topic=state["marker"], overwrites=overwrites,
                      reason="Host-managed Skill resource") if kind == "text" else
                      self.guild.create_voice_channel(name, category=parent, overwrites=overwrites, reason="Host-managed Skill voice"))

    async def ensure_area(self, **kwargs):
        try:
            return await self._ensure_area(**kwargs)
        except Exception as error:
            # 2026-12-23: an event area stayed "synchronizationPending" for
            # days and only the exception type reached the scheduler table.
            # Log the reason (no member content) so the owner can act.
            logging.getLogger(__name__).warning(
                "Managed event area synchronization failed guild=%s skill=%s key=%s error=%s detail=%s",
                self.guild.id, self.skill_id, kwargs.get("key"), type(error).__name__,
                str(error)[:200] + (f" status={error.status} code={error.code}"
                                    if isinstance(error, discord.HTTPException) else ""))
            raise

    async def _ensure_area(self, *, key, name, visibility, member_ids, chat_enabled, overview):
        parent = self._policy()
        if visibility not in ("public", "private") or type(chat_enabled) is not bool:
            raise InvalidHostOperationError("Invalid managed area policy.")
        if visibility == "public" and not self.policy.get("allowPublic", False):
            raise InvalidHostOperationError("Host policy does not permit public Skill areas.")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100 or not isinstance(overview, str) or len(overview) > 4000:
            raise InvalidHostOperationError("Invalid managed area content.")
        if self.skill_id == "event-manager":
            name = re.sub(r"\s+", "-", name.strip().lower())[:100]
        # Public Event Manager discovery lives in the Host-owned Public Events
        # board. Its individual conversation area is always participant-only.
        # Keep allowPublic as the existing discovery authorization; do not
        # change the public-area contract for unrelated Skills.
        area_visibility = "private" if self.skill_id == "event-manager" else visibility
        if self.skill_id == "event-manager" and not chat_enabled and await self._close_missing_area(key, parent):
            return None
        members = await self._members(member_ids)
        with self._claim(key, "text") as (state, save):
            if state.get("retired") or state.get("retiring"):
                raise InvalidHostOperationError("Retired or retiring event areas cannot be recreated.")
            channel = await self._channel(state, "text", parent, name, members, area_visibility, chat_enabled, save)
            state["channelId"] = channel.id
            state.pop("creating", None)
            state["synchronizationPending"] = True
            save()
            overwrite = channel.overwrites_for(self.guild.default_role)
            overwrite.view_channel, overwrite.send_messages = area_visibility == "public", chat_enabled if area_visibility == "public" else False
            await channel.set_permissions(self.guild.default_role, overwrite=overwrite, reason="Host resource visibility policy")
            # Restore only fields previously managed by this adapter. Unrelated
            # role/member overwrites and every other permission bit are retained.
            requested = {str(member.id): member for member in members}
            for member_id, original in list(state["members"].items()):
                if member_id not in requested:
                    await self._revoke(channel, member_id, view=("view_channel", original[0]),
                                       speak=("send_messages", original[1]), reason="Skill membership removed")
                    del state["members"][member_id]
            for member_id, member in requested.items():
                overwrite = channel.overwrites_for(member)
                state["members"].setdefault(member_id, [overwrite.view_channel, overwrite.send_messages])
                save()  # crash recovery retains the original values
                overwrite.view_channel, overwrite.send_messages = True, chat_enabled
                await channel.set_permissions(member, overwrite=overwrite, reason="Skill membership reconciled")
            changes = {"name": name}
            # Only now is the channel ID stored, so the marker is no longer needed to find the channel.
            if (self.skill_id == "event-manager" and channel.topic == state["marker"]
                    and event_chat_topic.NATIVE.fullmatch(state["marker"])):
                changes["topic"] = event_chat_topic.TOPIC
            await channel.edit(**changes, reason="Host-managed resource configuration")
            save()
            message = None
            if state.get("messageId"):
                try:
                    message = await channel.fetch_message(state["messageId"])
                    if message.author.id != self.guild.me.id:
                        raise InvalidHostOperationError("Overview message is not Host-owned.")
                except discord.NotFound:
                    state.pop("messageId", None)
                    state["messagePending"] = False
            if message is None and state.get("messagePending"):
                matches = [m async for m in channel.history(limit=100) if m.author.id == self.guild.me.id and
                           has_publication_marker(m, state["marker"])]
                if len(matches) != 1:
                    raise TransientHostError("Overview publication outcome is uncertain; manual reconciliation required.")
                message = matches[0]
            embed = discord.Embed(description=overview)
            view = (event_card_controls(state["marker"], voice_join=self.voice_on_demand and chat_enabled,
                invitations=self.direct_invites_enabled and chat_enabled) if self.skill_id == "event-manager" else None)
            if view is None:
                embed.set_footer(text=state["marker"])
            if message is None:
                state["messagePending"] = True
                save()
                message = await channel.send(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
            else:
                await message.edit(content=None, embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
            state["messageId"], state["messagePending"] = message.id, False
            state["synchronizationPending"] = False
            save()
            return {"channelId": str(channel.id), "messageId": str(message.id), "resourceKey": key}

    async def _close_missing_area(self, key, parent):
        """Close a chat-disabled event area whose bound channel no longer exists.

        Event Manager keeps refreshing the retained area of a deleted (or chat-off)
        event, including imported events that Clean Up Event does not accept. When
        that channel was removed in Discord, recreating it would be wrong and the
        refresh failed forever (2026-12-23: Production event:series-1). Only a
        verified absence (authoritative inventory, no channel with the marker) is
        closed; nothing is created or deleted in Discord.
        """
        with db.connect() as conn:
            row = conn.execute("SELECT state_json FROM skill_managed_resources WHERE guild_id=? AND skill_id=? "
                               "AND resource_key=? AND kind='text'", (self.guild.id, self.skill_id, key)).fetchone()
        current = json.loads(row["state_json"]) if row else {}
        if not (current.get("retired") or current.get("channelId")):
            return False
        with self._claim(key, "text", reserve=False) as (state, save):
            if state.get("retired"):
                return True
            if not state.get("channelId") or state.get("creating") or state.get("retiring"):
                return False
            channels = await channel_inventory.fetch(self.guild, bound_ids=(parent.id, state["channelId"]))
            if any(c.id == state["channelId"] or (isinstance(c, discord.TextChannel) and c.topic == state["marker"])
                   for c in channels):
                return False
            for field in ("channelId", "messageId", "synchronizationPending", "messagePending"):
                state.pop(field, None)
            state.update(retired=True, reserved=False, members={})
            save()
        logging.getLogger(__name__).warning("Closed event area whose channel no longer exists guild=%s skill=%s key=%s",
                    self.guild.id, self.skill_id, key)
        return True

    async def retire_area(self, *, key):
        """Retire only this Skill's native, identity-bound event area."""
        parent = self._policy()
        if self.skill_id != "event-manager" or not isinstance(key, str) or not key.startswith("event:"):
            raise InvalidHostOperationError("Automatic text retirement is limited to managed Event Manager areas.")
        with self._claim(key, "text", reserve=False) as (state, save):
            if state.get("retired"):
                return True
            if state.get("creating") or state.get("messagePending"):
                raise TransientHostError("Event area creation or publication requires reconciliation before retirement.")
            marker = state["marker"]
            if state.get("retainLegacy") or not re.fullmatch(r"skill-resource:[0-9a-f]{48}", marker):
                raise InvalidHostOperationError("Imported or unverified event areas require separate owner review.")
            channels = await channel_inventory.fetch(self.guild, bound_ids=(parent.id, state.get('channelId')))
            marked = [c for c in channels if isinstance(c, discord.TextChannel) and c.topic == marker]
            channel = next((c for c in channels if c.id == state.get("channelId")), None)
            if len(marked) > 1 or (marked and (channel is None or marked[0].id != channel.id)):
                raise InvalidHostOperationError("Ambiguous event area ownership; manual review required.")
            if channel is not None:
                if (not isinstance(channel, discord.TextChannel) or channel.guild.id != self.guild.id
                        or channel.category_id != parent.id or not event_chat_topic.owned(channel.topic, marker)):
                    raise InvalidHostOperationError("Event area ownership or parent changed; manual review required.")
                state["retiring"] = True
                save()
                await channel.delete(reason="Retire empty or expired Host-owned Event Manager area")
            for field in ("channelId", "messageId", "retiring", "synchronizationPending", "messagePending"):
                state.pop(field, None)
            state.update(retired=True, reserved=False, members={})
            save()
            return True

    async def ensure_voice(self, *, key, name, member_ids):
        parent = self._policy(voice=True)
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
            raise InvalidHostOperationError("Invalid voice name.")
        members = await self._members(member_ids)
        explicit_join = (self.voice_on_demand and callable(self.voice_join_authorized)
                         and self.voice_join_authorized() is True)
        with self._claim(key, "voice", reserve=not self.voice_on_demand or explicit_join) as (state, save):
            if self.voice_on_demand and (state.get("retiring") or state.get("creating")):
                raise TransientHostError("Event voice outcome requires Host reconciliation.")
            channel = await self._channel(state, "voice", parent, name, members, save=save,
                                          allow_create=not self.voice_on_demand or explicit_join)
            previous_grace = state.get("joinGraceUntil", 0)
            if self.voice_on_demand and explicit_join:
                # A refreshed connection grace also covers response loss before
                # the Skill can persist its own grace and return a channel link.
                state["joinGraceUntil"] = int(self.clock()) + 120
                if self.voice_observations is not None:
                    self.voice_observations.invalidate(self.guild.id, channel.id)
            state["channelId"] = channel.id
            state.pop("creating", None)
            state["synchronizationPending"] = True
            save()
            requested = {str(member.id): member for member in members}
            for member_id, original in list(state["members"].items()):
                if member_id not in requested:
                    await self._revoke(channel, member_id, view=("view_channel", original[0]),
                                       speak=("connect", original[1]), reason="Voice participant removed")
                    del state["members"][member_id]
            shared = self.voice_on_demand and not state.get("retainLegacy")
            public = shared and event_voice_access.is_public(self.guild.id, key)
            if public:
                state["open"] = True
                save()  # remembered first, so an interrupted change is still undone later
                await event_voice_access.show_locked(self.guild, channel)
            elif shared and state.get("open"):
                await event_voice_access.hide(self.guild, channel)
                state.pop("open")
                save()
            for member_id, member in requested.items():
                overwrite = channel.overwrites_for(member)
                state["members"].setdefault(member_id, [overwrite.view_channel, overwrite.connect])
                save()
                overwrite.view_channel, overwrite.connect = True, True
                await channel.set_permissions(member, overwrite=overwrite, reason="Voice participants reconciled")
            if self.voice_on_demand and not state.get("retainLegacy") and channel.name != name:
                await channel.edit(name=name, reason="Managed event voice name")
            if public:
                await event_voice_access.show_hint(self.guild, channel, state)
            state["synchronizationPending"] = False
            save()
            if explicit_join and self.voice_observations is not None:
                self.voice_observations.join_requested(self.guild, channel,
                    actor_id=self.voice_join_actor, previous_grace=previous_grace,
                    grace_until=state["joinGraceUntil"], now=int(self.clock()))
            return {"channelId": str(channel.id), "resourceKey": key}

    async def retire_voice(self, *, key):
        parent = self._policy(voice=True)
        with self._claim(key, "voice", reserve=False) as (state, save):
            departure = self.voice_departure
            if departure is not None and (key != "voice:" + departure[0] or state.get("channelId") != departure[1]):
                return False
            channel = next((channel for channel in await channel_inventory.fetch(self.guild, bound_ids=(parent.id, state.get('channelId'))) if channel.id == state.get("channelId")), None)
            if channel is None:
                if departure is not None:
                    return False  # Missing/uncertain identity is scheduler recovery, not fast deletion.
                if self.voice_on_demand and (state.get("creating") or state.get("retainLegacy")):
                    return False
                if self.voice_on_demand:
                    if self.voice_observations is not None:
                        self.voice_observations.forget(self.guild.id, state.get("channelId"))
                    state["members"] = {}
                    state.pop("joinGraceUntil", None)
                state.pop("channelId", None)
                state.pop("retiring", None)
                state["reserved"] = False
                save()
                return True
            if (not isinstance(channel, discord.VoiceChannel) or channel.guild.id != self.guild.id
                    or channel.category_id not in self._voice_parents()):
                raise InvalidHostOperationError("Voice resource ownership changed.")
            if state.get("retainLegacy"):
                # Existing customer channels need separately approved cleanup.
                return False
            if channel.members:
                if self.voice_on_demand and self.voice_observations is not None:
                    self.voice_observations.invalidate(self.guild.id, channel.id)
                return False
            def safe_to_retire():
                observer = self.voice_observations
                if observer is None:
                    return False
                grace = state.get("joinGraceUntil", 0)
                if departure is not None:
                    return observer.departure_ready(self.guild, channel, grace_until=grace, now=self.clock())
                return self.clock() >= grace and observer.eligible(self.guild, channel)

            if departure is not None and event_voice_departure_identity(
                    channel, guild_id=self.guild.id) != (departure[0], state.get("joinGraceUntil", 0)):
                return False
            if self.voice_on_demand:
                if (state.get("creating") or state.get("synchronizationPending") or not safe_to_retire()):
                    return False
            state["retiring"] = True
            save()
            # No await between the final gateway-state check and the request.
            # Discord offers no atomic conditional deletion; live race testing
            # remains required. Failed/uncertain requests preserve ownership.
            if self.voice_on_demand and not safe_to_retire():
                state.pop("retiring", None)
                save()
                return False
            await channel.delete(reason="Owned empty temporary Skill voice session completed")
            if self.voice_on_demand:
                self.voice_observations.forget(self.guild.id, channel.id)
                state["members"] = {}
                state.pop("joinGraceUntil", None)
            state.pop("channelId", None)
            state.pop("retiring", None)
            state["reserved"] = False
            save()
            return True
