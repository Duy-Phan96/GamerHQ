"""The channel description of Event Manager's private event chats.

Until now the description was the internal ownership marker, which members read
in Discord. Ownership of a finished channel is its stored channel ID; the marker
is only needed to find a channel again whose creation was interrupted.

This release accepts both descriptions and still writes the marker. A later
release writes ``TOPIC``. Going back one release then stays possible, because
the older bot already accepts the readable text.
"""
import re

PREFIX = "skill-resource:"
TOPIC = "Private chat for this event. Plan, talk and meet up here."
NATIVE = re.compile(PREFIX + r"[0-9a-f]{48}")


def owned(topic, marker):
    """Whether a channel already matched by its stored ID still has a bot description."""
    if not isinstance(marker, str) or not marker:
        return False
    return topic == marker or (topic == TOPIC and NATIVE.fullmatch(marker) is not None)


def is_skill_topic(topic):
    """Whether a description alone marks a channel as Skill-owned."""
    return isinstance(topic, str) and (topic.startswith(PREFIX) or topic == TOPIC)
