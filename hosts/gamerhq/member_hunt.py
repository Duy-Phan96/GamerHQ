"""Monster Hunt for the app: the monster of #monster-hunt and one hit, by the same rules as in Discord.

Only for members who can open the channel. No member IDs; a member who hid their card
appears without a name. Adventures, knives, nets and the history stay in Discord for now.
"""
from __future__ import annotations

import logging
import time

from cogs import monster_hunt as game
from hosts.gamerhq.public_api import Refused
from services import monster_hunt, rank_perks, website_consent

log = logging.getLogger(__name__)
REFUSED = {
    monster_hunt.RESTING: ("resting", "You need a short rest."),
    monster_hunt.NO_MONSTER: ("no_monster", "No monster is here right now."),
    monster_hunt.AWAY: ("away", "Your hunter is on an adventure."),
}


def _channel(guild, member):
    target = monster_hunt.channel(guild)
    if target is None or not target.permissions_for(member).view_channel:
        raise Refused(409, "hunt_off", "Monster Hunt is not open for you.")
    return target


def _monster(guild, member, state):
    monster = state["monster"]
    details = monster_hunt.BY_KEY[monster["key"]]
    hidden = {other.id for other in website_consent.members(website_consent.CARD_HIDDEN, guild)}

    def name(ident):
        found = guild.get_member(ident)
        return None if found is None or (found.id in hidden and found.id != member.id) else found.display_name
    return {
        "key": details.key, "name": details.name, "rank": details.rank, "line": details.line,
        "health": monster["hp"], "maxHealth": monster["max"], "reward": monster_hunt.RANKS[details.rank].xp,
        "hunters": len(monster["hunters"]),
        "lastHits": [{"name": name(int(ident)), "damage": damage, "isMe": int(ident) == member.id}
                     for ident, damage, *_ in monster["last"]],
        "leavesAt": monster.get("until") or None if monster_hunt.alive(state) else None,
    }


class Hunt:
    def __init__(self, bot):
        self.bot = bot

    async def read(self, guild, member, _body=None):
        target = _channel(guild, member)
        now, own = time.time(), str(member.id)
        state = monster_hunt.load(guild)  # Only read: the minute loop moves the game on.
        shown = state["monster"] is not None and not monster_hunt.escaped(state, now)
        ready = monster_hunt.ready_at(state, own, now, rank_perks.hits_per_hour(member))
        back = state["away"].get(own, (0,))[0]
        return {
            "monster": _monster(guild, member, state) if shown else None,
            "nextAt": state["next_at"] if shown and not monster_hunt.alive(state) else None,
            "readyAt": ready if ready > now else None,
            "hitsPerHour": rank_perks.hits_per_hour(member),
            "awayUntil": back if back > now else None,
            "url": f"https://discord.com/channels/{guild.id}/{target.id}",
        }

    async def hit(self, guild, member, body):
        if body != {}:
            raise Refused(400, "invalid", "This change is not valid.")
        _channel(guild, member)
        outcome = await game.strike(self.bot, guild, member, tell_adventure=False)
        if not outcome.landed:
            raise Refused(409, *REFUSED[outcome.result])
        try:
            await game.after_hit(self.bot, guild, member.id)
        except Exception as error:
            # The hit counts already; the minute loop repeats the card and the XP.
            log.warning("Hit from the app not finished guild=%s (%s)", guild.id, type(error).__name__)
        return {"hunt": await self.read(guild, member), "damage": outcome.value, "xp": monster_hunt.HIT_XP,
                "defeated": outcome.result == monster_hunt.DEFEATED}
