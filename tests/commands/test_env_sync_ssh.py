"""``env init`` / ``env sync`` と ssh の設定の取り込み (#552 受け入れ条件 1)

手元の ``~/.ssh/config`` の ``Host`` の区画とスクリプトを選んで ``devbase env sync`` を打つと、
機密の置き場の ``SSH_CONFIG_BASE64`` に入る。HOME は一時ディレクトリへ隔離する。
"""

from __future__ import annotations

import builtins
from pathlib import Path

import pytest

from devbase.commands import env as env_cmd
from devbase.env import host_import, keys, ssh_config
from devbase.env.sources import SourcesManager

GLOBEX = 'team/globex/global'

CONFIG = """\
Host agent-server-ohama-1
    HostName i-0abc
    ProxyCommand agent-server-proxy %h

Host other-host
    HostName example.com
"""


@pytest.fixture
def home(openbao_root) -> Path:
    path = openbao_root / 'home'
    (path / '.ssh').mkdir(parents=True)
    (path / '.ssh' / 'config').write_text(CONFIG)
    (path / '.ssh' / 'agent-server-proxy').write_text('#!/bin/sh\necho v1\n')
    return path


@pytest.fixture
def grouped(openbao_root, openbao):
    from tests.conftest import configure_openbao

    configure_openbao(openbao_root, openbao, layout='group')
    return openbao_root


@pytest.fixture
def answers(monkeypatch, home):
    """質問の文に含まれる語 → 答え。ssh 以外の質問は空 (Enter)"""
    table = {
        '取り込む番号': '1',
        'スクリプトのパス': str(home / '.ssh' / 'agent-server-proxy'),
        'AWS_PROFILE': 'with',
        'AWS_REGION': 'ap-northeast-1',
        'AWS_DEFAULT_REGION': 'ap-northeast-1',
    }

    def fake_input(prompt=''):
        for needle, value in table.items():
            if needle in prompt:
                return value
        return ''

    monkeypatch.setattr(builtins, 'input', fake_input)
    monkeypatch.setattr(host_import, '_stdin_is_tty', lambda: True)


def only_ssh(monkeypatch):
    """収集器を ssh だけにする"""
    from devbase.env.collector import CollectorRegistry
    from devbase.env.collectors import ssh

    class _Registry(CollectorRegistry):
        def discover(self):
            self._collectors.append(ssh.COLLECTOR)

    monkeypatch.setattr(env_cmd, 'CollectorRegistry', _Registry)


def members(value: str) -> dict:
    return ssh_config.unpack_check(value)


def test_sync_writes_ssh_config_base64_to_the_store(grouped, openbao, home, answers,
                                                     monkeypatch):
    """AC1: 選んだ Host の区画とスクリプトが SSH_CONFIG_BASE64 に入り、手元の変更を sync が送る"""
    only_ssh(monkeypatch)
    assert env_cmd.cmd_env_init(grouped, reset=True, group='globex') == 0

    first = members(openbao.get(GLOBEX)[keys.SSH_CONFIG_BASE64])
    assert set(first) == {'config', 'bin/agent-server-proxy'}
    config = first['config'].decode()
    assert 'ProxyCommand env AWS_PROFILE=with AWS_REGION=ap-northeast-1' in config
    assert 'other-host' not in config
    assert SourcesManager(grouped, 'globex').get_source('ssh')['type'] == 'ssh_blocks'

    (home / '.ssh' / 'agent-server-proxy').write_text('#!/bin/sh\necho v2\n')
    assert SourcesManager(grouped, 'globex').check_changed('ssh') is True

    assert env_cmd.cmd_env_sync(grouped, group='globex') == 0

    second = members(openbao.get(GLOBEX)[keys.SSH_CONFIG_BASE64])
    assert b'echo v2' in second['bin/agent-server-proxy']
    assert SourcesManager(grouped, 'globex').check_changed('ssh') is False


def test_sync_does_not_write_when_the_chosen_host_disappeared(grouped, openbao, home, answers,
                                                               monkeypatch):
    only_ssh(monkeypatch)
    assert env_cmd.cmd_env_init(grouped, reset=True, group='globex') == 0
    before = openbao.get(GLOBEX)[keys.SSH_CONFIG_BASE64]
    (home / '.ssh' / 'config').write_text('Host other-host\n    HostName example.com\n')

    assert env_cmd.cmd_env_sync(grouped, group='globex') == 0

    assert openbao.get(GLOBEX)[keys.SSH_CONFIG_BASE64] == before


def test_sync_without_ssh_source_adds_nothing(grouped, openbao, home, monkeypatch):
    """ssh の項目が無い利用者の sync は今と同じ (キーを作らない)"""
    assert env_cmd.cmd_env_sync(grouped, group='globex') == 0

    assert keys.SSH_CONFIG_BASE64 not in (openbao.get(GLOBEX) or {})
