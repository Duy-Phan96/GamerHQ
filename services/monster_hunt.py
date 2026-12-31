"""🎲 MINIGAMES → #monster-hunt (owner 2026-12-24): the community beats monster cards together.

One monster at a time, rank F to SSS, the stronger the rarer. Every member can hit it
once an hour (button or ``/hit``); the damage is random and grows a little with
the member's rank. When it falls, everyone who hit it gets the same XP and a new monster
appears after a random break. A monster nobody beats in time gets away and the next one
takes its place. Nobody loses anything and nobody is pinged.

Adventures (owner 2026-12-29, simpler since 2026-12-30): a member can send their hunter
away for 1 to 12 hours. It cannot hit until it is back, but brings XP and, with an even
chance for every full hour, a throwing knife (one more hit without a wait) and a net
(the monster stays an hour longer). **History** (owner 2026-12-30) shows a member their own
last actions and the last monsters.

Rank perks (owner 2026-12-31, services/rank_perks.py): from Gold two hits per hour, from
Platinum **Call Boss** once a week: a monster of rank C or B that everyone can fight.

The Host keeps the game state in one setting per server and records the XP as units of
the ``minigames`` source through ``progression.record-activity.v1``. All names and
pictures are our own (``tools/monster_cards.py``).
"""
from __future__ import annotations

import hashlib
import json
import logging
import random
from dataclasses import dataclass
from pathlib import Path

import discord

from database import db
from services import counting, minigame_achievements
from services.progression_board import NO_DAILY_LIMIT

log = logging.getLogger(__name__)

CHANNEL = 'monster-hunt'
HEADER = '# 🐲 Monster Hunt'
HIT_ID = 'gamerhq:monster-hunt:hit'
BAG_ID = 'gamerhq:monster-hunt:bag'
ADVENTURE_ID = 'gamerhq:monster-hunt:adventure'
HISTORY_ID = 'gamerhq:monster-hunt:history'
BOSS_ID = 'gamerhq:monster-hunt:boss'
COOLDOWN = 3600
# Random break before the next monster; the beaten card counts down to it.
BREAK_MINUTES = (10, 60)
# How long any monster stays before it gets away (owner 2026-12-24: about 2 to 3 hours for all).
STAY_MINUTES = (120, 180)
# A card that chat has pushed up is posted again at the bottom, at most this often.
REPOST_AFTER = 3600
BASE_DAMAGE = (1, 6)
LAST_HITS = 5
HIT_XP = 2
SOURCE = 'minigames'
RECORD_ACTIVITY_API = 'progression.record-activity.v1'
# One unit is one XP: the monster's rank decides how many units are recorded.
SOURCE_POLICY = {'enabled': True, 'xp': 1, 'dailyCap': NO_DAILY_LIMIT}
# XP that could not be delivered (Progression off or unavailable) is tried this long.
KEEP_REWARDS = 7 * 86400
PICTURES = Path(__file__).resolve().parents[1] / 'data' / 'monsters'

HIT, DEFEATED, RESTING, NO_MONSTER, AWAY = 'hit', 'defeated', 'resting', 'no-monster', 'away'

# Call Boss: once a week per member, one waiting boss at a time.
BOSS_RANKS = ('C', 'B')
BOSS_COOLDOWN = 7 * 86400

KNIFE, NET = 'knife', 'net'
NET_COOLDOWN = 3600  # per member; knives have none (owner 2026-12-30)
NET_SECONDS = 3600


# Hours (owner 2026-12-30). Every hour is worth the same, so the length is only a matter of taste.
ADVENTURES = (1, 3, 6, 12)
TRIP_XP = 2  # per hour
ITEM_CHANCE = 50  # percent, for each item and every full hour
# The longest way home after calling the hunter back early (owner 2026-12-29).
WAY_HOME = 1800
# History: own actions per member, forgotten after a while, and the last monsters of the server.
HISTORY_ACTIONS, HISTORY_MONSTERS = 10, 5
HISTORY_KEEP = 30 * 86400


@dataclass(frozen=True)
class MonsterRank:
    chance: int  # percent, all ranks together 100
    health: tuple[int, int]
    xp: int
    colour: int


RANKS = {
    'F': MonsterRank(31, (12, 18), 10, 0x6F8579),
    'E': MonsterRank(22, (20, 30), 15, 0x3F9464),
    'D': MonsterRank(18, (35, 45), 25, 0x2C8F97),
    'C': MonsterRank(13, (55, 70), 40, 0x3A7BCB),
    'B': MonsterRank(6, (80, 100), 60, 0x6558D6),
    'A': MonsterRank(4, (120, 150), 90, 0x9A45C9),
    'S': MonsterRank(3, (170, 210), 130, 0xD43A74),
    'SS': MonsterRank(2, (240, 280), 200, 0xE3561F),
    'SSS': MonsterRank(1, (330, 400), 300, 0xE0A013),
}


@dataclass(frozen=True)
class Monster:
    key: str
    name: str
    rank: str
    line: str


# The common ranks have the most monsters, so they do not repeat too soon (owner 2026-12-24).
MONSTERS = (
    Monster('lag-snail', 'Lag Snail', 'F', 'It moved. Three seconds ago.'),
    Monster('crumb-goblin', 'Crumb Goblin', 'F', 'Lives under your keyboard and never pays rent.'),
    Monster('cable-worm', 'Cable Worm', 'F', 'Ties knots in every cable you own.'),
    Monster('pixel-blob', 'Pixel Blob', 'F', 'Sixteen colours and very proud of it.'),
    Monster('lost-sock', 'Lost Sock', 'F', 'Its partner logged off years ago.'),
    Monster('burnt-toast', 'Burnt Toast', 'F', 'Forgotten during one quick round.'),
    Monster('dust-moth', 'Dust Moth', 'F', 'Moved into your PC case last winter.'),
    Monster('mute-mushroom', 'Mute Mushroom', 'F', 'Has been talking for ten minutes. On mute.'),
    Monster('sticky-note', 'Sticky Note', 'F', 'Says "do it tomorrow". Has said so since March.'),
    Monster('crumpled-can', 'Crumpled Can', 'F', 'Rolls under your desk every single night.'),
    Monster('tilt-toad', 'Tilt Toad', 'E', 'One lost round and it croaks all night.'),
    Monster('spam-bat', 'Spam Bat', 'E', 'You have 99 new messages. All from it.'),
    Monster('popup-imp', 'Popup Imp', 'E', 'Close it and two more appear.'),
    Monster('autocorrect-parrot', 'Autocorrect Parrot', 'E', 'Repeats everything you never said.'),
    Monster('low-battery-bug', 'Low Battery Bug', 'E', 'One percent left and still running.'),
    Monster('afk-sloth', 'AFK Sloth', 'E', 'Be right back, it said. That was Tuesday.'),
    Monster('loading-turtle', 'Loading Turtle', 'E', 'Almost there. Please wait.'),
    Monster('double-click-mouse', 'Double Click Mouse', 'E', 'You clicked once. It disagrees.'),
    Monster('notification-bee', 'Notification Bee', 'E', 'Buzzes again the moment you look away.'),
    Monster('queue-crab', 'Queue Crab', 'D', 'Always one place ahead of you in the queue.'),
    Monster('cooldown-golem', 'Cooldown Golem', 'D', 'Slow, heavy and never ready when you are.'),
    Monster('rubberband-eel', 'Rubberband Eel', 'D', 'You hit it. It was already somewhere else.'),
    Monster('salty-cactus', 'Salty Cactus', 'D', 'Lost once and never let it go.'),
    Monster('open-mic-walrus', 'Open Mic Walrus', 'D', 'Everyone can hear it eating.'),
    Monster('captcha-robot', 'Captcha Robot', 'D', 'Swears it is not a robot.'),
    Monster('ping-hedgehog', 'Ping Hedgehog', 'D', 'Every spike is another 100 ms.'),
    Monster('loot-chest', 'Hungry Loot Chest', 'D', 'It opens you.'),
    Monster('glitch-fox', 'Glitch Fox', 'C', 'Half of it is in another room.'),
    Monster('camper-spider', 'Camper Spider', 'C', 'Has not left this corner since launch day.'),
    Monster('rage-boar', 'Rage Boar', 'C', 'Broke three controllers this week.'),
    Monster('backseat-raven', 'Backseat Raven', 'C', 'Knows better. Always. From behind you.'),
    Monster('password-mummy', 'Password Mummy', 'C', 'Cursed to reset it every thirty days.'),
    Monster('phishing-angler', 'Phishing Angler', 'C', 'You have won! Just come a little closer.'),
    Monster('alarm-rooster', 'Alarm Rooster', 'C', 'Five more minutes? Not with this one.'),
    Monster('newbie-shark', 'Newbie Shark', 'C', 'Says it is new here. Look at the fin.'),
    Monster('crash-wolf', 'Crash Wolf', 'B', 'Howls right before you save.'),
    Monster('overheat-salamander', 'Overheat Salamander', 'B', 'Sleeps on graphics cards.'),
    Monster('grind-ogre', 'Grind Ogre', 'B', 'Has swung this hammer ten thousand times.'),
    Monster('memory-leak-jelly', 'Memory Leak Jelly', 'B', 'Grows a little every hour. Restart helps.'),
    Monster('spoiler-yeti', 'Spoiler Yeti', 'B', 'Tells everyone how it ends.'),
    Monster('firewall-wyvern', 'Firewall Wyvern', 'A', 'Nothing gets past it. Not even friends.'),
    Monster('blackout-owl', 'Blackout Owl', 'A', 'When it blinks, the lights go out.'),
    Monster('desync-hydra', 'Desync Hydra', 'A', 'Three heads, three different versions of the fight.'),
    Monster('trojan-rhino', 'Trojan Rhino', 'A', 'A lovely gift. Better not look inside.'),
    Monster('paywall-gargoyle', 'Paywall Gargoyle', 'A', 'You may read the first two lines.'),
    Monster('bluescreen-kraken', 'Bluescreen Kraken', 'S', 'It drags whole evenings into the deep.'),
    Monster('server-titan', 'Server Titan', 'S', 'Down for maintenance. Until now.'),
    Monster('midnight-reaper', 'Midnight Reaper', 'S', 'Comes for everyone who said "one more round".'),
    Monster('subscription-vampire', 'Subscription Vampire', 'S', 'A free trial, then a small bite every month.'),
    Monster('zero-day-dragon', 'Zero Day Dragon', 'SS', 'Nobody saw it coming.'),
    Monster('packet-leviathan', 'Packet Leviathan', 'SS', 'It swallows every packet that gets lost.'),
    Monster('error-sphinx', 'Error Sphinx', 'SS', 'Its riddle has no answer. Only a code.'),
    Monster('legacy-mammoth', 'Legacy Mammoth', 'SS', 'Older than every manual. Nobody dares to remove it.'),
    Monster('last-update', 'The Last Update', 'SSS', 'Stuck at 99 percent since the beginning of time.'),
    Monster('infinity-loop', 'Infinity Loop', 'SSS', 'It ends where it begins, and it begins again.'),
    Monster('unpatched-one', 'The Unpatched One', 'SSS', 'Every bug that was never fixed, in one body.'),
)
BY_KEY = {monster.key: monster for monster in MONSTERS}


# ---------------------------------------------------------------- state

def state_key(guild):
    return f'monster_hunt_state:{guild.id}'


def message_key(guild):
    return f'monster_hunt_message:{guild.id}'


def hash_key(guild):
    return f'monster_hunt_hash:{guild.id}'


def load(guild):
    """The monster (kept after its defeat until the next one), last hit per member, undelivered XP.

    Per member: ``away`` [back at, hours] and after calling back the seconds it was gone,
    ``back`` [hours, XP, item counts, early] of a trip not shown yet,
    ``bag`` item counts, ``used`` last use per item with a wait,
    ``log`` the last actions, newest first: [time, kind, details …].
    ``past`` are the last monsters, newest first.
    ``earlier`` is the hit before the last one, for members with two hits per hour.
    ``boss`` is the member whose called boss comes next, ``bosses`` the last call per member.
    """
    state = dict(monster=None, next_at=0, hits={}, rewards=[], away={}, back={}, bag={}, used={}, log={}, past=[],
                 earlier={}, boss='', bosses={})
    try:
        stored = json.loads(db.get_setting(state_key(guild)) or '{}')
    except ValueError:
        stored = {}
    if isinstance(stored, dict):
        state.update({key: value for key, value in stored.items() if key in state})
    if state['monster'] and state['monster'].get('key') not in BY_KEY:
        state['monster'] = None  # Removed from the game by an update.
    if isinstance(stored, dict) and 'strong' in stored:
        _potions_to_knives(state, stored['strong'])
    if state['monster'] and 'bosses' not in stored:
        state['monster']['stale'] = True  # An older card gets the Call Boss button.
    return state


def _potions_to_knives(state, strong):
    """Until RC75 there were potions: every one, also one already drunk, becomes a throwing knife."""
    for bag in state['bag'].values():
        if 'potion' in bag:
            bag[KNIFE] = bag.get(KNIFE, 0) + bag.pop('potion')
    for member in strong:
        bag = state['bag'].setdefault(member, {})
        bag[KNIFE] = bag.get(KNIFE, 0) + 1
    for trip in state['back'].values():
        trip[2] = {KNIFE if item == 'potion' else item: 1 for item in trip[2]}
    state['used'].pop('potion', None)
    if state['monster']:
        state['monster']['stale'] = True  # The card gets its new buttons.


def save(guild, state):
    db.set_setting(state_key(guild), json.dumps(state))


def _remember(state, member, at, kind, *details):
    """One line for the member's History."""
    state['log'] = {key: entries for key, entries in state['log'].items() if entries[0][0] + HISTORY_KEEP > at}
    state['log'][member] = [[int(at), kind, *details], *state['log'].get(member, [])][:HISTORY_ACTIONS]


def _monster_gone(state, at, *, beaten):
    monster = state['monster']
    entry = dict(key=monster['key'], at=int(at), beaten=beaten, hunters=list(monster['hunters']))
    state['past'] = [entry, *state['past']][:HISTORY_MONSTERS]


def alive(state):
    return bool(state['monster'] and state['monster']['hp'] > 0)


def stay(rng=random):
    return rng.randint(STAY_MINUTES[0] * 60, STAY_MINUTES[1] * 60)


def escaped(state, now):
    """True when the time of a living monster is over."""
    return alive(state) and 0 < state['monster'].get('until', 0) <= now


def appear(state, now, rng=random):
    """Put a random monster into ``state``; never the same one twice in a row."""
    before = state['monster'] if escaped(state, now) else {}
    if before:
        _monster_gone(state, before['until'], beaten=False)
    caller, state['boss'] = state['boss'], ''
    ranks = BOSS_RANKS if caller else tuple(RANKS)
    rank = rng.choices(ranks, weights=[RANKS[item].chance for item in ranks])[0]
    last = state['monster']['key'] if state['monster'] else None
    chosen = rng.choice([m for m in MONSTERS if m.rank == rank and m.key != last])
    health = rng.randint(*RANKS[rank].health)
    state['monster'] = dict(key=chosen.key, at=int(now), hp=health, max=health, hunters={}, last=[],
                            message=0, posted=0, stale=False, until=int(now) + stay(rng),
                            # The card of a monster that got away goes once the new one is posted.
                            fled=before.get('key', ''), old_card=before.get('message') or before.get('old_card', 0))
    if caller:
        state['monster']['caller'] = caller
    return chosen


def call_boss(state, member_id, now):
    """A boss for everyone. Returns (called, text for the member)."""
    member, now = str(member_id), int(now)
    ready = state['bosses'].get(member, 0) + BOSS_COOLDOWN
    if ready > now:
        return False, f'📯 You already called a boss this week. The next call is ready <t:{ready}:R>.'
    if state['boss']:
        return False, '📯 Another boss is already on its way. Try again when it is here.'
    state['bosses'] = {key: at for key, at in state['bosses'].items() if at + BOSS_COOLDOWN > now}
    state['bosses'][member], state['boss'] = now, member
    if alive(state) and not escaped(state, now):
        return True, '📯 Your boss heard you! It comes as soon as the current monster is gone.'
    state['next_at'] = now
    return True, '📯 Your boss heard you! It arrives within a minute.'


def damage_range(step):
    """Bronze (0) 1–6, Silver 2–7, Gold 3–8 … Legend 8–13."""
    return BASE_DAMAGE[0] + step, BASE_DAMAGE[1] + step


def ready_at(state, member_id, now, per_hour=1):
    """When the member can hit again; not later than ``now`` means at once."""
    member = str(member_id)
    ready = state['hits'].get(member, 0) + COOLDOWN
    return state['earlier'].get(member, 0) + COOLDOWN if per_hour > 1 and ready > now else ready


def strike(state, member_id, step, now, rng=random, per_hour=1):
    """One hit by a member. Returns (result, damage or time of the next hit)."""
    if str(member_id) in state['away']:
        return AWAY, state['away'][str(member_id)][0]
    if not alive(state) or escaped(state, now):
        return NO_MONSTER, state['next_at']
    member, now = str(member_id), int(now)
    ready = ready_at(state, member, now, per_hour)
    if ready > now:
        return RESTING, ready
    for times in ('hits', 'earlier'):
        state[times] = {key: at for key, at in state[times].items() if at + COOLDOWN > now}
    before = state['hits'].get(member)
    if before:
        state['earlier'][member] = before
    state['hits'][member] = now
    # Two hits in the same second are two rewards.
    return _land(state, member, step, now, rng, f'hit:{now}' + (':2' if before == now else ''))


def _land(state, member, step, now, rng, key, *, knife=False):
    monster = state['monster']
    damage, health = rng.randint(*damage_range(step)), monster['hp']
    monster['hp'] = max(0, monster['hp'] - damage)
    monster['hunters'][member] = monster['hunters'].get(member, 0) + damage
    monster['last'] = [[member, damage, knife], *monster['last']][:LAST_HITS]
    monster['stale'] = True
    state['rewards'].append(dict(key=key, xp=HIT_XP, at=now, members=[member]))
    _remember(state, member, now, KNIFE if knife else HIT, monster['key'], damage, not monster['hp'])
    if monster['hp']:
        return HIT, damage
    _monster_gone(state, now, beaten=True)
    state['next_at'] = now if state['boss'] else now + rng.randint(BREAK_MINUTES[0] * 60, BREAK_MINUTES[1] * 60)
    rank = BY_KEY[monster['key']].rank
    state['rewards'].append(dict(key=f"{monster['at']}:{monster['key']}", xp=RANKS[rank].xp,
                                 at=now, members=list(monster['hunters']),
                                 **minigame_achievements.last_hit_facts(monster, rank, damage, health, now)))
    return DEFEATED, damage


def depart(state, member_id, hours, now):
    """Send a hunter away; False when it is already on the road."""
    member = str(member_id)
    if member in state['away']:
        return False
    state['away'][member] = [int(now) + hours * 3600, hours]
    state['back'].pop(member, None)
    return True


def call_back(state, member_id, now):
    """The hunter turns around, with the share of the trip it made.

    The way home takes as long as it was gone, at most 30 minutes.
    """
    trip = state['away'].get(str(member_id))
    if trip is None or len(trip) > 2:
        return False
    gone = max(0, int(now) - (trip[0] - trip[1] * 3600))
    way = min(gone, WAY_HOME)
    if trip[0] - now <= way:
        return False
    state['away'][str(member_id)] = [int(now) + way, trip[1], gone]
    return True


def settle(state, now, rng=random):
    """Bring home every hunter whose time is over, with XP and maybe items. True when something changed."""
    shortened = False
    for trip in state['away'].values():
        # Called back before the way home depended on the time gone (RC73: always 30 minutes).
        if len(trip) > 2 and trip[0] - int(now) > trip[2]:
            trip[0] = int(now) + trip[2]
            shortened = True
    due = [(member, *trip) for member, trip in state['away'].items() if trip[0] <= now]
    for member, until, hours, *early in due:
        del state['away'][member]
        gone = early[0] if early else hours * 3600
        # XP is rounded down, and only full hours can bring items.
        xp = TRIP_XP * gone // 3600
        found = {item: sum(rng.randrange(100) < ITEM_CHANCE for _ in range(gone // 3600)) for item in ITEMS}
        found = {item: count for item, count in found.items() if count}
        bag = state['bag'].setdefault(member, {})
        for item, count in found.items():
            bag[item] = bag.get(item, 0) + count
        state['back'][member] = [hours, xp, found, bool(early)]
        _remember(state, member, until, 'trip', hours, xp, found, bool(early))
        if xp:
            state['rewards'].append(dict(key=f'adventure:{until}', xp=xp, at=int(now), members=[member]))
    return bool(due) or shortened


def _take(state, member, item, now):
    """Why ``item`` cannot be used now; empty after taking one out of the bag."""
    if member in state['away']:
        return 'Your hunter is on an adventure and took the bag along.'
    if not state['bag'].get(member, {}).get(item):
        return f'You have no {ITEMS[item]} left. Adventures bring new ones.'
    if not alive(state) or escaped(state, now):
        return f'No monster is here right now. Keep your {ITEMS[item]} for the next one.'
    ready = state['used'].get(item, {}).get(member, 0) + NET_COOLDOWN if item == NET else 0
    if ready > now:
        return f'You can use the next {ITEMS[item]} <t:{ready}:R>.'
    state['bag'][member][item] -= 1
    return ''


def throw_knife(state, member_id, step, now, rng=random):
    """One more hit without waiting; the hourly hit stays untouched. Returns (landed, text for the member)."""
    member, now = str(member_id), int(now)
    refused = _take(state, member, KNIFE, now)
    if refused:
        return False, refused
    # The number of knives left keeps two throws in the same second apart.
    key = f"knife:{now}:{state['bag'][member][KNIFE]}"
    result, damage = _land(state, member, step, now, rng, key, knife=True)
    return True, landed_text(state, result, damage, '🔪')


def throw_net(state, member_id, now):
    """The monster stays an hour longer. Returns (used, text for the member)."""
    member, now = str(member_id), int(now)
    refused = _take(state, member, NET, now)
    if refused:
        return False, refused
    recent = {key: at for key, at in state['used'].get(NET, {}).items() if at + NET_COOLDOWN > now}
    state['used'][NET] = {**recent, member: now}
    monster = state['monster']
    monster.update(until=monster['until'] + NET_SECONDS, nets=monster.get('nets', 0) + 1, stale=True)
    _remember(state, member, now, NET, monster['key'])
    return True, f"🕸️ **{BY_KEY[monster['key']].name}** stays 1 hour longer. It gets away <t:{monster['until']}:R>."


def rank_step(ladder, role_ids):
    """How many ranks a member stands above the first one; 0 without a rank role."""
    ranks = [rank for rank in ladder if not rank.step]
    return max((index for index, rank in enumerate(ranks) if rank.role_id in role_ids), default=0)


# ---------------------------------------------------------------- texts

ITEMS = {KNIFE: '🔪 Throwing Knife', NET: '🕸️ Net'}


def _count(item, count):
    return f"{count} {ITEMS[item]}{'' if count == 1 else 's'}".replace('Knifes', 'Knives')


def hours_text(hours):
    return f"{hours} hour{'' if hours == 1 else 's'}"


def intro_text():
    low, high = (RANKS[rank].xp for rank in ('F', 'SSS'))
    *some, longest = ADVENTURES
    hours = f"{', '.join(map(str, some))} or {longest}"
    return (
        f'{HEADER}\n'
        'Monsters show up here at random times. Beat them together!\n\n'
        '**How it works**\n'
        '• Press **Hit** on the card or use `/hit` in this channel, once **every hour**, **twice from Gold**.\n'
        f'• Your damage is random: **{BASE_DAMAGE[0]}–{BASE_DAMAGE[1]}** as Bronze, 1 more with every rank '
        '(Silver 2–7, Gold 3–8 and so on).\n'
        f'• Every hit gives **{HIT_XP} XP**. When the monster falls, **everyone who hit it** gets the same XP on top. '
        'One hit is enough.\n'
        '• A monster stays for 2 to 3 hours; the card counts down. If nobody beats it in time, it gets away without XP '
        'and a new one takes its place.\n'
        f'• Soon after a win, a new one appears. Monsters go from rank **F** ({low} XP) to **SSS** ({high} XP); '
        'the stronger, the rarer.\n'
        '• 📯 **Call Boss** (from Platinum, once a week): a monster of rank C or B comes next, for everyone.\n\n'
        '**Adventures**\n'
        f'• Press **Adventure** to send your hunter away for {hours} hours. It cannot hit until it is back.\n'
        f'• Every hour brings **{TRIP_XP} XP**, a **{ITEM_CHANCE}%** chance for a knife and '
        f'a **{ITEM_CHANCE}%** chance for a net.\n'
        '• You can call it back early. The way home takes as long as it was gone, at most 30 minutes. '
        'It brings only the share of the trip it made.\n'
        '• Your items are in the **Bag**. 🔪 **Throwing Knife**: one more hit at once, as often as you have knives. '
        '🕸️ **Net**: the monster stays 1 hour longer, once an hour.\n'
        '• **History** shows your last hits, adventures and items, and the last monsters.\n\n'
        '-# Chatting is welcome. The card comes back down when it gets buried.'
    )


def health_bar(health, maximum, width=10):  # longer bars wrap on phones
    filled = 0 if health <= 0 else max(1, round(width * health / maximum))
    return '🟥' * filled + '⬛' * (width - filled)


def card(state):
    """The embed for the current monster, alive or beaten."""
    monster, details = state['monster'], BY_KEY[state['monster']['key']]
    rank = RANKS[details.rank]
    hunters = sorted(monster['hunters'].items(), key=lambda item: -item[1])
    if alive(state):
        text = (f"*{details.line}*\n\n{health_bar(monster['hp'], monster['max'])}\n"
                f"❤️ **{monster['hp']}** / {monster['max']} HP")
        if monster.get('caller'):
            text += f"\n📯 Boss called by <@{monster['caller']}>"
        if monster.get('until'):
            text += f"\n⏳ Gets away <t:{monster['until']}:R>"
        if monster.get('nets'):
            text += f"\n🕸️ Nets: {monster['nets']} (+{monster['nets']} h)"
        if monster.get('fled') in BY_KEY:
            text += f"\n\n-# {BY_KEY[monster['fled']].name} got away."
        embed = discord.Embed(title=f'{details.name} · Rank {details.rank}', colour=rank.colour, description=text)
        embed.add_field(name='Reward', value=f'+{rank.xp} XP for everyone who hits it')
        embed.add_field(name='Hunters', value=str(len(hunters)))
        if monster['last']:
            embed.add_field(name='Last hits', inline=False, value='\n'.join(
                f"🗡️ <@{member}> **{damage}**{' 🔪' if any(knife) else ''}"
                for member, damage, *knife in monster['last']))
        embed.set_footer(text='Press Hit or use /hit, once every hour (twice from Gold).')
    else:
        rows = [f'<@{member}> · {damage} damage' for member, damage in hunters[:10]]
        if len(hunters) > 10:
            rows.append(f'and {len(hunters) - 10} more')
        embed = discord.Embed(title=f'🏆 {details.name} is defeated!', colour=0x5F6673,
                              description=f"Rank {details.rank} · {monster['max']} HP\n"
                                          f'**+{rank.xp} XP** for everyone who took part:\n\n' + '\n'.join(rows)
                                          + f"\n\n⏳ Next monster <t:{state['next_at']}:R>")
    embed.set_image(url=f'attachment://{details.key}.webp')
    return embed


def result_text(state, result, value, next_hit=0):
    """The private answer to one hit; ``next_hit`` 0 means another one is ready now."""
    if result == NO_MONSTER:
        return '🌿 No monster is here right now. The next one appears soon.'
    if result == AWAY:
        return f'🧭 Your hunter is on an adventure and cannot hit. It is back <t:{value}:R>.'
    if result == RESTING:
        return f'⏳ You need a short rest. Your next hit is ready <t:{value}:R>.'
    if result == DEFEATED:
        return landed_text(state, result, value)
    more = f'Your next hit is ready <t:{next_hit}:R>.' if next_hit else 'You have another hit right now.'
    return f'{landed_text(state, result, value)}\n{more}'


def landed_text(state, result, value, icon='🗡️'):
    monster, details = state['monster'], BY_KEY[state['monster']['key']]
    if result == DEFEATED:
        return (f'🏆 You hit **{details.name}** for **{value}** and it falls! Everyone who took part gets '
                f'**+{RANKS[details.rank].xp} XP**, and you get {HIT_XP} XP for the hit. A new monster appears soon.')
    return (f"{icon} You hit **{details.name}** for **{value}**. {monster['hp']} of {monster['max']} HP left. "
            f'**+{HIT_XP} XP**')


def returned_text(state, member_id):
    """What the last adventure brought, told once; empty when there is nothing new."""
    trip = state['back'].pop(str(member_id), None)
    if trip is None:
        return ''
    hours, xp, found, early = trip
    way = 'early' if early else f'from {hours_text(hours)} of adventure'
    return f'🏕️ Your hunter is back {way}: **+{xp} XP**, {_found_text(found)}.'


def _found_text(found):
    return ' and '.join(_count(item, count) for item, count in found.items()) or 'no item this time'


def _screen(state, member, title, note):
    """The head both private screens share."""
    parts = [title, *(line for line in (returned_text(state, member), note) if line)]
    away = state['away'].get(member)
    if away:
        where = 'on the way home' if len(away) > 2 else 'on an adventure'
        parts.append(f'🧭 Your hunter is {where} and back <t:{away[0]}:R>. No hits and no items until then.')
    return parts


def adventure_text(state, member_id, note=''):
    """The private Adventure screen."""
    member = str(member_id)
    parts, away = _screen(state, member, '## 🧭 Adventure', note), state['away'].get(member)
    if not away:
        parts.append('🏠 Your hunter is here and ready. How long should it be gone?')
    parts += ['\n**Every hour on the way brings:**', f'• **{TRIP_XP} XP**',
              *(f'• **{ITEM_CHANCE}%** chance for 1 {label}' for label in ITEMS.values()),
              '\n-# It leaves at once and cannot hit or use items until it is back. '
              'What it brings goes into your **Bag**.']
    if not away or len(away) == 2:
        parts.append('-# **Call Back**: the way home takes as long as it was gone, at most 30 minutes. '
                     'Only full hours before that can bring items.')
    return '\n'.join(parts)


def bag_text(state, member_id, note=''):
    """The private Bag screen."""
    member = str(member_id)
    parts, bag = _screen(state, member, '## 🎒 Bag', note), state['bag'].get(member, {})
    parts += [f'\n{ITEMS[KNIFE]} × **{bag.get(KNIFE, 0)}**',
              f'-# One more hit at once, even while you rest: normal damage and {HIT_XP} XP. '
              'No waiting time, throw as many as you have.',
              f'\n{ITEMS[NET]} × **{bag.get(NET, 0)}**',
              '-# The monster stays 1 hour longer, so there is more time to beat it. One net per hour.',
              '\n-# Send your hunter on an **Adventure** to find more.']
    return '\n'.join(parts)


def _action_line(at, kind, *details):
    if kind == 'trip':
        hours, xp, found, early = details
        way = 'Back early' if early else f'Back from {hours_text(hours)} of adventure'
        return f'🏕️ <t:{at}:R> · {way}: **+{xp} XP**, {_found_text(found)}'
    if details[0] not in BY_KEY:
        return ''  # Removed from the game by an update.
    name = BY_KEY[details[0]].name
    if kind == NET:
        return f'🕸️ <t:{at}:R> · Net on **{name}**: 1 hour longer'
    _key, damage, beaten = details
    return f"{'🔪' if kind == KNIFE else '🗡️'} <t:{at}:R> · **{name}**: **{damage}** damage{' 🏆 last hit' if beaten else ''}"


def _past_line(entry, member):
    details = BY_KEY.get(entry['key'])
    if details is None:
        return ''
    count = len(entry['hunters'])
    text = f"<t:{entry['at']}:R> · **{details.name}** (Rank {details.rank})"
    if not entry['beaten']:
        return f'💨 {text} got away'
    own = f', you got **+{RANKS[details.rank].xp} XP**' if member in entry['hunters'] else ''
    return f"🏆 {text} beaten by {count} hunter{'' if count == 1 else 's'}{own}"


def history_text(state, member_id, note=''):
    """The private History screen. It leaves the report of a finished trip for the other screens."""
    member = str(member_id)
    actions = [line for entry in state['log'].get(member, []) if (line := _action_line(*entry))]
    past = [line for entry in state['past'] if (line := _past_line(entry, member))]
    return '\n'.join([
        '## 📜 History', *filter(None, [note]),
        '**Your hunter**', *(actions or ['Nothing yet. Press **Hit** or send your hunter on an **Adventure**.']),
        '\n**Last monsters**', *(past or ['None yet. The next one that falls or gets away shows up here.']),
        f'\n-# Your last {HISTORY_ACTIONS} actions and the last {HISTORY_MONSTERS} monsters. Only you see this.'])


# ---------------------------------------------------------------- Discord

def channel(guild):
    """The channel Apply Template created or linked; never guessed by name."""
    return counting.channel(guild, CHANNEL)


def _picture(state):
    key = state['monster']['key']
    return discord.File(PICTURES / f'{key}.webp', filename=f'{key}.webp')


async def _post(target, state, now, view, *, silent=False):
    """``view`` builds the buttons: ``view(True)`` with Hit, ``view(False)`` for a beaten monster."""
    sent = await target.send(embed=card(state), file=_picture(state), view=view(alive(state)),
                             silent=silent, allowed_mentions=discord.AllowedMentions.none())
    state['monster'].update(message=sent.id, posted=int(now), stale=False)
    old_card = state['monster'].pop('old_card', 0)
    save(target.guild, state)
    if old_card:
        await counting.delete_message(target, old_card)


async def refresh_card(target, state, now, view):
    """Show the current health on the posted card; post it again when somebody deleted it."""
    monster = state['monster']
    if monster['message']:
        try:
            await target.get_partial_message(monster['message']).edit(
                embed=card(state), view=view(alive(state)),
                allowed_mentions=discord.AllowedMentions.none())
            monster['stale'] = False
            save(target.guild, state)
            return
        except discord.NotFound:
            pass
    await _post(target, state, now, view, silent=True)


async def tick(target, now, view, rng=random):
    """The minute loop: next monster, one that got away, a card that was not updated, a card buried by chat."""
    guild = target.guild
    if not db.get_setting(message_key(guild)):
        return  # The rules come first; Apply Template posts them.
    state = load(guild)
    if alive(state) and not state['monster'].get('until'):
        # Appeared before monsters had a time limit: it gets its full time from now.
        state['monster'].update(until=int(now) + stay(rng), stale=True)
        save(guild, state)
    beaten_shown = not alive(state) and not (state['monster'] and state['monster']['stale'])
    if escaped(state, now) or (beaten_shown and state['next_at'] <= now):
        appear(state, now, rng)
        # Saved first: a failed post is repeated with the same monster.
        save(guild, state)
    monster = state['monster']
    if monster is None:
        return
    if not monster['message'] or monster['stale']:
        await refresh_card(target, state, now, view)
    elif (alive(state) and monster['posted'] + REPOST_AFTER <= now
          and target.last_message_id and target.last_message_id != monster['message']):
        old = monster['message']
        await _post(target, state, now, view, silent=True)
        await counting.delete_message(target, old)


async def _hunter(guild, member_id):
    member = guild.get_member(member_id)
    if member is not None:
        return member
    try:
        return await guild.fetch_member(member_id)
    except discord.NotFound:
        return None


async def deliver_rewards(bot, guild, now):
    """Record the XP of hits, adventures and beaten monsters. Safe to repeat: every member has one key per reward."""
    state = load(guild)
    if not state['rewards']:
        return 0
    runtime, delivered, blocked = getattr(bot, 'skill_runtime', None), 0, False
    for reward in list(state['rewards']):
        for member_id in list(reward['members']):
            blocked = runtime is None or not await _reward(bot, runtime, guild, int(member_id), reward)
            if blocked:
                break
            reward['members'].remove(member_id)
            delivered += 1
        if not reward['members'] or reward['at'] + KEEP_REWARDS < now:
            state['rewards'].remove(reward)
        if blocked:
            break
    save(guild, state)
    return delivered


async def _reward(bot, runtime, guild, member_id, reward):
    """True when nothing is left to do for this hunter."""
    from cogs.progression_activity import emit_progression_award_notice
    payload = {'memberId': member_id, 'source': SOURCE, 'units': reward['xp'], 'occurredAt': reward['at'],
               'dedupeKey': f"monster:{guild.id}:{reward['key']}:{member_id}"}
    try:
        if await _hunter(guild, member_id) is None:
            return True  # Left the server.
        response = dict(await runtime.call_management(guild_id=guild.id, skill_id='progression',
                                                      contract_id=RECORD_ACTIVITY_API, payload=payload) or {})
    except Exception as error:
        log.warning('Monster Hunt XP pending guild=%s error=%s', guild.id, type(error).__name__)
        return False
    if response.get('reason') == 'disabled':
        return False  # Apply Template adds the source; until then the XP waits.
    try:
        await emit_progression_award_notice(guild, payload, response)
    except Exception:
        log.warning('Progression award notice unavailable guild=%s', guild.id)
    return await minigame_achievements.send(
        bot, guild.id, minigame_achievements.monster_signals(guild.id, member_id, reward))


# ---------------------------------------------------------------- setup

def enabled_in(config):
    return bool(((config or {}).get('xpSources') or {}).get(SOURCE, {}).get('enabled'))


def planned_source(config):
    """Add the XP source once; an owner's later change is kept."""
    return None if SOURCE in ((config or {}).get('xpSources') or {}) else dict(SOURCE_POLICY)


async def publish(guild):
    """Create or edit the pinned rules; unchanged text costs no call."""
    from services.server_service import upsert_fixed_message
    target = channel(guild)
    if target is None:
        return False
    content = intro_text()
    digest = hashlib.sha256(content.encode()).hexdigest()
    if db.get_setting(hash_key(guild)) == digest and db.get_setting(message_key(guild)):
        return False
    await upsert_fixed_message(target, setting_key=message_key(guild), content=content, pin=True,
                               recover_match=lambda m: (m.content or '').startswith(HEADER),
                               allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(hash_key(guild), digest)
    return True


async def ensure(guild, changed, failed):
    """Apply Template step: post the rules; the first monster follows within a minute."""
    from services.server_service import ServerMessageError
    try:
        if await publish(guild):
            changed.append('[MINIGAMES] Updated the rules in #monster-hunt')
    except (discord.HTTPException, ServerMessageError):
        failed.append('[MINIGAMES] The rules in #monster-hunt could not be posted. Run Apply Template again.')
