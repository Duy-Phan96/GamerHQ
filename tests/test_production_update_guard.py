"""Offline production update guard, including redaction on malformed input."""
import io
from unittest.mock import patch
import pytest
from tools.production_update_guard import permits_generic_build, main


@pytest.mark.parametrize("env,expected", [
    ({}, True),
    ({"GAMERHQ_EXTERNAL_SKILLS": ""}, True),
    ({"GAMERHQ_EXTERNAL_SKILLS": "event-manager"}, False),
    ({"GAMERHQ_EXTERNAL_SKILLS": ["event-manager"]}, False),
    (None, False),
])
def test_resolved_config_external_skill_guard(env, expected):
    assert permits_generic_build({"services": {"gamerhq": {"environment": env}}}) is expected


def test_bad_input_does_not_expose_values(capsys):
    with patch("sys.stdin", io.StringIO('synthetic-private-invalid-value')):
        assert main() == 1
    captured = capsys.readouterr()
    assert "synthetic-private-invalid-value" not in captured.err + captured.out
