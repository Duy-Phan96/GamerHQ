"""🎲 MINIGAMES → #monster-hunt (owner 2026-12-24): the community beats monster cards together.

One monster at a time, rank F to SSS, the stronger the rarer. Every member can hit it
once an hour (button or ``/hit``); the damage is random and grows a little with
the member's rank. When it falls, everyone who hit it gets the same XP and a new monster
appears after a random break. A monster nobody beats in time gets away and the next one
takes its place. Nobody loses anything and nobody is pinged.

Adventures (owner 2026-12-29): a member can send their hunter away for 3 to 24 hours. It
cannot hit until it is back, but brings XP and maybe a potion (next hit counts double)
or a net (the monster stays an hour longer).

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

POTION, NET = 'potion', 'net'
ITEM_COOLDOWN = 3600  # per member and item
NET_SECONDS = 3600


@dataclass(frozen=True)
class Adventure:
    xp: int
    potion: int  # chance in percent
    net: int


# By hours. The same per hour for every length, so calling a long trip back is never better than a short one.
ADVENTURES = {3: Adventure(5, 10, 6), 6: Adventure(10, 20, 12), 12: Adventure(20, 40, 24), 24: Adventure(40, 80, 48)}
# The longest way home after calling the hunter back early (owner 2026-12-29).
WAY_HOME = 1800


@dataclass(frozen=True)
class MonsterRank:
    chance: int  # percent, all ranks together 100
    health: tuple[int, int]
    xp: int
    colour: int


RANKS = {
    'F': MonsterRank(30, (12, 18), 10, 0x6F8579),
    'E': MonsterRank(22, (20, 30), 15, 0x3F9464),
    'D': MonsterRank(17, (35, 45), 25, 0x2C8F97),
    'C': MonsterRank(12, (55, 70), 40, 0x3A7BCB),
    'B': MonsterRank(8, (80, 100), 60, 0x6558D6),
    'A': MonsterRank(5, (120, 150), 90, 0x9A45C9),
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
    Monster('tilt-toad', 'Tilt Toad', 'E', 'One lost round and it croaks all night.'),
    Monster('spam-bat', 'Spam Bat', 'E', 'You have 99 new messages. All from it.'),
    Monster('popup-imp', 'Popup Imp', 'E', 'Close it and two more appear.'),
    Monster('autocorrect-parrot', 'Autocorrect Parrot', 'E', 'Repeats everything you never said.'),
    Monster('low-battery-bug', 'Low Battery Bug', 'E', 'One percent left and still running.'),
    Monster('afk-sloth', 'AFK Sloth', 'E', 'Be right back, it said. That was Tuesday.'),
    Monster('loading-turtle', 'Loading Turtle', 'E', 'Almost there. Please wait.'),
    Monster('queue-crab', 'Queue Crab', 'D', 'Always one place ahead of you in the queue.'),
    Monster('cooldown-golem', 'Cooldown Golem', 'D', 'Slow, heavy and never ready when you are.'),
    Monster('rubberband-eel', 'Rubberband Eel', 'D', 'You hit it. It was already somewhere else.'),
    Monster('salty-cactus', 'Salty Cactus', 'D', 'Lost once and never let it go.'),
    Monster('open-mic-walrus', 'Open Mic Walrus', 'D', 'Everyone can hear it eating.'),
    Monster('captcha-robot', 'Captcha Robot', 'D', 'Swears it is not a robot.'),
    Monster('glitch-fox', 'Glitch Fox', 'C', 'Half of it is in another room.'),
    Monster('camper-spider', 'Camper Spider', 'C', 'Has not left this corner since launch day.'),
    Monster('rage-boar', 'Rage Boar', 'C', 'Broke three controllers this week.'),
    Monster('backseat-raven', 'Backseat Raven', 'C', 'Knows better. Always. From behind you.'),
    Monster('password-mummy', 'Password Mummy', 'C', 'Cursed to reset it every thirty days.'),
    Monster('phishing-angler', 'Phishing Angler', 'C', 'You have won! Just come a little closer.'),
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
    ``back`` [hours, XP, items, early] of a trip not shown yet,
    ``bag`` item counts, ``used`` last use per item, ``strong`` a potion waits for the next hit.
    """
    state = dict(monster=None, next_at=0, hits={}, rewards=[], away={}, back={}, bag={}, used={}, strong=[])
    try:
        stored = json.loads(db.get_setting(state_key(guild)) or '{}')
    except ValueError:
        stored = {}
    if isinstance(stored, dict):
        state.update({key: value for key, value in stored.items() if key in state})
    if state['monster'] and state['monster'].get('key') not in BY_KEY:
        state['monster'] = None  # Removed from the game by an update.
    return state


def save(guild, state):
    db.set_setting(state_key(guild), json.dumps(state))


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
    rank = rng.choices(list(RANKS), weights=[item.chance for item in RANKS.values()])[0]
    last = state['monster']['key'] if state['monster'] else None
    chosen = rng.choice([m for m in MONSTERS if m.rank == rank and m.key != last])
    health = rng.randint(*RANKS[rank].health)
    state['monster'] = dict(key=chosen.key, at=int(now), hp=health, max=health, hunters={}, last=[],
                            message=0, posted=0, stale=False, until=int(now) + stay(rng),
                            # The card of a monster that got away goes once the new one is posted.
                            fled=before.get('key', ''), old_card=before.get('message') or before.get('old_card', 0))
    return chosen


def damage_range(step):
    """Bronze (0) 1–6, Silver 2–7, Gold 3–8 … Legend 8–13."""
    return BASE_DAMAGE[0] + step, BASE_DAMAGE[1] + step


def strike(state, member_id, step, now, rng=random):
    """One hit by a member. Returns (result, damage or time of the next hit)."""
    if str(member_id) in state['away']:
        return AWAY, state['away'][str(member_id)][0]
    if not alive(state) or escaped(state, now):
        return NO_MONSTER, state['next_at']
    member, now = str(member_id), int(now)
    ready = state['hits'].get(member, 0) + COOLDOWN
    if ready > now:
        return RESTING, ready
    monster = state['monster']
    damage, health = rng.randint(*damage_range(step)), monster['hp']
    strong = member in state['strong']
    if strong:
        damage *= 2
        state['strong'].remove(member)
    state['hits'] = {key: at for key, at in state['hits'].items() if at + COOLDOWN > now}
    state['hits'][member] = now
    monster['hp'] = max(0, monster['hp'] - damage)
    monster['hunters'][member] = monster['hunters'].get(member, 0) + damage
    monster['last'] = [[member, damage, strong], *monster['last']][:LAST_HITS]
    monster['stale'] = True
    state['rewards'].append(dict(key=f'hit:{now}', xp=HIT_XP, at=now, members=[member]))
    if monster['hp']:
        return HIT, damage
    state['next_at'] = now + rng.randint(BREAK_MINUTES[0] * 60, BREAK_MINUTES[1] * 60)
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
        trip = ADVENTURES.get(hours) or ADVENTURES[min(ADVENTURES)]
        whole = hours * 3600
        gone = early[0] if early else whole
        # XP and chances are rounded down to whole numbers.
        xp = trip.xp * gone // whole
        found = [item for item, chance in ((POTION, trip.potion), (NET, trip.net))
                 if rng.randrange(100) < chance * gone // whole]
        bag = state['bag'].setdefault(member, {})
        for item in found:
            bag[item] = bag.get(item, 0) + 1
        state['back'][member] = [hours, xp, found, bool(early)]
        if xp:
            state['rewards'].append(dict(key=f'adventure:{until}', xp=xp, at=int(now), members=[member]))
    return bool(due) or shortened


def use(state, member_id, item, now):
    """Use a potion or a net. Returns (used, text for the member)."""
    member, now = str(member_id), int(now)
    label = ITEMS[item]
    if member in state['away']:
        return False, 'Your hunter is on an adventure and took the bag along.'
    if not state['bag'].get(member, {}).get(item):
        return False, f'You have no {label} left. Adventures sometimes bring one back.'
    ready = state['used'].get(item, {}).get(member, 0) + ITEM_COOLDOWN
    if ready > now:
        return False, f'You can use the next {label} <t:{ready}:R>.'
    if item == POTION and member in state['strong']:
        return False, 'A potion is already waiting for your next hit.'
    if item == NET and (not alive(state) or escaped(state, now)):
        return False, 'No monster is here right now. Keep your net for the next one.'
    state['bag'][member][item] -= 1
    recent = {key: at for key, at in state['used'].get(item, {}).items() if at + ITEM_COOLDOWN > now}
    state['used'][item] = {**recent, member: now}
    if item == POTION:
        state['strong'].append(member)
        return True, '🧪 Your next hit counts **double**.'
    monster = state['monster']
    monster.update(until=monster['until'] + NET_SECONDS, nets=monster.get('nets', 0) + 1, stale=True)
    return True, f"🕸️ **{BY_KEY[monster['key']].name}** stays 1 hour longer. It gets away <t:{monster['until']}:R>."


def rank_step(ladder, role_ids):
    """How many ranks a member stands above the first one; 0 without a rank role."""
    ranks = [rank for rank in ladder if not rank.step]
    return max((index for index, rank in enumerate(ranks) if rank.role_id in role_ids), default=0)


# ---------------------------------------------------------------- texts

ITEMS = {POTION: '🧪 Potion', NET: '🕸️ Net'}

def intro_text():
    low, high = (RANKS[rank].xp for rank in ('F', 'SSS'))
    *some, longest = ADVENTURES
    hours = f"{', '.join(map(str, some))} or {longest}"
    return (
        f'{HEADER}\n'
        'Monsters show up here at random times. Beat them together!\n\n'
        '**How it works**\n'
        '• Press **Hit** on the card or use `/hit` in this channel, once **every hour**.\n'
        f'• Your damage is random: **{BASE_DAMAGE[0]}–{BASE_DAMAGE[1]}** as Bronze, 1 more with every rank '
        '(Silver 2–7, Gold 3–8 and so on).\n'
        f'• Every hit gives **{HIT_XP} XP**. When the monster falls, **everyone who hit it** gets the same XP on top. '
        'One hit is enough.\n'
        '• A monster stays for 2 to 3 hours; the card counts down. If nobody beats it in time, it gets away without XP '
        'and a new one takes its place.\n'
        f'• Soon after a win, a new one appears. Monsters go from rank **F** ({low} XP) to **SSS** ({high} XP); '
        'the stronger, the rarer.\n\n'
        '**Adventures**\n'
        f'• Press **Adventure & Bag** to send your hunter away for {hours} hours. It cannot hit until it is back.\n'
        '• It brings back XP and with luck an item. The longer the trip, the more XP and the better the chance.\n'
        '• You can call it back early. The way home takes as long as it was gone, at most 30 minutes. '
        'It brings only the share of the trip it made.\n'
        '• 🧪 **Potion**: your next hit counts double. 🕸️ **Net**: the monster stays 1 hour longer. '
        'You can use each once an hour.\n\n'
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
                f"🗡️ <@{member}> **{damage}**{' 🧪' if any(strong) else ''}"
                for member, damage, *strong in monster['last']))
        embed.set_footer(text='Press Hit or use /hit, once every hour.')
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


def result_text(state, result, value):
    """The private answer to one hit."""
    if result == NO_MONSTER:
        return '🌿 No monster is here right now. The next one appears soon.'
    if result == AWAY:
        return f'🧭 Your hunter is on an adventure and cannot hit. It is back <t:{value}:R>.'
    if result == RESTING:
        return f'⏳ You need a short rest. Your next hit is ready <t:{value}:R>.'
    monster, details = state['monster'], BY_KEY[state['monster']['key']]
    if result == DEFEATED:
        return (f'🏆 You hit **{details.name}** for **{value}** and it falls! Everyone who took part gets '
                f'**+{RANKS[details.rank].xp} XP**, and you get {HIT_XP} XP for the hit. A new monster appears soon.')
    ready = max(state['hits'].values(), default=0) + COOLDOWN
    return (f"🗡️ You hit **{details.name}** for **{value}**. {monster['hp']} of {monster['max']} HP left. **+{HIT_XP} XP**\n"
            f'Your next hit is ready <t:{ready}:R>.')


def returned_text(state, member_id):
    """What the last adventure brought, told once; empty when there is nothing new."""
    trip = state['back'].pop(str(member_id), None)
    if trip is None:
        return ''
    hours, xp, found, early = trip
    way = 'early' if early else f'from {hours} hours of adventure'
    items = ' and '.join(f'1 {ITEMS[item]}' for item in found) or 'no item this time'
    return f'🏕️ Your hunter is back {way}: **+{xp} XP**, {items}.'


def bag_text(state, member_id, note=''):
    """The private Adventure & Bag screen."""
    member = str(member_id)
    bag, away = state['bag'].get(member, {}), state['away'].get(member)
    parts = ['## 🎒 Adventure & Bag']
    parts += [line for line in (returned_text(state, member), note) if line]
    if away:
        where = 'on the way home' if len(away) > 2 else 'on an adventure'
        parts.append(f'🧭 Your hunter is {where} and back <t:{away[0]}:R>. No hits and no items until then.')
        if len(away) == 2:
            parts.append('-# **Call Back**: the way home takes as long as it was gone, at most 30 minutes. It then has only '
                         'the share of the XP and of the item chances for that time, rounded down.')
    else:
        parts.append('🏠 Your hunter is here and ready.')
    parts.append('**Bag:** ' + ' · '.join(f'{label} × {bag.get(item, 0)}' for item, label in ITEMS.items()))
    if member in state['strong']:
        parts.append('🧪 A potion is active: your next hit counts double.')
    if not away:
        parts.append('\n**Send your hunter on an adventure**')
        parts += [f'• **{hours} hours**: +{trip.xp} XP · 🧪 {trip.potion}% · 🕸️ {trip.net}%'
                  for hours, trip in ADVENTURES.items()]
        parts.append('-# It leaves at once and cannot hit on the way. Called back early, it brings less.')
    return '\n'.join(parts)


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
