import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from hosts.gamerhq.skill_host import GamerHQSkillAudit, CapabilityPermissions


class ProgressionAuditTests(unittest.IsolatedAsyncioTestCase):
    async def test_raw_progression_and_generic_milestone_notices_do_not_spam_server_log(self):
        adapter = GamerHQSkillAudit(guild=SimpleNamespace(id=1), skill_id="progression",
            permissions=CapabilityPermissions(("audit.write",)))
        with patch("services.server_log_service.emit",new=AsyncMock(return_value=True)) as emit:
            for action in ("progression.xp.awarded","progression.signal.recorded","progression.achievement.unlocked"):
                await adapter.write(action=action,target="7",metadata={"xp":5})
            emit.assert_not_awaited()
            await adapter.write(action="progression.config.updated",target="progression")
            emit.assert_awaited_once()
