"""ssh の設定の取り込み (``collectors/ssh.py``。#552)"""

from __future__ import annotations

import logging

import pytest

from devbase.env import keys, ssh_config
from devbase.env.collectors import ssh
from devbase.env.host_import import HostImport, ImportPolicy

CONFIG = """\
Host agent-server-ohama-1
    HostName i-0abc
    User ubuntu
    ProxyCommand agent-server-proxy %h

Host *
    ServerAliveInterval 30
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(ssh.Path, 'home', classmethod(lambda cls: tmp_path))
    (tmp_path / '.ssh').mkdir()
    (tmp_path / '.ssh' / 'config').write_text(CONFIG)
    script = tmp_path / '.ssh' / 'agent-server-proxy'
    script.write_text('#!/bin/sh\nexec true\n')
    return tmp_path


def selection(home, **kw):
    base = {'hosts': ['Host agent-server-ohama-1'], 'scripts': [str(home / '.ssh/agent-server-proxy')],
            'aws_env': {'AWS_PROFILE': 'with', 'AWS_REGION': 'ap-northeast-1'}}
    base.update(kw)
    return base


def test_encode_selection_packs_pinned_config_and_script(home):
    value = ssh.encode_selection(selection(home))

    members = ssh_config.unpack_check(value)
    assert set(members) == {'config', 'bin/agent-server-proxy'}
    assert ('ProxyCommand env AWS_PROFILE=with AWS_REGION=ap-northeast-1 agent-server-proxy %h'
            in members['config'].decode())
    assert 'ServerAliveInterval' not in members['config'].decode()


def test_encode_selection_warns_when_proxycommand_is_not_pinned(home, caplog):
    caplog.set_level(logging.WARNING)

    value = ssh.encode_selection(selection(home, aws_env={}))

    assert value
    assert any('環境の値に負けます' in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize('change', [
    {'hosts': ['Host gone']},
    {'scripts': ['/nonexistent/script']},
    {'hosts': []},
])
def test_encode_selection_returns_none_when_it_cannot_build(home, change):
    assert ssh.encode_selection(selection(home, **change)) is None


def test_encode_selection_refuses_private_key_script(home):
    key = home / '.ssh' / 'id_ed25519'
    key.write_text('-----BEGIN OPENSSH PRIVATE KEY-----\nx\n')

    assert ssh.encode_selection(selection(home, scripts=[str(key)])) is None


def test_selection_digest_changes_with_the_script_body(home):
    before = ssh.selection_digest(selection(home))
    (home / '.ssh' / 'agent-server-proxy').write_text('changed')

    assert before and ssh.selection_digest(selection(home)) not in (None, before)


def test_collect_writes_value_and_records_selection(home, monkeypatch):
    from devbase.env.store import EnvFile

    answers = iter([str(home / '.ssh/agent-server-proxy'), 'with', 'ap-northeast-1', ''])
    monkeypatch.setattr(ssh, 'safe_input', lambda *a, **k: next(answers))
    written = {}
    env_file = type('E', (), {'set': lambda self, k, v: written.update({k: v})})()
    host = HostImport(ImportPolicy.IMPORT, 'proj-a')

    ssh.collect_ssh_config(env_file, host=host)

    assert keys.SSH_CONFIG_BASE64 in written
    recorded = host.selections['ssh']
    assert recorded['hosts'] == ['Host agent-server-ohama-1']
    assert recorded['aws_env'] == {'AWS_PROFILE': 'with', 'AWS_REGION': 'ap-northeast-1'}
    assert EnvFile  # import 確認


def test_collect_without_config_does_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(ssh.Path, 'home', classmethod(lambda cls: tmp_path))
    written = {}
    env_file = type('E', (), {'set': lambda self, k, v: written.update({k: v})})()

    ssh.collect_ssh_config(env_file, host=HostImport(ImportPolicy.IMPORT))

    assert written == {}


def test_collect_skip_policy_writes_nothing(home):
    written = {}
    env_file = type('E', (), {'set': lambda self, k, v: written.update({k: v})})()
    host = HostImport(ImportPolicy.SKIP)

    ssh.collect_ssh_config(env_file, host=host)

    assert written == {} and 'ssh' not in host.selections
