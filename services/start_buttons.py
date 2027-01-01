"""Link buttons to the first stops, under the pinned #guide and in the welcome card (owner 2026-12-31).

New members reach everything from the first message instead of scrolling through the channel list.
"""
import discord

BUTTONS = (
    ('choose-your-games', 'Choose Games', '🎮'),
    ('choose-your-roles', 'Your Profile', '👤'),
    ('public-events', 'Join an Event', '📅'),
    ('create-event', 'Create an Event', '💡'),
    ('xp-progression', 'XP & Ranks', '🏆'),
    ('applications', 'Join as a Streamer', '🎥'),
)
# New members do not plan events yet; the FAQ helps them more (owner 2027-01-01).
WELCOME_BUTTONS = (*(button for button in BUTTONS if button[0] != 'create-event'), ('faq', 'FAQ', '❓'))


def buttons(guild, choice=BUTTONS):
    """One link button per channel this server has."""
    from services.community_structure_service import channel_link
    result = []
    for name, label, emoji in choice:
        mention = channel_link(guild, name)
        if mention.startswith('<#'):
            result.append(discord.ui.Button(label=label, emoji=emoji,
                                            url=f'https://discord.com/channels/{guild.id}/{mention[2:-1]}'))
    return result


def view(guild):
    """The buttons as a view for a normal message; None without any."""
    result = discord.ui.View(timeout=None)
    for button in buttons(guild):
        result.add_item(button)
    return result if result.children else None
