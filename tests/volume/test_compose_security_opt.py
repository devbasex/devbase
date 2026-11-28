"""dev のインスタンスへ user namespace を作れるようにする security_opt を足す (#534)

devbase は生成物の dev のインスタンス (``dev-1``〜``dev-N``) の ``security_opt`` の後ろへ
``seccomp=unconfined`` と ``apparmor=unconfined`` を足す。ただし、プロジェクトが同じ種類
(``=`` か ``:`` より前の語) を書いていれば、その種類は足さない。dev 以外のサービスには触らない。
"""

from __future__ import annotations

import logging

import pytest

from devbase.volume.compose import (
    _add_userns_security_opt,
    _security_opt_kinds,
    generate_scaled_compose,
)
from tests.volume.conftest import load_scaled, write_compose

USERNS = ['seccomp=unconfined', 'apparmor=unconfined']


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('DEV_SERVICE_NAME', raising=False)
    return tmp_path


def _generate(project, dev: dict, db: dict | None = None, scale: int = 2,
              **kwargs) -> dict:
    write_compose(project, {'dev': dev, 'db': db or {'image': 'mysql'}})
    generate_scaled_compose(scale, **kwargs)
    return load_scaled(project)['services']


def _warnings_containing(caplog, word: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records
            if r.levelno == logging.WARNING and word in r.getMessage()]


def test_dev_instances_without_security_opt_get_both(project):
    """受け入れ条件 1"""
    services = _generate(project, {'image': 'alpine'})

    for name in ('dev-1', 'dev-2'):
        assert services[name]['security_opt'] == USERNS


def test_non_dev_service_without_security_opt_is_left_alone(project):
    """受け入れ条件 2 (無い)"""
    services = _generate(project, {'image': 'alpine'})

    assert 'security_opt' not in services['db']


def test_non_dev_service_keeps_its_own_security_opt(project):
    """受け入れ条件 2 (ある)"""
    db = {'image': 'mysql', 'security_opt': ['no-new-privileges:true']}

    services = _generate(project, {'image': 'alpine'}, db=db)

    assert services['db']['security_opt'] == ['no-new-privileges:true']


def test_same_values_are_not_duplicated(project):
    """受け入れ条件 3"""
    services = _generate(project, {'image': 'alpine', 'security_opt': list(USERNS)})

    assert services['dev-1']['security_opt'] == USERNS


def test_other_kinds_are_kept_and_both_appended(project):
    """受け入れ条件 4"""
    dev = {'image': 'alpine', 'security_opt': ['no-new-privileges:true']}

    services = _generate(project, dev)

    assert services['dev-1']['security_opt'] == [
        'no-new-privileges:true', 'seccomp=unconfined', 'apparmor=unconfined']


@pytest.mark.parametrize('written, expected', [
    (['seccomp=/path/profile.json'],
     ['seccomp=/path/profile.json', 'apparmor=unconfined']),
    (['apparmor=foo'], ['apparmor=foo', 'seccomp=unconfined']),
])
def test_written_kind_is_not_added(project, written, expected):
    """受け入れ条件 5"""
    services = _generate(project, {'image': 'alpine', 'security_opt': written})

    assert services['dev-1']['security_opt'] == expected


def test_colon_separated_kind_is_recognized(project):
    """受け入れ条件 6"""
    dev = {'image': 'alpine', 'security_opt': ['seccomp:unconfined']}

    services = _generate(project, dev)

    assert services['dev-1']['security_opt'] == [
        'seccomp:unconfined', 'apparmor=unconfined']


def test_docker_defaults_opt_out(project):
    """受け入れ条件 7"""
    opt_out = ['seccomp=builtin', 'apparmor=docker-default']

    services = _generate(project, {'image': 'alpine', 'security_opt': list(opt_out)})

    assert services['dev-1']['security_opt'] == opt_out


def test_non_list_is_left_alone_with_one_warning(project, caplog):
    """受け入れ条件 8"""
    dev = {'image': 'alpine', 'security_opt': 'seccomp=unconfined'}

    with caplog.at_level(logging.WARNING):
        services = _generate(project, dev, scale=1)

    assert services['dev-1']['security_opt'] == 'seccomp=unconfined'
    warnings = _warnings_containing(caplog, 'security_opt')
    assert len(warnings) == 1
    assert 'str' in warnings[0].getMessage()


@pytest.mark.parametrize('extends', [
    'base',
    {'service': 'base'},
    {'file': 'base.yml', 'service': 'base'},
])
@pytest.mark.parametrize('written', [
    None, ['seccomp=/path/profile.json'], ['no-new-privileges:true']])
def test_extends_is_left_alone_with_warning(project, caplog, extends, written):
    """受け入れ条件 14: 継承元の制限を unconfined で上書きしないよう、extends があれば足さない"""
    dev = {'extends': extends}
    if written is not None:
        dev['security_opt'] = list(written)

    with caplog.at_level(logging.WARNING):
        services = _generate(project, dev, scale=1)

    assert services['dev-1'].get('security_opt') == written
    warnings = _warnings_containing(caplog, 'extends')
    assert len(warnings) == 1
    assert 'apparmor=unconfined' in warnings[0].getMessage()


def test_extends_with_both_kinds_written_does_not_warn(project, caplog):
    dev = {'extends': 'base', 'security_opt': list(USERNS)}

    with caplog.at_level(logging.WARNING):
        services = _generate(project, dev, scale=1)

    assert services['dev-1']['security_opt'] == USERNS
    assert not [r for r in caplog.records if 'extends' in r.getMessage()]


def test_remote_generation_adds_the_same_way(project):
    """受け入れ条件 9"""
    services = _generate(project, {'image': 'alpine'},
                         docker_home='/home/alice', remote=True)

    assert services['dev-1']['security_opt'] == USERNS
    assert 'security_opt' not in services['db']


@pytest.mark.parametrize('item, kind', [
    ('seccomp=unconfined', 'seccomp'),
    ('seccomp:unconfined', 'seccomp'),
    ('no-new-privileges', 'no-new-privileges'),
    ('label=user:USER', 'label'),
    ('seccomp:/path/a=b.json', 'seccomp:/path/a'),
    (' seccomp =unconfined', 'seccomp'),
    (' apparmor ', 'apparmor'),
    ('SECCOMP=unconfined', 'SECCOMP'),
    ('', ''),
])
def test_security_opt_kind_of_one_item(item, kind):
    assert _security_opt_kinds([item]) == {kind}


def test_security_opt_kinds_skips_non_strings_and_merges_duplicates():
    existing = [None, 1, {'seccomp': 'unconfined'}, ['apparmor=foo'],
                'label=a', 'label:b']

    assert _security_opt_kinds(existing) == {'label'}
    assert _security_opt_kinds([]) == set()


@pytest.mark.parametrize('written, added', [
    ([{'seccomp': 'unconfined'}, None, 1], USERNS),
    (['seccomp', ' apparmor =foo'], []),
    (['seccomp:/path/a=b.json'], USERNS),
    ([], USERNS),
])
def test_add_userns_security_opt_reads_each_item(written, added):
    service = {'security_opt': list(written)}

    _add_userns_security_opt(service)

    assert service['security_opt'] == written + added


@pytest.mark.parametrize('dev', [
    {'image': 'alpine', 'security_opt': 'seccomp=unconfined'},
    {'extends': 'base'},
], ids=['non-list', 'extends'])
def test_warning_is_one_line_regardless_of_scale(project, caplog, dev):
    """受け入れ条件 8・14: 警告は dev のインスタンスの数によらず 1 行"""
    with caplog.at_level(logging.WARNING):
        services = _generate(project, dev, scale=3)

    assert [services[f'dev-{i}'].get('security_opt') for i in (1, 2, 3)] == (
        [dev.get('security_opt')] * 3)
    assert len(_warnings_containing(caplog, 'security_opt')) == 1
