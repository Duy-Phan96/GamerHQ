"""Own colour and title on the member card, from rank Master (owner 2026-12-31).

Titles come from this fixed list, so nobody can put free text on a public card.
Stored as ``member_card_style:<guild>:<member>`` = {"title": key, "color": key}.
"""
import json

import discord

from database import db
from services import rank_perks

TITLES = {
    'night-owl': '🦉 Night Owl', 'early-bird': '🌅 Early Bird', 'boss-slayer': '⚔️ Boss Slayer',
    'monster-hunter': '🏹 Monster Hunter', 'party-starter': '🎉 Party Starter', 'team-player': '🤝 Team Player',
    'lone-wolf': '🐺 Lone Wolf', 'loot-goblin': '💰 Loot Goblin', 'speedrunner': '💨 Speedrunner',
    'completionist': '💯 Completionist', 'strategist': '♟️ Strategist', 'clutch-player': '🎯 Clutch Player',
    'cozy-gamer': '☕ Cozy Gamer', 'retro-gamer': '🕹️ Retro Gamer', 'world-builder': '🧱 World Builder',
    'explorer': '🧭 Explorer', 'support-main': '💚 Support Main', 'tank': '🛡️ Born Tank',
    'voice-legend': '🎙️ Voice Regular', 'dragon-tamer': '🐉 Dragon Tamer',
}
COLORS = {
    'red': ('🔴 Red', 0xE74C3C), 'orange': ('🟠 Orange', 0xE67E22), 'yellow': ('🟡 Yellow', 0xF1C40F),
    'green': ('🟢 Green', 0x2ECC71), 'blue': ('🔵 Blue', 0x3498DB), 'purple': ('🟣 Purple', 0x9B59B6),
    'pink': ('🌸 Pink', 0xFF7AB6), 'turquoise': ('🧊 Turquoise', 0x1ABC9C), 'white': ('⚪ White', 0xF5F5F5),
    'brown': ('🟤 Brown', 0x8D5A34),
}


def key(guild_id, member_id):
    return f'member_card_style:{guild_id}:{member_id}'


def load(guild_id, member_id):
    """The stored choice; anything unknown (an older list) is left out."""
    try:
        stored = json.loads(db.get_setting(key(guild_id, member_id)) or '{}')
    except (TypeError, ValueError):
        return {}
    stored = stored if isinstance(stored, dict) else {}
    return {name: stored[name] for name, known in (('title', TITLES), ('color', COLORS)) if stored.get(name) in known}


def choose(member, **choice):
    """Save a title or colour; None takes it off."""
    if not rank_perks.has(member, rank_perks.MASTER):
        raise ValueError('Your own colour and title come with the rank **Master**.')
    for name, value in choice.items():
        if value is not None and value not in {'title': TITLES, 'color': COLORS}[name]:
            raise ValueError('Please pick one from the list.')
    style = {name: value for name, value in {**load(member.guild.id, member.id), **choice}.items() if value}
    db.set_setting(key(member.guild.id, member.id), json.dumps(style, sort_keys=True))
    return style


def apply(embed, member):
    style = load(member.guild.id, member.id)
    if not style or not rank_perks.has(member, rank_perks.MASTER):
        return
    if 'title' in style:
        embed.title = TITLES[style['title']]
    if 'color' in style:
        embed.colour = discord.Colour(COLORS[style['color']][1])
