"""現状固定テスト: GCP の認証情報の収集 (#577)

NOTE: 現状固定。期待値は仕様からではなく、#577 のリファクタリングの前のコードの出力から取った。
      collect_google_credentials の分岐のうち、既存のテスト (test_gcp_credential_files.py) が
      通していない「鍵ファイルが見つからない」経路と、アクティブプロファイルの答え方を固定する。
"""

from __future__ import annotations

import base64
import builtins
import json
import logging

import pytest

from devbase.env import keys
from devbase.env.collectors import google
from devbase.env.host_import import HostImport, ImportPolicy
from devbase.env.store import EnvFile

COMMON = {
    keys.GOOGLE_CLOUD_LOCATION: 'global',
    keys.BIGQUERY_LOCATION: 'asia-northeast1',
}
KEY_FILE = '/home/ubuntu/.config/gcloud/credentials.json'
KEY_MODE = {
    keys.BIGQUERY_KEY_FILE: KEY_FILE,
    keys.GOOGLE_APPLICATION_CREDENTIALS: KEY_FILE,
}


@pytest.fixture
def creds(tmp_path, monkeypatch):
    path = tmp_path / 'gcp-credentials'
    path.mkdir()
    monkeypatch.setattr(google, 'GCP_CREDENTIALS_DIR', path)
    monkeypatch.setattr(google, 'LEGACY_CREDENTIALS_FILE', tmp_path / 'google_credential.json')
    return path


def _answers(monkeypatch, answers):
    """プロンプトの文の一部 → 答え。当たらなければ空で答える。尋ねた文を記録する"""
    asked = []

    def fake_input(prompt=''):
        asked.append(prompt)
        for part, answer in answers.items():
            if part in prompt:
                return answer
        return ''
    monkeypatch.setattr(builtins, 'input', fake_input)
    return asked


def _collect(tmp_path, policy=ImportPolicy.IMPORT):
    env_file = EnvFile(tmp_path / '.env')
    google.collect_google_credentials(env_file, host=HostImport(policy, 'globex'))
    return env_file


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode('ascii')


def test_no_files_and_empty_answer_writes_only_common_settings(creds, tmp_path, monkeypatch,
                                                               caplog):
    caplog.set_level(logging.INFO)
    asked = _answers(monkeypatch, {})
    env_file = _collect(tmp_path)
    assert env_file.get_all() == COMMON
    assert asked == [
        'credentialファイルのパス (空でスキップ): ',
        f'{keys.BIGQUERY_DATASETS} (カンマ区切り、空でスキップ): ',
    ]
    assert any('サービスアカウント鍵が未登録のため' in r.getMessage() for r in caplog.records)


def test_no_files_and_existing_key_keeps_it_and_writes_key_mode(creds, tmp_path, monkeypatch):
    asked = _answers(monkeypatch, {})
    env_file = EnvFile(tmp_path / '.env')
    env_file.set(keys.gcp_credentials_key('default'), 'already')
    google.collect_google_credentials(env_file, host=HostImport(ImportPolicy.IMPORT, 'globex'))
    assert env_file.get_all() == {
        keys.gcp_credentials_key('default'): 'already', **COMMON, **KEY_MODE}
    assert 'credentialファイルのパス (空でスキップ): ' not in asked


def test_no_files_and_typed_path_registers_default(creds, tmp_path, monkeypatch):
    key = tmp_path / 'typed.json'
    key.write_text(json.dumps({'project_id': 'proj-x'}))
    _answers(monkeypatch, {'credentialファイルのパス': str(key)})
    env_file = _collect(tmp_path)
    # 手入力の鍵からは project_id を読まない
    assert env_file.get_all() == {
        keys.gcp_credentials_key('default'): _b64(key.read_bytes()), **COMMON, **KEY_MODE}


def test_no_files_and_typed_path_missing_logs_error(creds, tmp_path, monkeypatch, caplog):
    missing = tmp_path / 'missing.json'
    _answers(monkeypatch, {'credentialファイルのパス': str(missing)})
    env_file = _collect(tmp_path)
    assert env_file.get_all() == COMMON
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == [
        f'ファイルが見つかりません: {missing}']


def test_no_files_path_is_asked_whatever_the_policy(creds, tmp_path, monkeypatch):
    asked = _answers(monkeypatch, {})
    _collect(tmp_path, ImportPolicy.SKIP)
    assert asked[0] == 'credentialファイルのパス (空でスキップ): '


def test_active_none_writes_nothing(creds, tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    (creds / 'default.json').write_text(json.dumps({'project_id': 'proj-a'}))
    _answers(monkeypatch, {'アクティブプロファイル': 'none'})
    env_file = _collect(tmp_path)
    assert env_file.get_all() == {}
    assert any('アクティブプロファイルを設定しないため' in r.getMessage() for r in caplog.records)


def test_active_reasks_until_a_chosen_name(creds, tmp_path, monkeypatch, capsys):
    (creds / 'a.json').write_text(json.dumps({'project_id': 'proj-a'}))
    (creds / 'b.json').write_text('{')
    answers = iter(['zzz', 'b'])

    def fake_input(prompt=''):
        return next(answers) if 'アクティブプロファイル' in prompt else ''
    monkeypatch.setattr(builtins, 'input', fake_input)

    env_file = _collect(tmp_path)

    assert "'zzz' は選んだ鍵にありません" in capsys.readouterr().out
    # 選んだプロファイルの JSON が読めなければ、プロジェクトの変数を書かない
    assert env_file.get_all() == {
        keys.gcp_credentials_key('a'): _b64((creds / 'a.json').read_bytes()),
        keys.gcp_credentials_key('b'): _b64(b'{'),
        keys.GCP_ACTIVE_PROFILE: 'b',
        **COMMON, **KEY_MODE,
    }


def test_default_profile_is_the_default_active(creds, tmp_path, monkeypatch):
    for name, project in (('a', 'proj-a'), ('default', 'proj-d')):
        (creds / f'{name}.json').write_text(json.dumps({'project_id': project}))
    asked = _answers(monkeypatch, {})
    env_file = _collect(tmp_path)
    assert ('\nアクティブプロファイル (名前 / none で設定しない、デフォルト: default): '
            in asked)
    assert env_file.get(keys.GCP_ACTIVE_PROFILE) == 'default'
    assert env_file.get(keys.GOOGLE_CLOUD_PROJECT) == 'proj-d'
    assert env_file.get(keys.BIGQUERY_PROJECT) == 'proj-d'
