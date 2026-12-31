"""Buttons under the pinned welcome posts of #discussions and #hobbies (owner wish 2026-12-22).

Every answer is private to the member who pressed the button. The buttons reuse
existing forms and role settings and never post in the forum themselves.
"""
import random

import discord

POST_LIMIT = 10
# One entry per tag in community_forums.TAGS; a tag without ideas is simply never suggested.
IDEAS = {
    "discussions": {
        "Gaming": ("Which game surprised you the most this year?",
                   "Which game do you keep coming back to, and why?",
                   "What was your best comeback or clutch moment?"),
        "General Discussion": ("How did you find your gaming name?",
                               "What does your gaming setup look like?"),
        "Question": ("Which setting or trick should every beginner know in your main game?",
                     "What are you stuck on right now, and who can help?"),
        "Recommendations": ("Which co-op game would you recommend for two players?",
                            "Which free game is worth trying right now?"),
        "Event Ideas": ("Which game would you like to play in the next game night?",),
    },
    "hobbies": {
        "Movies & TV": ("Which series did you finish in one weekend?", "Which movie can you watch again and again?"),
        "Anime & Manga": ("Which anime would you recommend to someone who has never seen one?",
                          "Which manga deserves an anime?"),
        "Music": ("What are you listening to while gaming?", "Which song has been on repeat this week?"),
        "Tech & Coding": ("What are you building or tinkering with right now?",
                          "Which tool or gadget could you not live without?"),
        "Sports & Fitness": ("What does your training week look like?", "Which sport would you like to try?"),
        "Food & Cooking": ("What is your favourite snack for a long gaming night?",
                           "Which dish do you cook best? Share the recipe."),
        "Travel": ("What was your best trip so far?", "Which place is next on your list?"),
        "Books": ("Which book could you not put down?", "Which book would make a great game?"),
        "Art & Creativity": ("Show something you made recently.", "Which game has the best art style?"),
        "Photography": ("Share your favourite photo and the story behind it.",
                        "What do you like to photograph, and with which camera or phone?"),
        "Board Games": ("Which board game always ends in an argument at your table?",
                        "Which board game would you teach a beginner first?",
                        "Who wants to play a round online, and which game?"),
        "Pets": ("Introduce your pet: name, age and the funniest habit.", "Which pet would you like to have, and why?"),
        "Memes & Clips": ("Which meme describes your last gaming session?",
                          "What is the best clip you ever recorded, and what happened?"),
        "Other": ("Which hobby of yours surprises people the most?",),
    },
}


def my_hobbies(member):
    """Hobby labels (equal to the forum tags) whose managed role the member holds."""
    from services.role_service import HOBBY_GROUP, ROLE_GROUPS, preference_role
    held, found = {role.id for role in member.roles}, []
    for option in ROLE_GROUPS[HOBBY_GROUP]:
        try:
            role = preference_role(member.guild, "base", option.key)
        except ValueError:
            continue
        if role.id in held:
            found.append(option.label)
    return found


def matching_posts(guild, labels):
    """Active #hobbies posts with one of these tags, latest activity first."""
    from database import db
    from services.community_forums import managed_forum, welcome_key
    forum = managed_forum(guild, "hobbies")
    if forum is None:
        return None
    wanted, welcome = {label.casefold() for label in labels}, db.get_setting(welcome_key(guild, "hobbies"))
    posts = [thread for thread in forum.threads
             if str(thread.id) != str(welcome) and not thread.archived
             and any(tag.name.casefold() in wanted for tag in thread.applied_tags)]
    return sorted(posts, key=lambda thread: thread.last_message_id or thread.id, reverse=True)


def idea_text(name, labels=()):
    ideas = IDEAS[name]
    tag = random.choice([label for label in labels if label in ideas] or list(ideas))
    return (f"💡 **{random.choice(ideas[tag])}**\n\n"
            f"Press **New Post** at the top of the forum and pick the tag **{tag}**. "
            "Press **Topic Idea** again for another one.")


async def _private(interaction, text):
    await interaction.response.send_message(text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


def _member(interaction):
    return interaction.guild is not None and isinstance(interaction.user, discord.Member)


class DiscussionsView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Topic Idea", emoji="💡", style=discord.ButtonStyle.primary,
                       custom_id="gamerhq:forum:discussions:idea")
    async def idea(self, interaction, button):
        await _private(interaction, idea_text("discussions"))

    @discord.ui.button(label="Suggest an Event", emoji="📅", custom_id="gamerhq:forum:discussions:event")
    async def event(self, interaction, button):
        if not _member(interaction):
            return await _private(interaction, "Use this button inside the server.")
        from cogs.event_manager import open_event_request
        await open_event_request(interaction)

    @discord.ui.button(label="Submit Suggestion", emoji="📝", custom_id="gamerhq:forum:discussions:suggestion")
    async def suggestion(self, interaction, button):
        from cogs.suggestions import SuggestionModal
        await interaction.response.send_modal(SuggestionModal())

    @discord.ui.button(label="Game Night Vote", emoji="🗳️", custom_id="gamerhq:forum:discussions:game-vote")
    async def game_vote(self, interaction, button):
        from services.game_vote_post import open_picker
        await open_picker(interaction)


class HobbiesView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Choose My Hobbies", emoji="🎨", style=discord.ButtonStyle.primary,
                       custom_id="gamerhq:forum:hobbies:choose")
    async def choose(self, interaction, button):
        from cogs.roles import PreferenceEntryView
        from services.role_service import HOBBY_GROUP
        await PreferenceEntryView().open_panel(interaction, HOBBY_GROUP)

    @discord.ui.button(label="Posts for My Hobbies", emoji="🔎", custom_id="gamerhq:forum:hobbies:posts")
    async def posts(self, interaction, button):
        if not _member(interaction):
            return await _private(interaction, "Use this button inside the server.")
        labels = my_hobbies(interaction.user)
        if not labels:
            return await _private(interaction, "You have not picked a hobby yet. Press **Choose My Hobbies** first.")
        found = matching_posts(interaction.guild, labels)
        if found is None:
            return await _private(interaction, "The hobbies forum is not available right now.")
        shown = ", ".join(labels)
        if not found:
            return await _private(interaction, f"No active posts about {shown} yet. "
                                               "Press **New Post** at the top of the forum and start one.")
        lines = [f"- {thread.mention}" for thread in found[:POST_LIMIT]]
        await _private(interaction, f"**Active posts for your hobbies** ({shown})\n" + "\n".join(lines))

    @discord.ui.button(label="Topic Idea", emoji="💡", custom_id="gamerhq:forum:hobbies:idea")
    async def idea(self, interaction, button):
        labels = my_hobbies(interaction.user) if _member(interaction) else ()
        await _private(interaction, idea_text("hobbies", labels))


VIEWS = {"discussions": DiscussionsView, "hobbies": HobbiesView}
