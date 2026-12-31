"""Gaming Community forum defaults; never replace existing tags or posts."""
import hashlib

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
        ("Photography", "📷"), ("Board Games", "🎲"), ("Pets", "🐾"), ("Memes & Clips", "😂"),
        ("Other", "🌍"),
    ),
}
# Tags added after the forums were created. Apply Template adds them to an existing forum
# once; a tag staff deletes afterwards does not come back. Existing tags keep their IDs.
NEW_TAGS = {"hobbies": ("Board Games", "Pets", "Memes & Clips")}
TAG_LIMIT = 20  # Discord's limit per forum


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


DEFAULT_REACTION = "👍"
WELCOME = {
    "discussions": ("👋 Welcome to Discussions", "General Discussion",
                    "Start a topic about anything gaming or community related.\n"
                    "1. Press **New Post**, give it a clear title.\n"
                    "2. Pick a tag so others can find it.\n"
                    "3. React with 👍 to posts you like.\n\n"
                    "**Topic Idea** · get a question to start a post with.\n"
                    "**Create an Event** · say what you want to play, the event team confirms it.\n"
                    "**Submit Suggestion** · send an idea for the server to the team.\n"
                    "**Game Night Vote** · choose the game for the next game night.\n\n"
                    "Be respectful, search before posting, no spam or unauthorized promotion."),
    "hobbies": ("👋 Welcome to Hobbies", "Other",
                "Share what you enjoy besides gaming: movies, anime, music, sports, board games, pets, travel and more.\n"
                "1. Press **New Post** and pick the matching hobby tag.\n"
                "2. React with 👍 to posts you like.\n"
                "3. Just a quick picture? Use #pets, #food or #memes-and-clips.\n\n"
                "**Choose My Hobbies** · show your hobbies as roles on your profile.\n"
                "**Posts for My Hobbies** · see the active posts that match them.\n"
                "**Topic Idea** · get a question to start a post with.\n\n"
                "Be respectful and keep it friendly."),
    # Owner wish 2026-12-20: a pinned starter post in the streamers-only forum, like #hobbies.
    "streamer-lounge": ("👋 Welcome to the Streamer Lounge", "Collab",
                        "This is your space as a GamerHQ streamer. Together we grow! 🌱\n"
                        "1. Press **New Post** and pick a tag: **Setup**, **Tools**, **Growth** or **Collab**.\n"
                        "2. Share your setup, overlays, tools and tips, ask for feedback on your stream.\n"
                        "3. Find partners for collabs, raids and co-streams, and support each other's channels.\n"
                        "4. React with 👍 to posts that helped you.\n\n"
                        "Only streamers and staff see this forum. Be respectful and keep self-promotion for collabs."),
}


def welcome_key(guild, name):
    return f"forum_welcome:{guild.id}:{name}"


async def ensure_starter(guild, name, forum, changed, failed):
    """Owner repair: default reaction and one pinned bot welcome post. Idempotent.

    Existing reactions, tags, posts and custom settings are kept; the welcome
    post is created once and then only re-pinned, never duplicated.
    """
    from database import db
    if forum.default_reaction_emoji is None:
        try:
            forum = await forum.edit(default_reaction_emoji=DEFAULT_REACTION,
                                     reason="GamerHQ forum default reaction") or forum
            changed.append(f"[FORUM] Set default reaction 👍 in #{name}")
        except discord.HTTPException:
            failed.append(f"[FORUM] Default reaction for #{name} could not be set; check Manage Channels.")
    raw = db.get_setting(welcome_key(guild, name))
    thread = None
    if raw and str(raw).isdigit():
        thread = guild.get_thread(int(raw)) if hasattr(guild, "get_thread") else None
        if thread is None:
            try:
                thread = await guild.fetch_channel(int(raw))
            except discord.NotFound:
                thread = None
            except discord.HTTPException:
                failed.append(f"[FORUM] Welcome post in #{name} could not be checked; nothing created.")
                return
        if thread is not None and getattr(thread, "parent_id", None) != forum.id:
            failed.append(f"[FORUM] Stored welcome post for #{name} is elsewhere; review it. Nothing created.")
            return
    if thread is None:
        title, tag_name, content = WELCOME[name]
        tags = [t for t in forum.available_tags if not t.moderated]
        tag = next((t for t in tags if t.name.casefold() == tag_name.casefold()), tags[0] if tags else None)
        try:
            created = await forum.create_thread(name=title, content=content,
                applied_tags=[tag] if tag else [], allowed_mentions=discord.AllowedMentions.none(),
                reason="GamerHQ forum welcome post")
        except discord.HTTPException:
            failed.append(f"[FORUM] Welcome post in #{name} could not be created; check bot posting rights.")
            return
        thread = getattr(created, "thread", created)
        db.set_setting(welcome_key(guild, name), thread.id)
        changed.append(f"[FORUM] Created welcome post in #{name}")
    if not getattr(getattr(thread, "flags", None), "pinned", False):
        try:
            await thread.edit(pinned=True, reason="GamerHQ forum welcome post")
        except discord.HTTPException:
            failed.append(f"[FORUM] Welcome post in #{name} could not be pinned; GamerHQ needs Manage Threads. Owner: /server manage → Server & Structure → Host Permission Check → Review Discord Authorization.")


async def update_starter(guild, name, forum, content, view):
    """Keep the bot's own pinned welcome post current; edits only on a difference.

    Returns (message, edited), or (None, False) while no welcome post is stored.
    """
    from database import db
    raw = db.get_setting(welcome_key(guild, name))
    if not (raw and str(raw).isdecimal()):
        return None, False
    thread = guild.get_thread(int(raw)) or await guild.fetch_channel(int(raw))
    if thread.parent_id != forum.id:
        raise ServerMessageError(f"The pinned #{name} post is elsewhere; review it. Nothing was changed.")
    message = await thread.fetch_message(thread.id)  # A forum post starts with the message of the same ID.
    if message.author.id != guild.me.id:
        raise ServerMessageError(f"The pinned #{name} post is not from GamerHQ; nothing was changed.")
    shown = {child.custom_id for row in message.components for child in getattr(row, "children", ())}
    if message.content == content and shown == {item.custom_id for item in view.children}:
        return message, False
    if thread.archived:
        await thread.edit(archived=False, reason="GamerHQ forum welcome post")
    await message.edit(content=content, view=view, allowed_mentions=discord.AllowedMentions.none())
    return message, True


def managed_forum(guild, name):
    from database import db
    from services.channel_change_service import removed
    if removed(guild, name):
        return None
    raw = db.get_setting(f"managed_channel:{guild.id}:{name}")
    forum = guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
    return forum if isinstance(forum, discord.ForumChannel) else None


def _posted_key(guild, name):
    return f"forum_welcome_posted:{guild.id}:{name}"


def _fingerprint(guild, name):
    """Post ID plus current text, so a new text or a new post shows up in the preview."""
    from database import db
    digest = hashlib.sha256(WELCOME[name][2].encode()).hexdigest()[:16]
    return f"{db.get_setting(welcome_key(guild, name))}:{digest}"


def _tags_key(guild, name):
    return f"forum_new_tags:{guild.id}:{name}"


def missing_new_tags(guild, name, forum):
    """Default tags this forum has not been offered yet, in template order."""
    from database import db
    offered = set((db.get_setting(_tags_key(guild, name)) or "").split("|"))
    present = {tag.name.casefold() for tag in forum.available_tags}
    return [(label, emoji) for label, emoji in TAGS[name]
            if label in NEW_TAGS.get(name, ()) and label not in offered and label.casefold() not in present]


async def ensure_new_tags(guild, name, forum, changed, failed):
    """Add new default tags in front of "Other"; every existing tag is sent back unchanged."""
    from database import db
    new = missing_new_tags(guild, name, forum)
    if new:
        tags = list(forum.available_tags)
        if len(tags) + len(new) > TAG_LIMIT:
            failed.append(f"[FORUM] #{name} has no room for the tags {', '.join(label for label, _ in new)}; "
                          f"Discord allows {TAG_LIMIT}. Delete unused tags, then run Apply Template again.")
            return forum
        at = next((i for i, tag in enumerate(tags) if tag.name.casefold() == "other"), len(tags))
        tags[at:at] = [discord.ForumTag(name=label, emoji=emoji) for label, emoji in new]
        try:
            forum = await forum.edit(available_tags=tags, reason="GamerHQ forum tags") or forum
        except discord.HTTPException:
            failed.append(f"[FORUM] New tags in #{name} could not be added; check Manage Channels.")
            return forum
        changed.append(f"[FORUM] Added tags in #{name}: {', '.join(label for label, _ in new)}")
    if NEW_TAGS.get(name):
        db.set_setting(_tags_key(guild, name), "|".join(NEW_TAGS[name]))
    return forum


def pending(guild):
    """Read-only preview: forums whose welcome post lacks the current text and buttons."""
    from database import db
    from services import game_vote_post
    tags = [f"[FORUM] Add tags in #{name}: {', '.join(label for label, _ in new)}" for name in NEW_TAGS
            if (forum := managed_forum(guild, name)) is not None and (new := missing_new_tags(guild, name, forum))]
    return tags + [f"[FORUM] Update the pinned welcome post with buttons in #{name}" for name in TAGS
            if managed_forum(guild, name) is not None
            and db.get_setting(_posted_key(guild, name)) != _fingerprint(guild, name)] + game_vote_post.pending(guild)


async def ensure_starters(guild, changed, failed):
    from database import db
    from services import game_vote_post
    from services.forum_buttons import VIEWS
    for name in TAGS:
        forum = managed_forum(guild, name)
        if forum is None:
            continue
        forum = await ensure_new_tags(guild, name, forum, changed, failed)
        await ensure_starter(guild, name, forum, changed, failed)
        try:
            message, edited = await update_starter(guild, name, forum, WELCOME[name][2], VIEWS[name]())
        except (ServerMessageError, discord.HTTPException) as error:
            failed.append(f"[FORUM] Welcome post in #{name} could not be updated: {str(error)[:200]}")
            continue
        if message is not None:
            db.set_setting(_posted_key(guild, name), _fingerprint(guild, name))
        if edited:
            changed.append(f"[FORUM] Updated welcome post and buttons in #{name}")
    await game_vote_post.ensure(guild, changed, failed)
