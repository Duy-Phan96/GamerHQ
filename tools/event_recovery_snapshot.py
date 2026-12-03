"""Shared, read-only snapshot contract for Event Manager recovery (stdlib only)."""
from contextlib import closing
import hashlib
import json
import re
import time

MAX_DOMAIN_ROWS = 5000
MAX_DOMAIN_BYTES = 8 * 1024 * 1024
VOICE_REVIEW_MARGIN = 600


class RecoveryRejected(ValueError):
    pass


def _check_voice_occurrence(occurrence, config, *, now, voice_lead):
    """Match 0.1.2 current_session's end-time predicate for scheduled rows.

    Expired scheduled rows are not candidates for ensure_voice. An active row,
    unknown schema, or any persisted voice binding still fails closed.
    """
    if occurrence.get('voice'):
        raise RecoveryRejected('VOICE_EFFECT_OCCURRENCE_BINDING')
    status, start = occurrence.get('status'), occurrence.get('startAt')
    if status not in ('active', 'scheduled', 'completed', 'cancelled') or type(start) is not int:
        raise RecoveryRejected('VOICE_EFFECT_OCCURRENCE_SHAPE')
    if status == 'active':
        raise RecoveryRejected('VOICE_EFFECT_ACTIVE_OCCURRENCE')
    if status == 'scheduled':
        snapshot = occurrence.get('configSnapshot', config)
        duration = snapshot.get('durationMinutes') if isinstance(snapshot, dict) else None
        if type(duration) is not int or not 1 <= duration <= 1440:
            raise RecoveryRejected('VOICE_EFFECT_OCCURRENCE_SHAPE')
        if start + duration * 60 > now and start <= now + voice_lead * 60 + VOICE_REVIEW_MARGIN:
            raise RecoveryRejected('VOICE_EFFECT_IMMINENT_OCCURRENCE')


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def snapshot(conn, event_id, *, guild_id, skill='event-manager', max_rows=MAX_DOMAIN_ROWS, max_bytes=MAX_DOMAIN_BYTES):
    if not isinstance(event_id, str) or not re.fullmatch('[A-Za-z0-9-]{1,64}', event_id):
        raise RecoveryRejected('EVENT_ID_REJECTED')
    def value(key):
        row = conn.execute('SELECT value_json FROM skill_storage WHERE guild_id=? AND skill_id=? AND storage_key=?',
                           (guild_id, skill, key)).fetchone()
        return json.loads(row[0]) if row else None
    event = value('event.v2:' + event_id)
    claim = value('effect.v1:' + event_id)
    key = 'event:' + event_id
    if (not event or event.get('id') != event_id or event.get('resourceKey') != key
            or event.get('status') != 'active' or event.get('config', {}).get('visibility') != 'private'
            or event['config'].get('chatEnabled') is not True):
        raise RecoveryRejected('EVENT_BINDING_REJECTED')
    # Voice configuration is not itself a live voice effect. Only an idle,
    # unbound case is eligible; Apply additionally requires a deny-voice port.
    voice_enabled = event['config'].get('voiceEnabled') is True
    now = int(time.time())
    voice_lead = event['config'].get('voiceOpenLeadMinutes')
    if voice_lead is None:
        voice_lead = event['config'].get('voiceLeadMinutes', 15)
    if voice_enabled and (type(voice_lead) is not int or not 0 <= voice_lead <= 120):
        raise RecoveryRejected('VOICE_EFFECT_LEAD_INVALID')
    row = conn.execute('SELECT kind,state_json,lease_until FROM skill_managed_resources '
                       'WHERE guild_id=? AND skill_id=? AND resource_key=?', (guild_id, skill, key)).fetchone()
    if not row or row[0] != 'text':
        raise RecoveryRejected('RESOURCE_BINDING_REJECTED')
    state = json.loads(row[1])
    chat = event.get('chat') or {}
    if (str(state.get('channelId')) != chat.get('channelId')
            or str(state.get('messageId')) != chat.get('messageId') or chat.get('resourceKey') != key
            or not state.get('channelId') or not state.get('messageId') or not state.get('marker')
            or any(state.get(flag) for flag in ('creating', 'messagePending', 'retiring'))):
        raise RecoveryRejected('RESOURCE_BINDING_REJECTED')
    if row[2] > int(time.time()) or conn.execute('SELECT 1 FROM skill_jobs WHERE guild_id=? AND skill_id=? '
            'AND lease_until>?', (guild_id, skill, int(time.time()))).fetchone():
        raise RecoveryRejected('ACTIVE_LEASE_REJECTED')
    policy_row = conn.execute('SELECT value FROM settings WHERE key=?',
                              (f'skill_resources:{guild_id}:{skill}',)).fetchone()
    policy = json.loads(policy_row[0]) if policy_row else {}
    mappings = conn.execute('SELECT resource_key FROM skill_managed_resources WHERE guild_id=? AND skill_id=? '
            "AND (json_extract(state_json,'$.channelId')=? OR json_extract(state_json,'$.messageId')=?)",
            (guild_id, skill, state['channelId'], state['messageId'])).fetchall()
    if len(mappings) != 1 or mappings[0][0] != key or not policy.get('categoryId'):
        raise RecoveryRejected('AMBIGUOUS_RESOURCE_BINDING')
    if claim is not None and (set(claim) != {'token', 'startedAt'} or not isinstance(claim['token'], str)
            or type(claim['startedAt']) is not int or state.get('synchronizationPending') is not True):
        raise RecoveryRejected('CLAIM_SHAPE_REJECTED')
    # Bind this tenant's Skill domain, including roster/history/occurrences.
    # Stream within a hard budget: preview runs beside the real Host and
    # must not materialize an entire runtime database in container memory.
    domain = hashlib.sha256()
    size = 0
    with closing(conn.execute('SELECT * FROM skill_storage WHERE guild_id=? AND skill_id=? '
            'ORDER BY storage_key LIMIT ?', (guild_id, skill, max_rows + 1))) as rows:
        for count, storage_row in enumerate(rows, 1):
            encoded = json.dumps(tuple(storage_row), separators=(',', ':'), allow_nan=False).encode()
            size += len(encoded)
            if count > max_rows or size > max_bytes:
                raise RecoveryRejected('DOMAIN_PREVIEW_BUDGET_EXCEEDED')
            domain.update(encoded); domain.update(b'\n')
            if storage_row[2].startswith('occurrence.v2:' + event_id + ':'):
                occurrence = json.loads(storage_row[3])
                if occurrence.get('voice'):
                    raise RecoveryRejected('VOICE_EFFECT_OCCURRENCE_BINDING')
                if voice_enabled:
                    _check_voice_occurrence(occurrence, event['config'], now=now, voice_lead=voice_lead)
    voice_rows = []
    if voice_enabled:
        prefix = 'voice:' + event_id + ':'
        for voice_row in conn.execute('SELECT resource_key,kind,state_json,lease_until FROM skill_managed_resources '
                'WHERE guild_id=? AND skill_id=? AND substr(resource_key,1,?)=? ORDER BY resource_key LIMIT ?',
                (guild_id, skill, len(prefix), prefix, max_rows + 1)):
            voice = json.loads(voice_row[2])
            if len(voice_rows) >= max_rows or voice_row[1] != 'voice':
                raise RecoveryRejected('VOICE_EFFECT_RESOURCE_SHAPE')
            if voice_row[3] > now:
                raise RecoveryRejected('VOICE_EFFECT_RESOURCE_LEASED')
            if voice.get('channelId') or voice.get('messageId'):
                raise RecoveryRejected('VOICE_EFFECT_RESOURCE_BOUND')
            if voice.get('reserved') is not False:
                raise RecoveryRejected('VOICE_EFFECT_RESOURCE_RESERVED')
            if any(voice.get(flag) for flag in ('creating', 'messagePending', 'synchronizationPending', 'retiring')):
                raise RecoveryRejected('VOICE_EFFECT_RESOURCE_PENDING')
            voice_rows.append(fingerprint(tuple(voice_row)))
    return {'event': event, 'claim': claim, 'resource': state, 'policy': policy, 'domain': domain.hexdigest(),
            'idleVoiceRows': voice_rows}

