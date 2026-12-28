"""Server-side desired state for GamerHQ member profile and onboarding.

This module owns the human-facing onboarding/profile design. Discord onboarding
remains an integration target; no Discord UI state is treated as authoritative
here.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import asyncio
import json
import logging

import discord

from database import db
from services import role_service as roles

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OnboardingAnswer:
    key: str
    label: str
    description: str = ""


@dataclass(frozen=True, slots=True)
class OnboardingQuestion:
    key: str
    prompt: str
    answers: tuple[OnboardingAnswer, ...]
    required: bool = False
    multiple: bool = False
    before_join: bool = True
    enabled: bool = True


CONFIG_SCHEMA_VERSION = 1


def _config_key(guild_id: int) -> str:
    return f"member_onboarding_config:{guild_id}"


def load_config(guild_id: int) -> dict:
    raw = db.get_setting(_config_key(guild_id))
    if not raw:
        return {"schemaVersion": CONFIG_SCHEMA_VERSION, "revision": 0, "questions": {}}
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Member onboarding configuration is invalid.") from exc
    if not isinstance(value, dict) or value.get("schemaVersion") != CONFIG_SCHEMA_VERSION:
        raise ValueError("Member onboarding configuration version is unsupported.")
    if not isinstance(value.get("revision", 0), int) or not isinstance(value.get("questions", {}), dict):
        raise ValueError("Member onboarding configuration is invalid.")
    return value


def save_question_override(
    guild_id: int,
    question_key: str,
    *,
    prompt: str | None = None,
    enabled: bool | None = None,
    required: bool | None = None,
    multiple: bool | None = None,
    before_join: bool | None = None,
    expected_revision: int | None = None,
) -> int:
    valid = {question.key for question in default_questions()}
    if question_key not in valid:
        raise ValueError("Unknown onboarding question.")
    config = load_config(guild_id)
    if expected_revision is not None and config["revision"] != expected_revision:
        raise ValueError("Onboarding settings changed. Reopen the question.")
    values = dict(config["questions"].get(question_key, {}))
    if prompt is not None:
        prompt = " ".join(str(prompt).split())
        if not 3 <= len(prompt) <= 100:
            raise ValueError("Question text must be between 3 and 100 characters.")
        values["prompt"] = prompt
    for key, value in (
        ("enabled", enabled),
        ("required", required),
        ("multiple", multiple),
        ("beforeJoin", before_join),
    ):
        if value is not None:
            if not isinstance(value, bool):
                raise ValueError("Question flags must be true or false.")
            values[key] = value
    config["questions"][question_key] = values
    config["revision"] += 1
    db.set_setting(_config_key(guild_id), json.dumps(config, sort_keys=True, separators=(",", ":")))
    return config["revision"]


def reset_config(guild_id: int, *, expected_revision: int | None = None) -> int:
    config = load_config(guild_id)
    if expected_revision is not None and config["revision"] != expected_revision:
        raise ValueError("Onboarding settings changed. Reopen Member Onboarding.")
    revision = config["revision"] + 1
    db.set_setting(
        _config_key(guild_id),
        json.dumps(
            {"schemaVersion": CONFIG_SCHEMA_VERSION, "revision": revision, "questions": {}},
            sort_keys=True,
            separators=(",", ":"),
        ),
    )
    return revision


def _answers(group: str) -> tuple[OnboardingAnswer, ...]:
    return tuple(
        OnboardingAnswer(option.key, f"{option.emoji} {option.label}")
        for option in roles.ROLE_GROUPS[group]
    )


def default_questions() -> tuple[OnboardingQuestion, ...]:
    """Canonical GamerHQ onboarding defaults.

    Keep pre-join questions short. The full game catalog remains available in
    GamerHQ's personal game selector after joining.
    """
    return (
        OnboardingQuestion(
            key="age",
            prompt="What's your age group?",
            answers=_answers("Age group"),
            required=False,
            multiple=False,
            before_join=True,
        ),
        OnboardingQuestion(
            key="gender",
            prompt="How would you like to describe yourself?",
            answers=(
                *_answers("Gender"),
                OnboardingAnswer("gender-unspecified", "⚪ Prefer not to say"),
            ),
            required=False,
            multiple=False,
            before_join=False,
        ),
        OnboardingQuestion(
            key="platform",
            prompt="Which platforms do you play on?",
            answers=_answers("🖥️ Platform"),
            required=False,
            multiple=True,
            before_join=True,
        ),
        OnboardingQuestion(
            key="games",
            prompt="What games do you play?",
            answers=(),
            required=False,
            multiple=True,
            before_join=True,
        ),
        OnboardingQuestion(
            key="community",
            prompt="What would you like to hear about?",
            answers=tuple(
                OnboardingAnswer(option.key, f"{option.emoji} {option.label}")
                for group in ("🔔 Notifications", "📰 Gaming Content")
                for option in roles.ROLE_GROUPS[group]
            ),
            required=False,
            multiple=True,
            before_join=False,
        ),
    )


def popular_games(guild, *, limit: int = 8) -> tuple[dict, ...]:
    """Return a bounded onboarding subset; the full selector remains authoritative."""
    games = []
    for game in db.get_selectable_games():
        role = guild.get_role(int(game["role_id"])) if game.get("role_id") else None
        count = len(getattr(role, "members", ())) if role else 0
        games.append((count, str(game["name"]).casefold(), game))
    games.sort(key=lambda row: (-row[0], row[1]))
    return tuple(row[2] for row in games[:limit])


def questions_for_guild(guild, *, include_disabled: bool = False) -> tuple[OnboardingQuestion, ...]:
    config = load_config(guild.id)
    result = []
    for question in default_questions():
        override = config["questions"].get(question.key, {})
        question = replace(
            question,
            prompt=str(override.get("prompt", question.prompt)),
            enabled=bool(override.get("enabled", question.enabled)),
            required=bool(override.get("required", question.required)),
            multiple=bool(override.get("multiple", question.multiple)),
            before_join=bool(override.get("beforeJoin", question.before_join)),
        )
        if not include_disabled and not question.enabled:
            continue
        if question.key != "games":
            result.append(question)
            continue
        games = popular_games(guild)
        answers = tuple(
            OnboardingAnswer(
                f"game:{game['id']}",
                f"{game.get('emoji') or '🎮'} {game['name']}",
            )
            for game in games
        )
        if games:
            answers += (
                OnboardingAnswer(
                    "games:more",
                    "➕ More Games",
                    "Choose from the full GamerHQ game library after joining.",
                ),
            )
        result.append(
            OnboardingQuestion(
                key=question.key,
                prompt=question.prompt,
                answers=answers,
                required=question.required,
                multiple=question.multiple,
                before_join=question.before_join,
                enabled=question.enabled,
            )
        )
    return tuple(result)


def legacy_profile_mappings() -> tuple[str, ...]:
    keys = (*roles.LEGACY_LANGUAGES, *roles.LEGACY_AGE_KEYS)
    return tuple(
        key for key in keys
        if db.get_managed_role_by_key("base", key) is not None
    )


def profile_status(guild) -> dict:
    present, missing = roles.base_role_status(guild)
    return {
        "present": tuple(present),
        "missing": tuple(missing),
        "legacy": legacy_profile_mappings(),
        "questions": questions_for_guild(guild),
        "question_revision": load_config(guild.id)["revision"],
    }


# Native publication only edits questions proven to be GamerHQ-owned by ID.
_native_locks = {}


def _native_key(guild_id):
    return f"member_onboarding_native:{guild_id}"


def _native_record(guild_id):
    raw = db.get_setting(_native_key(guild_id))
    if not raw:
        return None
    try:
        record = json.loads(raw)
        if record["state"] not in ("pending", "applied") or record["guild"] != guild_id:
            raise ValueError
        return record
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Native onboarding recovery record needs owner review.") from exc


def _save_native(guild_id, record):
    db.set_setting(_native_key(guild_id), json.dumps(record, sort_keys=True))


def _prompt_content(prompt):
    return [
        prompt.type.value, prompt.title, prompt.single_select, prompt.required,
        prompt.in_onboarding,
        [[option.title, option.description or "", str(option.emoji or ""),
          sorted(option.role_ids), sorted(option.channel_ids)]
         for option in prompt.options],
    ]


def _native_snapshot(current):
    return {
        "enabled": current.enabled, "mode": current.mode.value,
        "channels": sorted(current.default_channel_ids),
        "prompts": [[prompt.id, [option.id for option in prompt.options], _prompt_content(prompt)]
                    for prompt in current.prompts],
    }


def _static_voice_default(guild, channel, *, owned=None):
    """Only explicitly mapped, canonical permanent voice rooms are eligible."""
    from services.server_templates import GAMERHQ
    from services.server_setup_service import normalize_name
    from services import structure_adoption_service as structure
    from services.shared_event_category import owned_ids, is_skill_channel
    from services.channel_change_service import removed

    if not isinstance(channel, discord.VoiceChannel) or channel.guild.id != guild.id:
        return False
    name = normalize_name(channel.name)
    if name not in GAMERHQ.recommended_onboarding_voice or removed(guild, name):
        return False
    if (str(db.get_setting(f"managed_channel:{guild.id}:{name}")) != str(channel.id)
            or structure.channel_mapping(guild, channel.id) != name
            or db.get_temp_voice(channel.id)
            or is_skill_channel(channel, owned if owned is not None else owned_ids(guild))
            or getattr(channel, "nsfw", False)):
        return False
    parent = guild.get_channel(channel.category_id)
    if (not isinstance(parent, discord.CategoryChannel) or parent.guild.id != guild.id
            or str(db.get_setting(f"managed_category:{guild.id}:voice-channels")) != str(parent.id)
            or structure.category_mapping(guild, parent.id) != "voice-channels"
            or db.get_setting(f"managed_category_removed:{guild.id}:voice-channels") == "1"):
        return False
    rights = channel.permissions_for(guild.default_role)
    parent_rights = parent.permissions_for(guild.default_role)
    return bool(rights.view_channel and rights.connect and parent_rights.view_channel)


def _public_default_channels(guild, channel_ids):
    channels, text_channels = [], []
    for channel_id in sorted(set(channel_ids)):
        channel = guild.get_channel(channel_id)
        if isinstance(channel, discord.VoiceChannel):
            if not _static_voice_default(guild, channel):
                raise ValueError("Default voice channels must be verified public permanent template rooms.")
        else:
            if (not isinstance(channel, (discord.TextChannel, discord.ForumChannel))
                    or channel.guild.id != guild.id or channel.is_nsfw()
                    or not channel.permissions_for(guild.default_role).view_channel):
                raise ValueError("Default channels must be existing public, non-age-restricted text channels or forums.")
            if isinstance(channel, discord.TextChannel):
                text_channels.append(channel)
        channels.append(channel)
    # Voice and forum defaults never count toward the conservative text/writable minimum.
    if len(text_channels) < 7 or sum(
            channel.permissions_for(guild.default_role).send_messages for channel in text_channels) < 5:
        raise ValueError("Select at least 7 public default text channels, including 5 writable by @everyone.")
    return channels


def public_core_channels(guild, *, forums=True):
    """Uniquely mapped public Core boards (text and, optionally, forums).

    Only persisted IDs count, never name-only discovery. Shared by the
    recommendation and the automatic default-channel addition.
    """
    from services.server_setup_service import SERVER_BLUEPRINT, normalize_name
    from services import structure_adoption_service as structure
    from services.shared_event_category import owned_ids, is_skill_channel
    from services.channel_change_service import removed

    # The first Gaming Community template is the only recommendation policy
    # currently offered. Other templates can declare their own defaults later.
    from services.server_templates import GAMERHQ
    allowed_categories = set(GAMERHQ.recommended_onboarding_categories)
    kinds = {"text", "forum"} if forums else {"text"}
    board_names = set()
    for category in SERVER_BLUEPRINT:
        logical = normalize_name(category.name)
        logical = "partners-benefits" if logical == "marketplace" else logical
        if logical in allowed_categories and not category.private:
            board_names.update(normalize_name(spec.name) for spec in category.channels
                               if spec.kind in kinds)
    owned = owned_ids(guild)
    channel_types = (discord.TextChannel, discord.ForumChannel) if forums else (discord.TextChannel,)
    channels = []
    for name in sorted(board_names):
        if removed(guild, name):
            continue
        raw = db.get_setting(f"managed_channel:{guild.id}:{name}")
        if not raw or not str(raw).isdecimal():
            continue
        channel = guild.get_channel(int(raw))
        if (not isinstance(channel, channel_types) or channel.guild.id != guild.id
                or channel.is_nsfw() or is_skill_channel(channel, owned)
                or structure.channel_mapping(guild, channel.id) != name
                or not channel.permissions_for(guild.default_role).view_channel):
            continue
        parent = guild.get_channel(channel.category_id)
        if (not isinstance(parent, discord.CategoryChannel) or parent.guild.id != guild.id
                or structure.category_mapping(guild, parent.id) not in allowed_categories
                or not parent.permissions_for(guild.default_role).view_channel):
            continue
        channels.append(channel)
    return channels


def recommended_default_channels(guild):
    """Use only uniquely mapped public Core boards, never name-only discovery."""
    from services.shared_event_category import owned_ids
    from services.server_templates import GAMERHQ

    owned = owned_ids(guild)
    channels = public_core_channels(guild)
    # Forums are recommended too (owner wish 2026-12-20) but, like voice, never
    # count toward Discord's text/writable minimum.
    text = [channel for channel in channels if isinstance(channel, discord.TextChannel)]
    writable = sum(channel.permissions_for(guild.default_role).send_messages for channel in text)
    if len(text) < 7 or writable < 5:
        raise ValueError(f"Recommended channels: {len(text)} public, {writable} writable by @everyone. "
                         "Discord requires at least 7 public and 5 writable. Review missing Core channels "
                         "or use manual defaults; no permissions were changed.")
    for name in GAMERHQ.recommended_onboarding_voice:
        raw = db.get_setting(f"managed_channel:{guild.id}:{name}")
        if raw and str(raw).isdecimal():
            channel = guild.get_channel(int(raw))
            if _static_voice_default(guild, channel, owned=owned):
                channels.append(channel)
    return tuple(sorted(channel.id for channel in channels))


def _native_prompts(guild):
    prompts = {}
    for question in questions_for_guild(guild):
        if question.key in ("age", "gender") and (question.required or question.multiple):
            raise ValueError("Age and gender must be optional, single-answer questions.")
        options = []
        for answer in question.answers:
            role_ids, channel_ids = [], []
            if answer.key == "gender-unspecified":
                # Skipping the optional question provides the same privacy choice.
                continue
            if answer.key == "games:more":
                from services.game_service import choose_games_channel_id
                channel_id = choose_games_channel_id(guild.id)
                channel = guild.get_channel(channel_id) if channel_id else None
                if (isinstance(channel, discord.TextChannel) and channel.guild.id == guild.id
                        and not channel.is_nsfw()
                        and channel.permissions_for(guild.default_role).view_channel):
                    channel_ids = [channel.id]
                else:
                    # Do not expose or guess a channel. The existing selector remains available.
                    continue
            elif answer.key.startswith("game:"):
                game_id = int(answer.key.split(":", 1)[1])
                game = next((row for row in db.get_selector_games() if row["id"] == game_id), None)
                if not game or not game.get("role_id"):
                    raise ValueError("A game role is missing. Review Games before publishing.")
                role_ids = [roles.game_role(guild, game_id, int(game["role_id"])).id]
            else:
                role_ids = [roles.preference_role(guild, "base", answer.key).id]
            options.append(discord.OnboardingPromptOption(
                title=answer.label, description=answer.description or None,
                roles=role_ids, channels=channel_ids,
            ))
        if not options:
            raise ValueError(f"No usable answers for {question.key}. Configure the roles or disable that question.")
        prompts[question.key] = discord.OnboardingPrompt(
            type=discord.OnboardingPromptType.multiple_choice,
            title=question.prompt, options=options, single_select=not question.multiple,
            required=question.required, in_onboarding=question.before_join,
        )
    if not prompts:
        raise ValueError("Enable at least one onboarding question.")
    return prompts


def _owner_check(guild, actor_id):
    from database import tenants
    if tenants.current() is not None:
        tenants.require_guild(guild.id)
    if actor_id != guild.owner_id:
        raise ValueError("Only the server owner can publish native onboarding.")
    if "COMMUNITY" not in guild.features:
        raise ValueError("Enable Community in Discord Server Settings first.")
    from services.discord_permissions import NATIVE_ONBOARDING, missing
    if guild.me is None or missing(guild.me.guild_permissions, NATIVE_ONBOARDING):
        raise ValueError("The bot needs Manage Server and Manage Roles for native onboarding.")


def _prompt_row(prompt):
    return [prompt.id, [option.id for option in prompt.options], _prompt_content(prompt)]


def _preserve_option_ids(old, new):
    # A role/channel mapping is the identity of an answer, not its mutable label.
    def identity(option):
        return (tuple(sorted(option.role_ids)), tuple(sorted(option.channel_ids)))
    by_target = {}
    for option in old.options:
        key = identity(option)
        if key in by_target:
            raise ValueError("Ambiguous existing answer mapping. Review manually.")
        by_target[key] = option.id
    seen = set()
    for option in new.options:
        key = identity(option)
        if key in seen:
            raise ValueError("Duplicate desired answer mapping. Review roles.")
        seen.add(key)
        if key in by_target:
            option.id = by_target[key]
    new.id = old.id
    return new


async def preview_native(guild, actor_id, channel_ids=None, *, recommended=False):
    """Read-only plan; edit/remove only unchanged, recorded managed IDs."""
    _owner_check(guild, actor_id)
    current = await guild.onboarding()
    snapshot = _native_snapshot(current)
    record = _native_record(guild.id)
    if record and record["state"] == "pending":
        raise ValueError("A prior publication is unconfirmed. Use Review Recovery before retrying.")
    desired = _native_prompts(guild)
    if recommended:
        channel_ids = recommended_default_channels(guild)
        if not set(current.default_channel_ids) <= set(channel_ids):
            raise ValueError("Existing default channels outside the recommendation must be reviewed manually. "
                             "GamerHQ will not silently remove or add them.")
    channels = _public_default_channels(
        guild, current.default_channel_ids if channel_ids is None else channel_ids)
    if not set(current.default_channel_ids) <= {channel.id for channel in channels}:
        raise ValueError("Keep all existing default channels during synchronization.")
    content = {key: _prompt_content(prompt) for key, prompt in desired.items()}
    if len({prompt.title.casefold() for prompt in desired.values()}) != len(desired):
        raise ValueError("Onboarding question titles must be unique.")
    managed = dict(record["managed"]) if record else {}
    if len(set(managed.values())) != len(managed):
        raise ValueError("Native ownership record needs review.")
    by_id = {prompt.id: prompt for prompt in current.prompts}
    if record:
        previous = {row[0]: row for row in record["after"]["prompts"]}
        for prompt_id in managed.values():
            if prompt_id not in by_id or _prompt_row(by_id[prompt_id]) != previous.get(prompt_id):
                raise ValueError("A published managed question changed or disappeared. Owner review required.")
    foreign = [p for p in current.prompts if p.id not in managed.values()]
    additions, updates, removals = {}, {}, {}
    for key, prompt in desired.items():
        same_title = [p for p in foreign if p.title.casefold() == prompt.title.casefold()]
        if key in managed:
            if same_title:
                raise ValueError(f"Existing foreign question conflicts with {key}. Review manually.")
            old = by_id[managed[key]]
            if _prompt_content(old) != content[key]:
                updates[key] = _preserve_option_ids(old, prompt)
        elif same_title:
            # An exact existing foreign question can satisfy the design, but is
            # never adopted as owned and therefore cannot later be modified.
            if len(same_title) != 1 or _prompt_content(same_title[0]) != content[key]:
                raise ValueError(f"Existing question conflicts with {key}. Preserve it and review manually.")
        else:
            additions[key] = prompt
    for key, prompt_id in managed.items():
        if key not in desired:
            removals[key] = by_id[prompt_id]
    replacements = {p.id: p for p in updates.values()}
    removed_ids = {p.id for p in removals.values()}
    retained = [replacements.get(p.id, p) for p in current.prompts if p.id not in removed_ids]
    target = [*retained, *additions.values()]
    return {
        "guild": guild.id, "actor": actor_id, "revision": load_config(guild.id)["revision"],
        "before": snapshot, "desired": content,
        "channels": [channel.id for channel in channels],
        "additions": list(additions), "updates": list(updates),
        "removals": {key: _prompt_content(prompt) for key, prompt in removals.items()},
        "managed": {key: pid for key, pid in managed.items() if key not in removals},
        "expected": [_prompt_row(p) for p in target],
        "current": current, "target": target,
        "channel_names": [channel.name for channel in channels],
        "recommended": recommended,
    }


def native_review_token(plan):
    return {key: plan[key] for key in
            ("guild", "actor", "revision", "before", "desired", "channels", "additions",
             "updates", "removals", "managed", "expected", "channel_names", "recommended")}


def _verified_result(pending, actual):
    snapshot = _native_snapshot(actual)
    before_ids = {row[0] for row in pending["before"]["prompts"]}
    expected = pending["expected"]
    if (not actual.enabled or snapshot["channels"] != pending["channels"]
            or snapshot["mode"] != pending["before"]["mode"]
            or len(snapshot["prompts"]) != len(expected)):
        raise ValueError("Discord result differs from the review. Use Review Recovery.")
    unmatched = list(snapshot["prompts"])
    matched = []
    for expected_id, option_ids, content in expected:
        matches = [row for row in unmatched if row[2] == content
                   and (row[0] == expected_id if expected_id else row[0] not in before_ids)
                   and len(row[1]) == len(option_ids)
                   and all(actual_id and (not expected_option or actual_id == expected_option)
                           for expected_option, actual_id in zip(option_ids, row[1]))]
        if len(matches) != 1 or not matches[0][0]:
            raise ValueError("Discord question/answer IDs could not be verified. Use Review Recovery.")
        row = matches[0]
        unmatched.remove(row)
        matched.append(row)
    managed = dict(pending["managed"])
    for key in pending["additions"]:
        matches = [row for row in matched if row[0] not in before_ids
                   and row[2] == pending["desired"][key]]
        if len(matches) != 1:
            raise ValueError("New question ownership could not be verified. Use Review Recovery.")
        managed[key] = matches[0][0]
    return {**pending, "state": "applied", "managed": managed, "after": snapshot}


def _prior_record(old):
    if old is None:
        return None
    return {key: old[key] for key in ("state", "guild", "before", "desired", "managed", "after")}


async def confirm_native(guild, actor_id, reviewed):
    """Explicit owner confirmation; no blind retry after an ambiguous API write."""
    async with _native_locks.setdefault(guild.id, asyncio.Lock()):
        fresh = await preview_native(guild, actor_id, reviewed["channels"],
                                     recommended=reviewed.get("recommended", False))
        if native_review_token(fresh) != reviewed:
            raise ValueError("Onboarding changed since preview. Review again.")
        current = fresh["current"]
        if (not fresh["additions"] and not fresh["updates"] and not fresh["removals"]
                and current.enabled and set(fresh["channels"]) == current.default_channel_ids):
            return "Native onboarding already matches this review."
        old = _native_record(guild.id)
        pending = {**native_review_token(fresh), "state": "pending",
                   "previous": _prior_record(old)}
        _save_native(guild.id, pending)
        await guild.edit_onboarding(
            prompts=fresh["target"],
            default_channels=[discord.Object(id=channel_id) for channel_id in fresh["channels"]],
            enabled=True, mode=current.mode, reason="GamerHQ owner-confirmed native onboarding",
        )
        actual = await guild.onboarding()
        _save_native(guild.id, _verified_result(pending, actual))
        return "Native onboarding published and read back. A new-member join test is still required."


async def preview_native_recovery(guild, actor_id):
    """Classify a pending operation without modifying Discord or the database."""
    _owner_check(guild, actor_id)
    pending = _native_record(guild.id)
    if not pending or pending["state"] != "pending":
        raise ValueError("There is no pending native onboarding operation.")
    actual = await guild.onboarding()
    snapshot = _native_snapshot(actual)
    if snapshot == pending["before"]:
        outcome = "NOT_APPLIED"
    elif pending.get("operation") == "undo":
        if snapshot != pending["restore"]:
            raise ValueError("Discord differs from both reviewed undo states. Manual owner review required.")
        outcome = "APPLIED"
    else:
        # Older pending records lack sufficient evidence for automatic adoption.
        if "expected" not in pending:
            raise ValueError("Legacy pending operation requires manual owner review.")
        _verified_result(pending, actual)
        outcome = "APPLIED"
    return {"guild": guild.id, "actor": actor_id, "pending": pending,
            "actual": snapshot, "outcome": outcome}


async def confirm_native_recovery(guild, actor_id, reviewed):
    """Reconcile only exact before/after evidence; never replay a Discord PUT."""
    async with _native_locks.setdefault(guild.id, asyncio.Lock()):
        fresh = await preview_native_recovery(guild, actor_id)
        if fresh != reviewed:
            raise ValueError("Recovery state changed. Review again.")
        pending = fresh["pending"]
        if fresh["outcome"] == "NOT_APPLIED":
            previous = pending.get("previous")
            if previous is None and pending.get("managed"):
                raise ValueError("Prior ownership evidence is incomplete. Review manually.")
            if previous:
                _save_native(guild.id, previous)
            else:
                db.set_setting(_native_key(guild.id), "")
            return "Discord did not apply the change. Pending state cleared; review setup again."
        actual = await guild.onboarding()
        if _native_snapshot(actual) != fresh["actual"]:
            raise ValueError("Discord state changed during recovery. Review again.")
        if pending.get("operation") == "undo":
            _restore_record(guild.id, pending["restore_record"])
        else:
            _save_native(guild.id, _verified_result(pending, actual))
        return "Discord applied the reviewed change. Ownership recovered without another write."


def _restore_record(guild_id, record):
    if record:
        _save_native(guild_id, record)
    else:
        db.set_setting(_native_key(guild_id), "")


async def preview_native_undo(guild, actor_id):
    """Restore an additive publication only when every previous ID still exists."""
    _owner_check(guild, actor_id)
    record = _native_record(guild.id)
    if not record or record["state"] != "applied" or "previous" not in record:
        raise ValueError("No verified native setup is available to undo.")
    current = await guild.onboarding()
    snapshot = _native_snapshot(current)
    if snapshot != record["after"]:
        raise ValueError("Discord onboarding changed since publication. Undo requires manual review.")
    before = record["before"]
    if any(row not in snapshot["prompts"] for row in before["prompts"]):
        raise ValueError("This change modified or removed previous question IDs or answers. Restore manually; exact automatic undo is unavailable.")
    if before["enabled"]:
        _public_default_channels(guild, before["channels"])
    else:
        for cid in before["channels"]:
            channel = guild.get_channel(cid)
            if (not isinstance(channel, (discord.TextChannel, discord.ForumChannel))
                    or channel.guild.id != guild.id or channel.is_nsfw()
                    or not channel.permissions_for(guild.default_role).view_channel):
                raise ValueError("A previous default channel is no longer public and safe.")
    return {"guild": guild.id, "actor": actor_id, "record": record,
            "current": snapshot, "restore": before}


async def confirm_native_undo(guild, actor_id, reviewed):
    async with _native_locks.setdefault(guild.id, asyncio.Lock()):
        fresh = await preview_native_undo(guild, actor_id)
        if fresh != reviewed:
            raise ValueError("Onboarding changed since undo review. Review again.")
        actual = await guild.onboarding()
        if _native_snapshot(actual) != fresh["current"]:
            raise ValueError("Discord state changed during undo. Review again.")
        record = fresh["record"]
        target = fresh["restore"]
        by_id = {prompt.id: prompt for prompt in actual.prompts}
        pending = {"state": "pending", "operation": "undo", "guild": guild.id,
                   "before": fresh["current"], "restore": target,
                   "previous": record, "restore_record": record["previous"]}
        _save_native(guild.id, pending)
        await guild.edit_onboarding(
            prompts=[by_id[row[0]] for row in target["prompts"]],
            default_channels=[discord.Object(id=cid) for cid in target["channels"]],
            enabled=target["enabled"], mode=discord.OnboardingMode(target["mode"]),
            reason="GamerHQ owner-confirmed native onboarding undo",
        )
        if _native_snapshot(await guild.onboarding()) != target:
            raise ValueError("Discord undo could not be verified. Use Review Recovery.")
        _restore_record(guild.id, pending["restore_record"])
        return "Previous native onboarding configuration restored and verified. Member selections may need review."


def _drop_deleted_roles(guild, prompts):
    """Remove deleted roles from the answers; an answer that then gives nothing goes too.

    Discord rejects every onboarding update while one answer names a deleted
    role (50035 "Unknown role", Production 2026-12-24: a removed game).
    """
    dropped = []
    for prompt in prompts:
        kept = []
        for option in prompt.options:
            gone = {role_id for role_id in option.role_ids if guild.get_role(role_id) is None}
            if gone:
                dropped.append(option.title)
                option.role_ids = set(option.role_ids) - gone
                if not option.role_ids and not option.channel_ids:
                    continue
            kept.append(option)
        if kept:  # Discord needs at least one answer; an empty question is left for the owner.
            prompt.options = kept
    return dropped


async def pending_default_channels(guild):
    """Preview line for Apply Template: the step below runs only on Apply.

    Without it Apply Template stays disabled once the structure is complete,
    and the missing default channels could never be added.
    """
    record = _native_record(guild.id)
    if record and record.get("state") == "pending":
        return []
    current = await guild.onboarding()
    if not current.enabled:
        return []
    new = [channel.name for channel in public_core_channels(guild)
           if channel.id not in current.default_channel_ids]
    return ["New default channels for new members: " + ", ".join("#" + name for name in new)] if new else []


async def add_new_default_channels(guild, changed, failed, *, channels=None):
    """Add new public Core boards (text and forums) to Discord's default channels.

    Owner wish 2026-12-20: a patch's new channels should reach members without
    manual onboarding work. Discord only gives default channels to members who
    join later; existing members see them under "Recommended" and in Browse
    Channels. Additive: never changes the enabled state or the mode, never
    widens permissions. It only leaves out what makes Discord reject the whole
    update (50035, 2026-12-24): default channels that @everyone can no longer
    view, and deleted roles in the answers of the questions. Skips
    while onboarding is off or an owner publication is unresolved. Reports,
    never raises. ``channels`` names the channels to add when a feature creates
    its own public channel outside the Core blueprint.
    """
    try:
        record = _native_record(guild.id)
        if record and record.get("state") == "pending":
            failed.append("[ONBOARDING] A native onboarding publication is unconfirmed; "
                          "new channels were not added as default channels.")
            return
        current = await guild.onboarding()
        if not current.enabled:
            return
        existing = set(current.default_channel_ids)
        candidates = public_core_channels(guild) if channels is None else [
            channel for channel in channels if channel.permissions_for(guild.default_role).view_channel]
        new = [channel for channel in candidates if channel.id not in existing]
        if not new:
            return
        known = {cid: guild.get_channel(cid) for cid in existing}
        hidden = [channel for _, channel in sorted(known.items()) if channel is not None
                  and not channel.permissions_for(guild.default_role).view_channel]
        existing -= {channel.id for channel in hidden}
        dropped = _drop_deleted_roles(guild, current.prompts)
        before = [_prompt_content(prompt) for prompt in current.prompts]
        await guild.edit_onboarding(
            prompts=list(current.prompts),
            default_channels=[discord.Object(id=cid) for cid in sorted(existing | {c.id for c in new})],
            reason="GamerHQ: new public channels become default channels",
        )
        actual = await guild.onboarding()
        if (not existing | {c.id for c in new} <= set(actual.default_channel_ids)
                or [_prompt_content(prompt) for prompt in actual.prompts] != before):
            failed.append("[ONBOARDING] Default channels could not be verified; review Onboarding in Server Settings.")
            return
        changed.append("[ONBOARDING] New default channels for new members: "
                       + ", ".join("#" + channel.name for channel in new))
        if hidden:
            changed.append("[ONBOARDING] No longer default channels, because @everyone cannot see them: "
                           + ", ".join("#" + channel.name for channel in hidden))
        if dropped:
            changed.append("[ONBOARDING] Removed deleted roles from the answers: " + ", ".join(dropped))
    except discord.Forbidden:
        failed.append("[ONBOARDING] Missing permission to edit Discord onboarding default channels.")
    except discord.HTTPException as error:
        # Discord's own reason (e.g. an invalid prompt) decides what the owner has to fix.
        log.warning("Onboarding default channels rejected guild=%s status=%s code=%s: %s",
                    guild.id, error.status, error.code, error.text)
        reason = discord.utils.escape_markdown(discord.utils.escape_mentions(error.text or "no reason given"))
        failed.append(f"[ONBOARDING] Discord rejected the new default channels ({error.code}: "
                      f"{' '.join(reason.split())[:200]}). Review Onboarding in Server Settings.")
    except Exception:
        log.exception("Onboarding default channels failed guild=%s", guild.id)
        failed.append("[ONBOARDING] Default channels could not be updated; review Onboarding in Server Settings.")
