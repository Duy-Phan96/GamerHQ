"""Server-side desired state for GamerHQ member profile and onboarding.

This module owns the human-facing onboarding/profile design. Discord onboarding
remains an integration target; no Discord UI state is treated as authoritative
here.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import asyncio
import json

import discord

from database import db
from services import role_service as roles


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


# Native publication is deliberately additive for the first live recovery slice.
# Unknown prompts are preserved; previously published content is never replaced
# or removed merely because its desired title or flags changed.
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


def _public_default_channels(guild, channel_ids):
    channels = []
    for channel_id in sorted(set(channel_ids)):
        channel = guild.get_channel(channel_id)
        if (not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id
                or channel.is_nsfw()
                or not channel.permissions_for(guild.default_role).view_channel):
            raise ValueError("Default channels must be existing public, non-age-restricted text channels.")
        channels.append(channel)
    if len(channels) < 7 or sum(
            channel.permissions_for(guild.default_role).send_messages for channel in channels) < 5:
        raise ValueError("Select at least 7 public default channels, including 5 writable by @everyone.")
    return channels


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


async def preview_native(guild, actor_id, channel_ids=None):
    """Read-only initial publication plan, bound to the owner and live guild."""
    from database import tenants
    if tenants.current() is not None:
        tenants.require_guild(guild.id)
    if actor_id != guild.owner_id:
        raise ValueError("Only the server owner can publish native onboarding.")
    if "COMMUNITY" not in guild.features:
        raise ValueError("Enable Community in Discord Server Settings first.")
    permissions = guild.me.guild_permissions
    if not permissions.manage_guild or not permissions.manage_roles:
        raise ValueError("The bot needs Manage Server and Manage Roles for native onboarding.")
    current = await guild.onboarding()
    snapshot = _native_snapshot(current)
    record = _native_record(guild.id)
    if record and record["state"] == "pending":
        raise ValueError("A prior publication is unconfirmed. Review Discord onboarding before retrying.")
    desired = _native_prompts(guild)
    channels = _public_default_channels(
        guild, current.default_channel_ids if channel_ids is None else channel_ids)
    # Preserve all previously selected channels, including foreign configuration.
    if not set(current.default_channel_ids) <= {channel.id for channel in channels}:
        raise ValueError("Keep all existing default channels in this initial publication.")
    content = {key: _prompt_content(prompt) for key, prompt in desired.items()}
    if len({prompt.title.casefold() for prompt in desired.values()}) != len(desired):
        raise ValueError("Onboarding question titles must be unique.")
    if record and record["desired"] != content:
        raise ValueError("Published question design changed. Review in Discord; managed updates are not yet supported.")
    if record:
        by_id = {prompt.id: _prompt_content(prompt) for prompt in current.prompts}
        if any(by_id.get(prompt_id) != content[key]
               for key, prompt_id in record["managed"].items()):
            raise ValueError("A published managed question changed or disappeared. Owner review required.")
    additions = {}
    for key, prompt in desired.items():
        same_title = [existing for existing in current.prompts
                      if existing.title.casefold() == prompt.title.casefold()]
        if same_title:
            if len(same_title) != 1 or _prompt_content(same_title[0]) != content[key]:
                raise ValueError(f"Existing question conflicts with {key}. Preserve it and review manually.")
        else:
            additions[key] = prompt
    return {
        "guild": guild.id, "actor": actor_id, "revision": load_config(guild.id)["revision"],
        "before": snapshot, "desired": content,
        "channels": [channel.id for channel in channels],
        "additions": list(additions), "current": current, "new_prompts": additions,
        "channel_names": [channel.name for channel in channels],
    }


def native_review_token(plan):
    return {key: plan[key] for key in
            ("guild", "actor", "revision", "before", "desired", "channels", "additions", "channel_names")}


async def confirm_native(guild, actor_id, reviewed):
    """Explicit owner confirmation; no blind retry after an ambiguous API write."""
    async with _native_locks.setdefault(guild.id, asyncio.Lock()):
        fresh = await preview_native(guild, actor_id, reviewed["channels"])
        if native_review_token(fresh) != reviewed:
            raise ValueError("Onboarding changed since preview. Review again.")
        current = fresh["current"]
        if (not fresh["additions"] and current.enabled
                and set(fresh["channels"]) == current.default_channel_ids):
            return "Native onboarding already matches this review."
        old = _native_record(guild.id)
        pending = {"state": "pending", "guild": guild.id, "before": fresh["before"],
                   "desired": fresh["desired"], "channels": fresh["channels"],
                   "managed": old["managed"] if old else {}}
        _save_native(guild.id, pending)
        await guild.edit_onboarding(
            prompts=[*current.prompts, *fresh["new_prompts"].values()],
            default_channels=[discord.Object(id=channel_id) for channel_id in fresh["channels"]],
            enabled=True, mode=current.mode, reason="GamerHQ owner-confirmed native onboarding",
        )
        actual = await guild.onboarding()
        snapshot = _native_snapshot(actual)
        actual_by_id = {row[0]: row for row in snapshot["prompts"]}
        if (not actual.enabled or snapshot["channels"] != fresh["channels"]
                or snapshot["mode"] != fresh["before"]["mode"]
                or any(actual_by_id.get(row[0]) != row for row in fresh["before"]["prompts"])):
            raise ValueError("Discord result differs from the review. Owner inspection required before retry.")
        managed = dict(pending["managed"])
        for key in fresh["additions"]:
            matches = [p for p in actual.prompts if _prompt_content(p) == fresh["desired"][key]
                       and p.id not in {row[0] for row in fresh["before"]["prompts"]}]
            if len(matches) != 1 or not matches[0].id or not all(o.id for o in matches[0].options):
                raise ValueError("New Discord question IDs could not be verified. Owner inspection required.")
            managed[key] = matches[0].id
        if len(snapshot["prompts"]) != len(fresh["before"]["prompts"]) + len(fresh["additions"]):
            raise ValueError("Unexpected Discord questions after publication. Owner inspection required.")
        _save_native(guild.id, {**pending, "state": "applied", "managed": managed, "after": snapshot})
        return "Native onboarding published and read back. A new-member join test is still required."
