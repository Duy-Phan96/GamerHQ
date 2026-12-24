"""Spoken languages of events and streamers, shown as flags (owner wish 2026-12-24).

GamerHQ is international: members should see before joining which language is
spoken. An event has a main language and optionally a second one. The Event
Manager Skill knows nothing about it; like co-hosts and the voice place this is
Host-only presentation. ``LANGUAGES`` is the one shared list for every feature
that shows a language.

An official event without its own choice uses the languages of its organizer's
streamer card, so a streamer sets them once. No language set means no flag.
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import replace

from database import db, tenants

LIMIT = 2
# code: (flag, English name, own name). At most 24, so "none" fits in one Discord select.
LANGUAGES = {
    "en": ("🇬🇧", "English", "English"),
    "de": ("🇩🇪", "German", "Deutsch"),
    "fr": ("🇫🇷", "French", "Français"),
    "es": ("🇪🇸", "Spanish", "Español"),
    "it": ("🇮🇹", "Italian", "Italiano"),
    "pt": ("🇵🇹", "Portuguese", "Português"),
    "nl": ("🇳🇱", "Dutch", "Nederlands"),
    "pl": ("🇵🇱", "Polish", "Polski"),
    "tr": ("🇹🇷", "Turkish", "Türkçe"),
    "vi": ("🇻🇳", "Vietnamese", "Tiếng Việt"),
    "da": ("🇩🇰", "Danish", "Dansk"),
    "sv": ("🇸🇪", "Swedish", "Svenska"),
    "no": ("🇳🇴", "Norwegian", "Norsk"),
    "fi": ("🇫🇮", "Finnish", "Suomi"),
    "cs": ("🇨🇿", "Czech", "Čeština"),
    "hu": ("🇭🇺", "Hungarian", "Magyar"),
    "ro": ("🇷🇴", "Romanian", "Română"),
    "el": ("🇬🇷", "Greek", "Ελληνικά"),
    "uk": ("🇺🇦", "Ukrainian", "Українська"),
    "ru": ("🇷🇺", "Russian", "Русский"),
    "ar": ("🇸🇦", "Arabic", "العربية"),
    "hi": ("🇮🇳", "Hindi", "हिन्दी"),
    "ja": ("🇯🇵", "Japanese", "日本語"),
    "ko": ("🇰🇷", "Korean", "한국어"),
}


def key(guild_id, event_id):
    return f"event_languages:{guild_id}:{event_id}"


def clean(codes):
    """Known codes in order (main language first), each once, at most two."""
    if not isinstance(codes, (list, tuple)):
        return ()
    return tuple(dict.fromkeys(c for c in codes if isinstance(c, str) and c in LANGUAGES))[:LIMIT]


def get(guild_id, event_id):
    """The event's own choice: a tuple (empty = deliberately none), or None if never set."""
    tenants.require_guild(guild_id)
    try:
        raw = db.get_setting(key(guild_id, event_id))
        values = json.loads(raw) if raw else None
    except (sqlite3.Error, ValueError):
        return None
    return clean(values) if isinstance(values, list) else None


def set_languages(guild_id, event_id, codes):
    tenants.require_guild(guild_id)
    if not isinstance(event_id, str) or not event_id:
        raise ValueError("Invalid event identity.")
    db.set_setting(key(guild_id, event_id), json.dumps(list(clean(codes))))


def of_streamer(guild_id, user_id):
    """Languages on the member's streamer card, if any."""
    if not str(user_id or "").isdecimal():
        return ()
    from services.streamer_area import load_card
    try:
        card = load_card(guild_id, int(user_id))
    except (sqlite3.Error, ValueError):
        return ()
    return clean(card.get("languages")) if isinstance(card, dict) else ()


def resolve(guild_id, event_id, owner_id=None, official=False):
    """What members see: the event's own choice, else the organizer's streamer card."""
    own = get(guild_id, event_id) if event_id else None
    if own is not None:
        return own
    return of_streamer(guild_id, owner_id) if official else ()


def for_state(guild_id, state):
    """``resolve`` for an Event Manager event record."""
    return resolve(guild_id, state.get("id"), state.get("ownerId"), state.get("official") is True)


def attach(guild_id, item):
    """A copy of a public card or calendar session that carries its languages."""
    codes = resolve(guild_id, item.event_id, item.owner_id, item.official)
    return replace(item, languages=codes) if codes else item


def flags(codes):
    return " ".join(LANGUAGES[code][0] for code in clean(codes))


def label(codes):
    """For example ``🇬🇧 English · 🇩🇪 German``; empty without a language."""
    return " · ".join(f"{LANGUAGES[code][0]} {LANGUAGES[code][1]}" for code in clean(codes))


def parse(text):
    """Read a typed list such as ``English, Deutsch`` or ``🇬🇧 🇩🇪`` (main language first)."""
    names = {}
    for code, (flag, *spoken) in LANGUAGES.items():
        names.update({value.casefold(): code for value in (code, flag, *spoken)})
    text = re.sub("([\U0001F1E6-\U0001F1FF]{2})", r" \1 ", str(text or ""))  # flags typed without a space
    parts = []
    for part in re.split(r"[,;/&+·|\n]|\s(?:and|und)\s", text, flags=re.IGNORECASE):
        part = part.strip(" .")
        parts += [part] if part.casefold() in names else part.split()  # "Tiếng Việt" stays whole
    result = []
    for part in filter(None, parts):
        code = names.get(part.casefold())
        if code is None:
            raise ValueError(f"I don't know the language “{part[:30]}”. Use names like English, German.")
        if code not in result:
            result.append(code)
    if len(result) > LIMIT:
        raise ValueError("Choose one main language and at most one more.")
    return tuple(result)
