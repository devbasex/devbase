"""現状固定テスト: devbase env export / import の引数の読み替えと --group の扱い (#577)

NOTE: 現状固定。期待値は仕様からではなく、#577 のリファクタリングの前のコードの出力から取った。
      cmd_env_export と cmd_env_import は「対象のグループを決め、誤りなら終了コードで返す」所が
      同じ形をしている。まとめても、引数から組む設定と終了コードが変わらないことを確かめる。
      実の書き出し・読み込みは差し替え、渡った設定だけを見る。
"""

from __future__ import annotations

import logging
from argparse import Namespace

import pytest

from devbase.commands import env as env_cmd
from devbase.env import io_export, io_import

STORE = object()


@pytest.fixture
def calls(monkeypatch):
    """_secret_store・_target_group・export・import_bundle を差し替え、呼ばれ方を記録する"""
    seen = {'target_group': [], 'export': [], 'import': [], 'group': 'g1', 'rc': 0}

    monkeypatch.setattr(env_cmd, '_secret_store', lambda root: STORE)

    def target_group(root, store, group):
        seen['target_group'].append((root, store, group))
        if isinstance(seen['group'], Exception):
            raise seen['group']
        return seen['group']
    monkeypatch.setattr(env_cmd, '_target_group', target_group)

    def export(root, opts):
        seen['export'].append((root, opts))
        return seen['rc']
    monkeypatch.setattr(io_export, 'export', export)

    def import_bundle(root, opts):
        seen['import'].append((root, opts))
        return seen['rc']
    monkeypatch.setattr(io_import, 'import_bundle', import_bundle)
    return seen


# --- export -----------------------------------------------------------------

def test_export_defaults_from_empty_args(tmp_path, calls):
    assert env_cmd.cmd_env_export(tmp_path, Namespace()) == 0
    [(root, opts)] = calls['export']
    assert root == tmp_path
    assert opts == io_export.ExportOptions(group='g1')
    assert calls['target_group'] == [(tmp_path, STORE, None)]


def test_export_maps_every_option(tmp_path, calls):
    args = Namespace(
        dest='s3://b/k', no_global=True, no_metadata=True, include_projects=['a'],
        exclude_projects=('b',), recipients=('age1x',), passphrase_env='PW',
        passphrase_stdin=True, force_unencrypted=True, unsafe_allow_unencrypted_bucket=True,
        group='team-a',
    )
    calls['rc'] = 3
    assert env_cmd.cmd_env_export(tmp_path, args) == 3
    [(_, opts)] = calls['export']
    assert opts == io_export.ExportOptions(
        dest='s3://b/k', include_global=False, include_metadata=False, include_projects=['a'],
        exclude_projects=['b'], recipients=['age1x'], passphrase_env='PW',
        passphrase_stdin=True, force_unencrypted=True, unsafe_allow_unencrypted_bucket=True,
        group='g1',
    )
    assert calls['target_group'] == [(tmp_path, STORE, 'team-a')]


def test_export_none_lists_become_empty(tmp_path, calls):
    env_cmd.cmd_env_export(tmp_path, Namespace(exclude_projects=None, recipients=None))
    [(_, opts)] = calls['export']
    assert opts.exclude_projects == [] and opts.recipients == []


@pytest.mark.parametrize('exit_code', [1, 2])
def test_export_group_error_returns_its_exit_code(tmp_path, calls, caplog, exit_code):
    calls['group'] = env_cmd.GroupOptionError('だめな名前', exit_code=exit_code)
    assert env_cmd.cmd_env_export(tmp_path, Namespace(group='x')) == exit_code
    assert calls['export'] == []
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == ['だめな名前']


def test_group_option_error_defaults_to_usage_exit_code():
    assert env_cmd.GroupOptionError('x').exit_code == env_cmd.EXIT_USAGE == 2


# --- import -----------------------------------------------------------------

def test_import_defaults_from_source_only(tmp_path, calls):
    assert env_cmd.cmd_env_import(tmp_path, Namespace(source='b.tar.gz.age')) == 0
    [(root, opts)] = calls['import']
    assert root == tmp_path
    assert opts == io_import.ImportOptions(source='b.tar.gz.age', group='g1')
    assert calls['target_group'] == [(tmp_path, STORE, None)]


def test_import_maps_every_option(tmp_path, calls):
    args = Namespace(
        source='src', merge='overwrite', replace_keys=' A, ,B ,', replace=True, dry_run=True,
        identities=('id1',), passphrase_env='PW', passphrase_stdin=True,
        include_projects=['p'], exclude_projects=('q',), no_global=True, no_metadata=True,
        merge_metadata=True, backup_dir='/bk', keep_last=3, group='team-a',
    )
    calls['rc'] = 4
    assert env_cmd.cmd_env_import(tmp_path, args) == 4
    [(_, opts)] = calls['import']
    assert opts == io_import.ImportOptions(
        source='src', merge='overwrite', replace_keys=['A', 'B'], replace=True, dry_run=True,
        identities=['id1'], passphrase_env='PW', passphrase_stdin=True,
        include_projects=['p'], exclude_projects=['q'], include_global=False,
        include_metadata=False, merge_metadata=True, backup_dir='/bk', keep_last=3,
        group='g1',
    )
    assert calls['target_group'] == [(tmp_path, STORE, 'team-a')]


@pytest.mark.parametrize('replace_keys', [None, '', ' , '])
def test_import_empty_replace_keys(tmp_path, calls, replace_keys):
    env_cmd.cmd_env_import(tmp_path, Namespace(source='s', replace_keys=replace_keys))
    [(_, opts)] = calls['import']
    assert opts.replace_keys == []


def test_import_without_source_raises_attribute_error(tmp_path, calls):
    with pytest.raises(AttributeError):
        env_cmd.cmd_env_import(tmp_path, Namespace())
    assert calls['target_group'] == []


@pytest.mark.parametrize('exit_code', [1, 2])
def test_import_group_error_returns_its_exit_code(tmp_path, calls, caplog, exit_code):
    calls['group'] = env_cmd.GroupOptionError('だめな名前', exit_code=exit_code)
    assert env_cmd.cmd_env_import(tmp_path, Namespace(source='s', group='x')) == exit_code
    assert calls['import'] == []
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == ['だめな名前']
