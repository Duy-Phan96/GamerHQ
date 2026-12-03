"""GET-only RC6 Event Manager recovery preview; injected by the owner tool.

No Gateway, lifecycle, SQL writes, claim release, ACL updates or public content.
Uses the existing acceptance REST adapter and the actual installed Host models.
"""
import asyncio
import json
import os
from pathlib import Path

import aiohttp
import discord
from discord.http import Route

from database import db
from hosts.gamerhq.event_recovery import STAGING_BOT, STAGING_GUILD, DATABASE, _RecoverySession, fingerprint
from tools.tenant_acceptance_collect import ReadOnlyDiscord, preview_client


async def collect():
    if Path(db.DB_PATH).resolve() != DATABASE or DATABASE.is_symlink():
        raise ValueError('STAGING_DATABASE_REQUIRED')
    token = os.environ.get('DISCORD_TOKEN')
    if not token:
        raise ValueError('CREDENTIAL_UNAVAILABLE')
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20), trust_env=False) as http:
        rest = ReadOnlyDiscord(http, token, STAGING_BOT, (STAGING_GUILD,))
        identity = await rest.request(Route('GET', '/users/@me'))
        if identity.get('id') != str(STAGING_BOT) or identity.get('bot') is not True:
            raise ValueError('BOT_IDENTITY_REJECTED')
        rest.guild_id = STAGING_GUILD
        payload = await rest.request(Route('GET', '/guilds/{guild_id}', guild_id=STAGING_GUILD))
        if payload.get('id') != str(STAGING_GUILD):
            raise ValueError('GUILD_IDENTITY_REJECTED')
        rest.owner_id = int(payload['owner_id'])
        roles = await rest.request(Route('GET', '/guilds/{guild_id}/roles', guild_id=STAGING_GUILD))
        channels = await rest.request(Route('GET', '/guilds/{guild_id}/channels', guild_id=STAGING_GUILD))
        if len(roles) > 300 or len(channels) > 600 or any(
                str(c.get('guild_id', STAGING_GUILD)) != str(STAGING_GUILD) for c in channels):
            raise ValueError('GUILD_INVENTORY_REJECTED')
        rest.channels = {int(c['id']) for c in channels}
        bot = await rest.request(Route('GET', '/guilds/{guild_id}/members/{user_id}',
                                      guild_id=STAGING_GUILD, user_id=STAGING_BOT))
        client = preview_client()
        client.http.request = rest.request
        client._connection.user = discord.ClientUser(state=client._connection, data=identity)
        guild = discord.Guild(data={**payload, 'roles': roles, 'channels': channels, 'members': [bot]},
                              state=client._connection)
        with db.read_only(), db.connect() as conn:
            candidates = conn.execute("SELECT resource_key FROM skill_managed_resources WHERE guild_id=? "
                "AND skill_id='event-manager' AND kind='text' AND json_extract(state_json,'$.synchronizationPending')=1 LIMIT 2",
                (STAGING_GUILD,)).fetchall()
            events = conn.execute("SELECT storage_key,value_json FROM skill_storage WHERE guild_id=? "
                "AND skill_id='event-manager' AND storage_key LIKE 'event.v2:%' ORDER BY storage_key LIMIT 101", (STAGING_GUILD,)).fetchall()
            claims = {r[0] for r in conn.execute("SELECT storage_key FROM skill_storage WHERE guild_id=? "
                "AND skill_id='event-manager' AND storage_key LIKE 'effect.v1:%' LIMIT 101", (STAGING_GUILD,))}
            if len(events) > 100 or len(claims) > 100:
                raise ValueError('EVENT_PREVIEW_BUDGET_EXCEEDED')
            raw = conn.execute('SELECT value FROM settings WHERE key=?',
                               (f'skill_resources:{STAGING_GUILD}:event-manager',)).fetchone()
            policy = json.loads(raw[0]) if raw else {}
            jobs = conn.execute("SELECT failure_count,last_run_at,last_error_code,lease_until FROM skill_jobs "
                                "WHERE guild_id=? AND skill_id='event-manager'", (STAGING_GUILD,)).fetchall()
        reasons = []
        for key, raw in events:
            event = json.loads(raw)
            flags = []
            if event.get('config', {}).get('visibility') == 'public' and policy.get('allowPublic') is not True:
                flags.append('PUBLIC_POLICY_DENIED_BY_CURRENT_SOURCE')
            if 'effect.v1:' + event['id'] in claims:
                flags.append('INTERRUPTED_EFFECT_CLAIM_REQUIRES_QUIESCENCE')
            if flags:
                reasons.append({'eventHash': fingerprint(key), 'reasons': flags})
        # A first exception from any event can mask later errors in Skill.tick().
        # These are source predicates, not a reconstruction of historical traces.
        result = {'state': 'EVENT_RECOVERY_PREVIEW', 'pendingResources': len(candidates),
                  'effectClaims': len(claims), 'sourceFindings': reasons,
                  'scheduler': [{'failureCount': r[0], 'lastSuccessfulRun': r[1],
                                 'lastError': r[2] if r[2] in {'InvalidHostOperationError', 'ManagementConflictError'} else 'OTHER_OR_NONE',
                                 'leaseUntil': r[3]} for r in jobs],
                  'databaseChanged': False, 'discordResourcesChanged': False,
                  'gatewayChanged': False, 'productionChanged': False, 'applyAuthorized': False}
        if len(candidates) != 1 or not candidates[0][0].startswith('event:'):
            result.update(state='EVENT_RECOVERY_PREVIEW_REJECTED', reason='UNIQUE_PENDING_EVENT_REQUIRED')
            return result
        event_id = candidates[0][0].removeprefix('event:')
        try:
            with db.read_only():
                plan = await _RecoverySession(None, guild).preview(event_id)
            result.update(plan=plan, planHash=fingerprint(plan), quiescenceVerified=False)
        except ValueError as error:
            from hosts.gamerhq.event_recovery import RecoveryRejected
            if not isinstance(error, RecoveryRejected):
                raise
            result.update(state='EVENT_RECOVERY_PREVIEW_REJECTED', reason=str(error))
        return result


def main():
    return asyncio.run(collect())
