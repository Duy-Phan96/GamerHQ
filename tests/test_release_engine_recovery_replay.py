"""Offline recovery regression against the existing Host controller (#528).

Only the existing synthetic backend and temporary database fixture are used.
These tests do not implement recovery, authorize execution or use a live Host.
"""

from unittest.mock import patch

import pytest

from database import db
from hosts.gamerhq.skill_update_controller import SkillUpdateController
from test_skill_update_controller import fixture, stage


class SyntheticInterruption(BaseException):
    """Simulate loss of control outside the ordinary Exception handler."""


@pytest.mark.parametrize("boundary", ["stop", "health"])
def test_interrupted_attempt_rejects_replay_after_controller_recreation(fixture, boundary):
    controller, backend, _, _, root = fixture
    attempted = stage(fixture)
    other = stage(fixture)

    def interrupted(*args, **kwargs):
        raise SyntheticInterruption()

    method = "stop" if boundary == "stop" else "healthy"
    with patch.object(backend, method, side_effect=interrupted):
        with pytest.raises(SyntheticInterruption):
            controller.apply(attempted["id"], approval="APPROVE " + attempted["id"])

    backup = root / "backups" / (attempted["id"] + ".sqlite")
    assert backup.exists() == (boundary == "health")
    saved = backup.read_bytes() if backup.exists() else None
    calls = list(backend.calls)
    reopened = SkillUpdateController(backend, backup_root=root / "backups")
    before = reopened.get(attempted["id"])
    assert before["state"] == "APPLYING"
    with pytest.raises(ValueError, match="verified READY"):
        reopened.apply(attempted["id"], approval="APPROVE " + attempted["id"])
    with pytest.raises(ValueError, match="changed after staging"):
        reopened.apply(other["id"], approval="APPROVE " + other["id"])
    assert reopened.get(attempted["id"]) == before
    assert reopened.get(other["id"])["state"] == "READY"
    assert backend.calls == calls
    assert (backup.read_bytes() if backup.exists() else None) == saved


@pytest.mark.parametrize("terminal", ["APPLIED", "ROLLED_BACK", "RECOVERY_REQUIRED"])
def test_terminal_attempt_rejects_replay_without_repeating_effects(fixture, terminal):
    controller, backend, _, _, root = fixture
    record = stage(fixture)
    ident = record["id"]
    approval = "APPROVE " + ident
    if terminal == "APPLIED":
        controller.apply(ident, approval=approval)
    else:
        backend.health = [False, True] if terminal == "ROLLED_BACK" else [False]
        backend.mutate = terminal == "RECOVERY_REQUIRED"
        with pytest.raises(ValueError, match="health"):
            controller.apply(ident, approval=approval)
    backup = root / "backups" / (ident + ".sqlite")
    saved = backup.read_bytes()
    calls = list(backend.calls)
    reopened = SkillUpdateController(backend, backup_root=root / "backups")
    before = reopened.get(ident)
    assert before["state"] == terminal
    with pytest.raises(ValueError, match="verified READY"):
        reopened.apply(ident, approval=approval)
    assert reopened.get(ident) == before
    assert backend.calls == calls
    assert backup.read_bytes() == saved
    if terminal == "RECOVERY_REQUIRED":
        assert db.get_setting("synthetic-user-data") == "new version wrote data"
