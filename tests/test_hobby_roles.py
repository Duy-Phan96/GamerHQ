import unittest

from services import community_forums
from services.role_panel_service import panel_groups
from services.role_service import HOBBY_GROUP, ROLE_GROUPS


class HobbyRoleTests(unittest.TestCase):
    def test_hobby_roles_are_opt_in_in_interests_panel(self):
        self.assertIn(HOBBY_GROUP, panel_groups('🔔 Interests & Notifications'))
        buttons = sum(len(ROLE_GROUPS[g]) for g in panel_groups('🔔 Interests & Notifications'))
        self.assertLessEqual(buttons, 25)  # Discord view limit

    def test_hobby_roles_match_forum_topics(self):
        tags = {label for label, _ in community_forums.TAGS['hobbies']} - {'Other'}
        self.assertEqual({option.label for option in ROLE_GROUPS[HOBBY_GROUP]}, tags)
        keys = [option.key for group in ROLE_GROUPS.values() for option in group]
        self.assertEqual(len(keys), len(set(keys)))
