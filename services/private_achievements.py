"""Hidden achievements without their names or conditions in this public repository (owner 2026-12-29).

The owner stores them per server under ``/server dev`` → **Private Achievements**: a list of
achievements for Progression and the rules that say when a member did what one of them asks for.
This module only knows how to compare facts with stored rules. It never logs or shows a name.

A rule: ``on`` (message, voice, event, number, monster), ``when`` (facts and their values),
``provider``/``signal`` of the achievement it counts for, and ``key``, the identity of one deed:
Progression counts every key once, so a key must never change afterwards.
Voice rules also have ``minutes`` and ``mode``: ``day`` (that many minutes in one day, once a day),
``total`` (every time that many minutes came together) or ``streak`` (that long without a break).
"""
from __future__ import annotations

import base64
import binascii
import functools
import json
import re
import zlib
from datetime import datetime, timezone

from database import db
from services.progression_fun import local

KEY = 'private_achievements:{guild_id}'
TRIGGERS = ('message', 'voice', 'event', 'number', 'monster')
MODES = ('day', 'total', 'streak')
MAX_BYTES = 100_000
MAX_GAP_MINUTES = 2  # tolerate one missed sampler tick
EMPTY = {'achievements': [], 'notForLegend': [], 'rules': []}


# ---------------------------------------------------------------- stored set

def unpack(code):
    """The set inside a code made by ``tools/private_achievements.py``; ValueError explains what is wrong."""
    try:
        reader = zlib.decompressobj()
        text = reader.decompress(base64.b64decode(''.join(str(code).split()), validate=True), MAX_BYTES)
        if reader.unconsumed_tail or not reader.eof:
            raise ValueError
        return validate(json.loads(text))
    except (binascii.Error, zlib.error, UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError('This is not a complete code. Copy all of it and try again.') from None


def pack(data):
    text = json.dumps(validate(data), ensure_ascii=False, separators=(',', ':'))
    return base64.b64encode(zlib.compress(text.encode(), 9)).decode()


def validate(data):
    """Check only the shape; Progression checks the achievements themselves."""
    if not isinstance(data, dict) or set(data) != set(EMPTY) or not all(isinstance(data[key], list) for key in EMPTY):
        raise ValueError('The code needs achievements, notForLegend and rules.')
    ids = [item.get('id') if isinstance(item, dict) else None for item in data['achievements']]
    if not ids or not all(isinstance(ident, str) and ident for ident in ids) or len(set(ids)) != len(ids):
        raise ValueError('Every achievement needs its own ID.')
    if any(item.get('collectionKind') != 'hidden' for item in data['achievements']):
        raise ValueError('Only hidden achievements belong here.')
    if not set(data['notForLegend']) <= set(ids):
        raise ValueError('notForLegend names an unknown achievement.')
    for number, rule in enumerate(data['rules'], 1):
        if (not isinstance(rule, dict) or rule.get('on') not in TRIGGERS or not isinstance(rule.get('when'), dict)
                or not all(isinstance(rule.get(key), str) and rule[key] for key in ('provider', 'signal', 'key'))
                or rule.get('mode', 'day') not in MODES or type(rule.get('minutes', 1)) is not int
                or rule.get('minutes', 1) < 1):
            raise ValueError(f'Rule {number} is not complete.')
    return data


@functools.lru_cache(maxsize=8)
def _parsed(raw):
    return json.loads(raw)


def load(guild_id):
    raw = db.get_setting(KEY.format(guild_id=guild_id))
    return _parsed(raw) if raw else EMPTY


def save(guild_id, data):
    db.set_setting(KEY.format(guild_id=guild_id), json.dumps(validate(data), ensure_ascii=False))


def rules(guild_id, trigger):
    return [rule for rule in load(guild_id)['rules'] if rule['on'] == trigger]


# ---------------------------------------------------------------- facts and rules

def moment_facts(moment):
    """Community local time as facts."""
    now = local(moment)
    return {'time': f'{now:%H:%M}', 'hour': now.hour, 'date': f'{now:%m-%d}', 'weekday': now.isoweekday(),
            'day': now.date().isoformat(), 'year': now.year}


def _fits(value, wanted):
    if isinstance(wanted, dict):
        return value is not None and wanted.get('min', value) <= value <= wanted.get('max', value)
    return value in wanted if isinstance(wanted, list) else value == wanted


def matches(rule, facts):
    return all(_fits(facts.get(name), wanted) for name, wanted in rule['when'].items())


def _signal(rule, guild_id, member_id, facts, occurred_at):
    known = {**facts, 'guild': guild_id, 'member': member_id, 'signal': rule['signal']}
    key = re.sub(r'\{(\w+)\}', lambda match: str(known.get(match[1], '')), rule['key'])
    return {'memberId': int(member_id), 'provider': rule['provider'], 'signal': rule['signal'],
            'dedupeKey': key[:160], 'occurredAt': int(occurred_at)}


def signals(guild_id, member_id, trigger, facts, occurred_at):
    """One signal for every stored rule these facts fulfil."""
    return [_signal(rule, guild_id, member_id, facts, occurred_at)
            for rule in rules(guild_id, trigger) if matches(rule, facts)]


def at_moment(guild_id, member_id, trigger, moment, **facts):
    if isinstance(moment, (int, float)):
        moment = datetime.fromtimestamp(moment, timezone.utc)
    return signals(guild_id, member_id, trigger, {**moment_facts(moment), **facts}, moment.timestamp())


class VoiceRules:
    """Minutes in voice per rule and member, only in memory: a restart loses unfinished ones.

    ``present`` are humans in a non-AFK voice channel, ``alone`` those without other humans there.
    """

    def __init__(self):
        self.counts = {}   # (guild, member, rule key) -> [day, minutes, first minute, last minute]
        self.sent = set()  # dedupe keys already produced in this process

    def clear_guild(self, guild_id):
        self.counts = {key: value for key, value in self.counts.items() if key[0] != guild_id}

    def sample(self, guild_id, present, alone, minute):
        stored, present = rules(guild_id, 'voice'), set(present)
        streaks = {rule['key'] for rule in stored if rule.get('mode') == 'streak'}
        for key in tuple(self.counts):
            if key[0] == guild_id and key[1] not in present and key[2] in streaks:
                del self.counts[key]
        out, moment = [], moment_facts(minute * 60) if stored else {}
        for member_id in sorted(present) if stored else ():
            facts = {**moment, 'alone': member_id in alone, 'minute': minute}
            for rule in stored:
                self._count(out, rule, guild_id, member_id, facts, minute)
        return tuple(out)

    def _count(self, out, rule, guild_id, member_id, facts, minute):
        ident, mode, needed = (guild_id, member_id, rule['key']), rule.get('mode', 'day'), rule.get('minutes', 1)
        if not matches(rule, facts):
            if mode == 'streak':
                self.counts.pop(ident, None)
            return
        day, minutes, first, last = self.counts.get(ident, (facts['day'], 0, minute, minute))
        if (mode == 'day' and day != facts['day']) or (mode == 'streak' and minute - last > MAX_GAP_MINUTES):
            minutes, first = 0, minute
        minutes += 1
        reached = minute - first >= needed if mode == 'streak' else minutes >= needed
        if reached:
            payload = _signal(rule, guild_id, member_id, {**facts, 'start': first}, minute * 60)
            if payload['dedupeKey'] not in self.sent:
                if len(self.sent) >= 50_000:
                    self.sent.clear()
                self.sent.add(payload['dedupeKey'])
                out.append(payload)
            if mode == 'total':
                minutes = 0
        self.counts[ident] = [facts['day'], minutes, first, minute]
