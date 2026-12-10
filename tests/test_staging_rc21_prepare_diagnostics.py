"""Diagnostics retain only bounded exception categories and static code positions."""
import json
import sys
import types
from unittest.mock import Mock
import pytest
from tools.staging_automation import bridge
from tools import enroll_staging_rc21_prepare_diagnostics as diag


def failure():
    try:
        exec(compile("raise TypeError('secret token should never be logged')", "/private/bridge.py", "exec"))
    except TypeError as error:
        try:
            raise RuntimeError("private request body") from None
        except RuntimeError as outer:
            return outer


def test_suppressed_context_has_only_safe_coordinates():
    result=bridge.prepare_failure_evidence(failure())
    assert result==[
        {"exceptionType":"RuntimeError","frames":[]},
        {"exceptionType":"TypeError","frames":[{"file":"bridge.py","line":1}]},
    ]
    assert "secret" not in json.dumps(result) and "/private/" not in json.dumps(result)


def test_unknown_exception_category_and_cycle_are_bounded():
    class PrivateTokenName(Exception):
        pass
    error=PrivateTokenName("secret")
    error.__context__=error
    assert bridge.prepare_failure_evidence(error)==[{"exceptionType":"OtherException","frames":[]}]


def test_local_audit_has_no_raw_values(monkeypatch):
    log=Mock()
    monkeypatch.setitem(sys.modules,"syslog",types.SimpleNamespace(openlog=Mock(),syslog=log,LOG_PID=1,LOG_AUTHPRIV=2,LOG_NOTICE=3))
    bridge.audit_prepare_failure("a"*32,failure())
    data=json.loads(log.call_args.args[1])
    assert data["id"]=="a"*32 and data["state"]=="DIAGNOSTIC"
    assert data["operation"]=="automation-tenant-pilot-activation-prepare"
    assert set(data)=={"id","operation","state","uid","exceptions"}
    assert "secret" not in json.dumps(data)
    bridge.audit_prepare_failure("invalid-secret-id",failure())
    assert log.call_count==1


def test_existing_public_rejection_unchanged(monkeypatch):
    monkeypatch.setattr(bridge,"main",lambda: (_ for _ in ()).throw(failure()))
    with pytest.raises(SystemExit) as ex:
        bridge.entry()
    assert json.loads(str(ex.value))=={"automationError":"AUTOMATION_REQUEST_REJECTED"}


def test_diagnostics_probe_contract():
    compile(diag.PROOF,"<probe>","exec")
    assert diag.expected_proof()["diagnosticContractVerified"] is True
    assert diag.expected_proof()["gatewayStarted"] is False
