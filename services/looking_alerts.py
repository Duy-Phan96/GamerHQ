"""Messages on the phone when somebody looks for players in one of the receiver's games.

The app registers a phone (``PUT /public/v1/me/looking-alerts``); the bot sends straight through
Google's Firebase Cloud Messaging (owner 2026-12-31). Off until the server has the key in
``GAMERHQ_FCM_SERVICE_ACCOUNT``. Only for searches started with ``informed``: the member read
first who learns about it. A message names the game and the ID of the member card, never a person.

Stored per phone: member ID, token, language and the time of the last call. Deleted when the
member turns it off, leaves, or asks for deletion, when Google reports the phone as gone, and
after ``KEEP`` without a call. Limits (owner 2026-12-30) are kept in memory only.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import time

import aiohttp
import discord
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

import config
from database import db

log = logging.getLogger(__name__)
SIGN_IN = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
PLATFORMS = ("android",)
MAX_TOKEN = 4096
KEEP = 60 * 86400
PHONES = 10  # per member; the one unused for longest goes first
PARALLEL = 10
ROUND_GAP = 4 * 3600  # per member and game
RECEIVER_GAP = 30 * 60
RECEIVER_DAY = 5
# The app shows the same words (docs/player-search.md in gamerhq-app).
TEXTS = {
    "en": ("Someone is looking for players: {game}", "Tap to see who it is."),
    "de": ("Jemand sucht Mitspieler: {game}", "Tippe hier, um zu sehen, wer es ist."),
    "fr": ("Quelqu’un cherche des joueurs : {game}", "Touche pour voir qui c’est."),
    "es": ("Alguien busca gente para jugar: {game}", "Toca para ver quién es."),
    "pt": ("Alguém procura gente para jogar: {game}", "Toque para ver quem é."),
    "it": ("Qualcuno cerca giocatori: {game}", "Tocca per vedere chi è."),
    "pl": ("Ktoś szuka graczy: {game}", "Dotknij, aby zobaczyć, kto to."),
    "tr": ("Biri oyuncu arıyor: {game}", "Kim olduğunu görmek için dokun."),
    "vi": ("Có người đang tìm người chơi: {game}", "Chạm để xem đó là ai."),
}
_rounds = {}    # (guild, member, game) -> time of the last round
_received = {}  # (guild, member) -> times of the last day
_signed_in = {}  # access token of Google, about an hour
_tasks = set()


def _key(guild_id):
    return f"looking_alerts:{guild_id}"


def _load(guild_id):
    """{member ID: {token: {language, seen}}}"""
    return json.loads(db.get_setting(_key(guild_id)) or "{}")


def _save(guild_id, phones):
    db.set_setting(_key(guild_id), json.dumps({member: tokens for member, tokens in phones.items() if tokens}))


def _drop(guild_id, tokens):
    phones = _load(guild_id)
    if any(token in owned for owned in phones.values() for token in tokens):
        _save(guild_id, {member: {token: entry for token, entry in owned.items() if token not in tokens}
                         for member, owned in phones.items()})


def register(member, token, on, language):
    """A phone belongs to whoever sent its token last."""
    _drop(member.guild.id, {token})
    if not on:
        return
    phones = _load(member.guild.id)
    owned = phones.setdefault(str(member.id), {})
    owned[token] = {"language": language if language in TEXTS else "en", "seen": int(time.time())}
    for old in sorted(owned, key=lambda item: owned[item]["seen"])[:-PHONES]:
        del owned[old]
    _save(member.guild.id, phones)


def forget(guild_id, member_id):
    phones = _load(guild_id)
    if phones.pop(str(member_id), None) is not None:
        _save(guild_id, phones)


async def forget_departed(guild):
    """Members who left while the bot was offline; only Discord's own answer counts."""
    for who in _load(guild.id):
        if guild.get_member(int(who)) is None:
            try:
                await guild.fetch_member(int(who))
            except discord.NotFound as error:
                if error.code != 10007:
                    raise
                forget(guild.id, who)


def _clean_limits(now):
    for key in [key for key, at in _rounds.items() if now - at >= ROUND_GAP]:
        del _rounds[key]
    for key, times in list(_received.items()):
        _received[key] = [at for at in times if now - at < 86400]
        if not _received[key]:
            del _received[key]


def _messages(member, game, until, card, now):
    """One message per phone of everyone else with this game who is not over the limit."""
    guild, role_id, found = member.guild, int(game["role_id"]), []
    for who, tokens in _load(guild.id).items():
        receiver, key = guild.get_member(int(who)), (guild.id, int(who))
        times = _received.get(key, [])
        if (receiver is None or receiver.id == member.id or role_id not in {role.id for role in receiver.roles}
                or len(times) >= RECEIVER_DAY or (times and now - times[-1] < RECEIVER_GAP)):
            continue
        fresh = {token: entry for token, entry in tokens.items() if now - entry["seen"] < KEEP}
        if not fresh:
            continue
        _received.setdefault(key, []).append(now)
        for token, entry in fresh.items():
            title, body = TEXTS[entry["language"]]
            # Everything in "data", as expo-notifications in the app expects it: "message" is the text
            # and "body" the content for the tap. Google wants strings only.
            found.append({"token": token, "android": {"priority": "HIGH", "ttl": f"{max(1, int(until - now))}s"},
                          "data": {"channelId": "player-searches", "title": title.format(game=game["name"]), "message": body,
                                   "body": json.dumps({"type": "player-search", "card": card})}})
    return found


def started(member, game, until, card):
    """Tell the others with this game; sending goes on in the background. Returns the number of phones."""
    now, key = time.time(), (member.guild.id, member.id, game["id"])
    _clean_limits(now)
    if key in _rounds or not available():
        return 0
    _rounds[key] = now
    messages = _messages(member, game, until, card, now)
    if messages:
        task = asyncio.create_task(_send(member.guild.id, messages))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    return len(messages)


def _key_file():
    """The Google service account from the environment, or None while phone messages are not set up."""
    raw = config.FCM_SERVICE_ACCOUNT
    if not raw:
        return None
    try:
        account = json.loads(base64.b64decode(raw, validate=True))
        if all(isinstance(account[name], str) and account[name] for name in ("project_id", "client_email", "private_key")):
            return account
    except (ValueError, KeyError, TypeError):
        pass
    log.error("GAMERHQ_FCM_SERVICE_ACCOUNT is not a service account key in base64")  # never the value
    return None


def available():
    return _key_file() is not None


def _assertion(account, now):
    """Signed sign-in for Google (OAuth 2.0 for service accounts), valid for an hour."""
    def encode(value):
        return base64.urlsafe_b64encode(value).rstrip(b"=")
    claims = {"iss": account["client_email"], "scope": SCOPE, "aud": SIGN_IN, "iat": int(now), "exp": int(now) + 3600}
    unsigned = b".".join(encode(json.dumps(part).encode()) for part in ({"alg": "RS256", "typ": "JWT"}, claims))
    key = serialization.load_pem_private_key(account["private_key"].encode(), password=None)
    return (unsigned + b"." + encode(key.sign(unsigned, padding.PKCS1v15(), hashes.SHA256()))).decode()


async def _request(session, url, **options):
    """(status, answer) or None. Repeats only what Google certainly did not accept."""
    for wait in (2, 6, None):
        try:
            async with session.post(url, allow_redirects=False, **options) as response:
                if response.status != 429 and response.status < 500:
                    return response.status, await response.json()
                log.warning("Google refused a request for now status=%s", response.status)
        except aiohttp.ClientConnectorError:
            log.warning("Google is not reachable")
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
            log.warning("Answer of Google unclear error=%s", type(error).__name__)
            return None
        if wait:
            await asyncio.sleep(wait)
    return None


async def _access(session, account):
    now = time.time()
    if _signed_in.get("account") != account["client_email"] or _signed_in["until"] <= now:
        answer = await _request(session, SIGN_IN, data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": _assertion(account, now)})
        if answer is None or answer[0] != 200 or not answer[1].get("access_token"):
            log.warning("Sign-in for phone messages failed status=%s", answer and answer[0])
            return None
        _signed_in.update(account=account["client_email"], token=answer[1]["access_token"],
                          until=now + int(answer[1].get("expires_in", 3600)) - 300)
    return _signed_in["token"]


def _unregistered(answer):
    details = (answer.get("error") or {}).get("details") or []
    return any(isinstance(item, dict) and item.get("errorCode") == "UNREGISTERED" for item in details)


async def _send(guild_id, messages):
    """One request per phone; phones Google no longer knows are deleted."""
    account = _key_file()
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
        access = await _access(session, account)
        if access is None:
            return
        url, lanes = f"https://fcm.googleapis.com/v1/projects/{account['project_id']}/messages:send", asyncio.Semaphore(PARALLEL)

        async def one(message):
            async with lanes:
                return await _request(session, url, json={"message": message}, headers={"Authorization": f"Bearer {access}"})
        answers = await asyncio.gather(*map(one, messages))
    gone = {message["token"] for message, answer in zip(messages, answers)
            if answer and answer[0] != 200 and _unregistered(answer[1])}
    if gone:
        _drop(guild_id, gone)
    if any(answer and answer[0] == 401 for answer in answers):
        _signed_in.clear()  # the next round signs in again
    failed = sum(answer is None or answer[0] != 200 for answer in answers) - len(gone)
    if failed:
        log.warning("Search alerts not sent guild=%s phones=%s", guild_id, failed)


async def sync(guild):
    """Remove phones without contact for ``KEEP``."""
    now = time.time()
    old = {token for tokens in _load(guild.id).values() for token, entry in tokens.items() if now - entry["seen"] >= KEEP}
    if old:
        _drop(guild.id, old)
