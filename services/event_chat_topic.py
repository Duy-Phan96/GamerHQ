"""The channel description of Event Manager's private event chats.

A new channel is created with the internal ownership marker, so it can be found
again when its creation was interrupted. Once its ID is stored, that ID is the
ownership and the refresh replaces the marker with ``TOPIC``, which members read.

RC67 and later accept both descriptions; a rollback to RC66 or older does not.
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
