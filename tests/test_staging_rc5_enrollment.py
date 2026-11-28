"""RC5 enrollment's immutable copy and sealed transition primitives."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import enroll_staging_rc5 as enroll
from tools.staging_automation.pilot_generation import transition
from tools.staging_automation.policy import Denied


def fixture(tmp_path):
    previous, target = tmp_path/'previous', tmp_path/'target'
    old = {name: ('old '+name).encode() for name in enroll.MODULES}
    new = {name: ('new '+name).encode() for name in enroll.MODULES}
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        directory = previous/prefix
        directory.mkdir(parents=True)
        for name, body in old.items():
            (directory/name).write_bytes(body)
    preserved = previous/'pilot-source/tools/staging_automation/host_promotion.py'
    preserved.write_bytes(b'single-layer builder')
    def directory(path, gid=None):
        if gid is not None:
            path.mkdir(exist_ok=True)
        if not path.is_dir() or path.is_symlink():
            raise ValueError('PROTECTED_DIRECTORY_REQUIRED')
    def checked(path):
        if path.is_symlink():
            raise ValueError('PROTECTED_FILE_REQUIRED')
        return path.read_bytes()
    helper = SimpleNamespace(directory=directory, checked=checked,
                             atomic=lambda path, body, gid: path.write_bytes(body))
    return previous,target,helper,old,new


def test_copy_preserves_single_layer_and_updates_both_import_paths(tmp_path):
    previous,target,helper,old,new = fixture(tmp_path)
    enroll.copy_revision(previous,target,helper,0,old,new)
    enroll.copy_revision(previous,target,helper,0,old,new)
    for prefix in ('staging_automation','pilot-source/tools/staging_automation'):
        for name in enroll.MODULES:
            assert (previous/prefix/name).read_bytes()==old[name]
            assert (target/prefix/name).read_bytes()==new[name]
    assert (target/'pilot-source/tools/staging_automation/host_promotion.py').read_bytes()==b'single-layer builder'


def test_copy_refuses_changed_installed_module(tmp_path):
    previous,target,helper,old,new = fixture(tmp_path)
    (previous/'staging_automation/bridge.py').write_bytes(b'unknown')
    with pytest.raises(ValueError,match='INSTALLED_CONTROLLER_CHANGED'):
        enroll.copy_revision(previous,target,helper,0,old,new)


@pytest.mark.parametrize('boundary',['entry','profile','state','policy'])
def test_transition_resumes_without_rewriting_unknown_bytes(boundary):
    original = {name: ('before '+name).encode() for name in ('entry','profile','state','policy')}
    desired = {name: ('after '+name).encode() for name in original}
    plan = enroll.enrollment_plan(original,desired)
    current = dict(original)
    def interrupt(name):
        if name==boundary:
            raise RuntimeError('interrupted')
    with pytest.raises(RuntimeError):
        transition(plan,current.__getitem__,current.__setitem__,checkpoint=interrupt)
    transition(plan,current.__getitem__,current.__setitem__)
    assert current==desired
    current['policy']=b'unknown'
    before=dict(current)
    with pytest.raises(Denied):
        transition(plan,current.__getitem__,current.__setitem__)
    assert current==before
