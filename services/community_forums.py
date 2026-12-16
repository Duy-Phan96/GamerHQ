"""Gaming Community forum defaults; never replace existing tags or posts."""
import discord

from services.server_service import ServerMessageError

GUIDELINES = (
    "Start a conversation, share your thoughts and connect with others. "
    "Choose a relevant tag, keep discussions respectful, check existing topics "
    "before creating a new one and avoid spam or unauthorized promotion."
)
TAGS = {
    "discussions": (
        ("Gaming", "🎮"), ("General Discussion", "💬"), ("Question", "❓"),
        ("Event Ideas", "💡"), ("Recommendations", "⭐"), ("Polls", "📊"),
        ("Feedback", "💭"),
    ),
    "hobbies": (
        ("Movies & TV", "🎬"), ("Anime & Manga", "🍥"), ("Music", "🎵"),
        ("Tech & Coding", "💻"), ("Sports & Fitness", "🏋️"), ("Food & Cooking", "🍳"),
        ("Travel", "✈️"), ("Books", "📚"), ("Art & Creativity", "🎨"),
        ("Photography", "📷"), ("Other", "🌍"),
    ),
}


def creation_options(name):
    """Only for a new forum. Discord assigns the tag IDs."""
    return dict(
        topic=GUIDELINES,
        available_tags=[discord.ForumTag(name=label, emoji=emoji) for label, emoji in TAGS[name]],
        default_layout=discord.ForumLayoutType.list_view,
        default_auto_archive_duration=10080,
    )


def settings_issues(channel, name):
    """Read-only; existing custom tags, IDs and posts are never overwritten."""
    tags = {tag.name.casefold() for tag in channel.available_tags}
    missing = [label for label, _ in TAGS[name] if label.casefold() not in tags]
    issues = []
    if missing:
        issues.append("Default tags absent: " + ", ".join(missing))
    if not any(not tag.moderated for tag in channel.available_tags):
        issues.append("No member-selectable tag")
    if not channel.flags.require_tag:
        issues.append("Tag requirement disabled")
    if channel.default_layout != discord.ForumLayoutType.list_view:
        issues.append("List layout not selected")
    if channel.default_auto_archive_duration != 10080:
        issues.append("Default archive period differs from seven days")
    if not channel.topic:
        issues.append("Posting guidelines absent")
    return issues


async def require_tag(channel):
    """Add the flag only; do not edit the tag inventory or existing threads."""
    if not channel.flags.require_tag:
        if not any(not tag.moderated for tag in channel.available_tags):
            raise ServerMessageError("Forum has no member-selectable tag; review before requiring tags.")
        return await channel.edit(require_tag=True, reason="Confirmed GamerHQ forum setup")
    return channel


def creation_issue(guild):
    if "COMMUNITY" not in getattr(guild, "features", ()):
        return "Enable Discord Community before creating forum channels."
    return None
