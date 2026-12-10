"""Repair refuses active cutover/recovery or stale controller state."""
from copy import deepcopy
import pytest
from tools import enroll_staging_rc21_prepare_repair as repair


def good():
    return ({"pilotGeneration":repair.GENERATION,"approvedImage":repair.BASELINE,
             "enabled":True,"bootstrapVerified":True,"recoveryRequired":False},
            {"controllerCommit":repair.PREVIOUS,
             "tenantPilotGeneration":{"id":repair.GENERATION,"baselineImage":repair.BASELINE}})


def test_eligible_before_cutover():
    repair.eligible(*good())


@pytest.mark.parametrize("key,value", [
    ("pilotGeneration","other"),("approvedImage",repair.CANDIDATE),
    ("enabled",False),("bootstrapVerified",False),("recoveryRequired",True),
    ("tenantPilotActivationPrepared",{"state":"PILOT_ACTIVATION_PREPARED"}),
    ("challenge",{"nonce":"pending"}),
])
def test_bad_state_rejected(key,value):
    state,policy=good()
    state[key]=value
    with pytest.raises(ValueError,match="REPAIR_STATE_REJECTED"):
        repair.eligible(state,policy)


def test_wrong_controller_rejected():
    state,policy=good()
    policy["controllerCommit"]="a"*40
    with pytest.raises(ValueError,match="REPAIR_STATE_REJECTED"):
        repair.eligible(state,policy)


def test_probe_only_accepts_both_exact_ci_runs():
    compile(repair.PROOF,"<probe>","exec")
    assert repair.expected_proof()["ciRuns"]==["48636793624","48636071496"]
    assert repair.expected_proof()["gatewayStarted"] is False
