"""Reviewed, guild-bound content batches over the existing managed editor."""
import copy
import json

import discord

from services import managed_message_service as managed
from services.server_service import ServerMessageError

MAX_BYTES = 160_000
MAX_ROWS = 25


def encode(value):
    return json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")


async def export(guild, actor):
    managed.require_admin(guild, actor)
    states = await managed.available(guild)
    managed.require_admin(guild, actor)
    if len(states) > MAX_ROWS:
        raise ServerMessageError("Too many editable boards for a single export. Review the board limit.")
    return {"schema": 1, "guild": str(guild.id), "updates": [
        {"key": s["key"], "snapshot": managed.digest(s), "content": s["content"]}
        for s in states
    ]}


def parse(raw, guild):
    if len(raw) > MAX_BYTES:
        raise ServerMessageError("Content update file is too large.")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        if (type(data) is not dict or set(data) != {"schema", "guild", "updates"}
                or type(data["schema"]) is not int or data["schema"] != 1
                or data["guild"] != str(guild.id) or type(data["updates"]) is not list
                or not 1 <= len(data["updates"]) <= MAX_ROWS):
            raise ValueError("Invalid manifest")
        seen = set()
        for row in data["updates"]:
            if (type(row) is not dict or set(row) != {"key", "snapshot", "content"}
                    or not isinstance(row["key"], str) or not 1 <= len(row["key"]) <= 200
                    or row["key"] in seen or not isinstance(row["snapshot"], str)
                    or len(row["snapshot"]) != 64
                    or any(c not in "0123456789abcdef" for c in row["snapshot"])
                    or not isinstance(row["content"], str) or not row["content"].strip()
                    or len(row["content"].encode("utf-16-le")) // 2 > 2000):
                raise ValueError("Invalid row")
            seen.add(row["key"])
        return data["updates"]
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ServerMessageError("Invalid content update file or wrong server. Use this server's fresh export.") from None


async def preview(guild, actor, raw):
    managed.require_admin(guild, actor)
    rows = parse(raw, guild)
    states = {s["key"]: s for s in managed.records(guild)}
    results, drafts = [], []
    for row in rows:
        state = states.get(row["key"])
        status = "REVIEW_REQUIRED"
        report = {"key": row["key"], "status": status}
        if state and state.get("guild_id") == guild.id:
            try:
                await managed.inspect(guild, state)
                managed.validate(guild, state["key"], row["content"], state["buttons"])
                if state["content"] == row["content"]:
                    status = "UNCHANGED"
                elif managed.digest(state) != row["snapshot"]:
                    status = "CONFLICT"
                else:
                    status = "READY"
                    drafts.append({"key": state["key"], "version": state["version"],
                                   "snapshot": row["snapshot"], "content": row["content"]})
                    report.update(before=state["content"], after=row["content"],
                                  label=state["label"], message_id=str(state["message_id"]))
            except (ServerMessageError, discord.HTTPException, KeyError, TypeError, ValueError, TimeoutError):
                status = "REVIEW_REQUIRED"
        report["status"] = status
        results.append(report)
    managed.require_admin(guild, actor)
    return drafts, results


async def preview_upload(guild, actor, raw):
    from services import managed_content_pack as pack
    managed.require_admin(guild, actor)
    data = pack.unique_json(raw)
    if isinstance(data, dict) and "boards" in data:
        return await pack.preview(guild, actor, data)
    return await preview(guild, actor, raw)


async def apply(guild, actor, drafts, *, confirmed=False):
    managed.require_admin(guild, actor)
    if not confirmed:
        raise ServerMessageError("Review and confirm the content update first.")
    results = []
    for draft in copy.deepcopy(drafts):
        managed.require_admin(guild, actor)
        try:
            if "pack_board" in draft:
                from services import managed_content_pack as pack
                await pack.revalidate(guild, draft)
            await managed.save(guild, actor, draft, confirmed=True, content_only=True)
            status = "SAVED"
        except (ServerMessageError, discord.HTTPException, KeyError, TypeError, ValueError, TimeoutError):
            # Do not retry an uncertain delivery. Normal managed recovery owns it.
            state = managed.load(draft["key"])
            status = "PENDING" if state and state.get("pending") else "SKIPPED"
        results.append({"key": draft["key"], "status": status})
        if status == "PENDING":
            break
    return results
