"""One pending event area must not block every public event card (2026-12-23)."""
import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from cogs.event_manager import require_event_ready

SYNC = "Host managed-resource synchronization requires attention."


def status(health, detail="", missing=()):
    return SimpleNamespace(installed=True, enabled=True, running=True, health=health,
                           health_detail=detail, missing_capabilities=missing)


def interaction(report):
    return SimpleNamespace(guild=SimpleNamespace(id=900),
        client=SimpleNamespace(skill_runtime=SimpleNamespace(status=AsyncMock(return_value=report))))


class PendingAreaTests(unittest.TestCase):
    def run_ready(self, report, **kwargs):
        policy = json.dumps({"allowPublic": True})
        with patch("cogs.event_manager.db.get_setting", return_value=policy):
            return asyncio.run(require_event_ready(interaction(report), **kwargs))

    def test_public_card_admitted_while_one_area_sync_is_pending(self):
        self.run_ready(status("DEGRADED", SYNC), public=True)

    def test_private_actions_and_other_degradations_stay_blocked(self):
        for report, kwargs in (
            (status("DEGRADED", SYNC), {}),
            (status("DEGRADED", "Interrupted resource synchronization requires Host recovery verification."), {"public": True}),
            (status("DEGRADED", "Host resource policy requires configuration."), {"public": True}),
            (status("DEGRADED", SYNC, missing=("discord.resources.manage",)), {"public": True}),
            (status("UNAVAILABLE", SYNC), {"public": True}),
        ):
            with self.subTest(report=report, kwargs=kwargs):
                with self.assertRaisesRegex(ValueError, "not ready"):
                    self.run_ready(report, **kwargs)

    def test_public_policy_still_required(self):
        with patch("cogs.event_manager.db.get_setting", return_value=None):
            with self.assertRaisesRegex(ValueError, "not authorized"):
                asyncio.run(require_event_ready(interaction(status("DEGRADED", SYNC)), public=True))


if __name__ == "__main__":
    unittest.main()
