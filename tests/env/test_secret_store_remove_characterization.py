"""現状固定テスト: 平文と age の保存先の remove・save_bytes の振る舞い (#577)

NOTE: 現状固定。期待値は仕様からではなく、#577 のリファクタリングの前のコードの出力から取った。
      PlaintextBackend と AgeBackend の remove・save_bytes は同じ形の処理を持つ。統合しても
      2 つの保存先の振る舞いが揃ったまま変わらないことを確かめる。
"""

from __future__ import annotations

from pathlib import Path

import pyrage
import pytest

from devbase.env import io_common as _io_common
from devbase.env.secret_store import AgeBackend, PlaintextBackend, SecretRef, SecretStoreError

GLOBAL = SecretRef.for_global()
PROJECT = SecretRef.for_project('proj-a')
USER = SecretRef.for_global(owner='user')


@pytest.fixture(params=['plaintext', 'age'])
def backend(request, tmp_path):
    (tmp_path / 'projects' / 'proj-a').mkdir(parents=True)
    if request.param == 'plaintext':
        return PlaintextBackend(tmp_path)
    identity = pyrage.x25519.Identity.generate()
    key = tmp_path / 'identity.key'
    key.write_text(str(identity))
    return AgeBackend(tmp_path, recipients=[str(identity.to_public())], identities=[str(key)])


@pytest.mark.parametrize('ref', [GLOBAL, PROJECT])
def test_remove_existing_returns_true_and_deletes(backend, ref):
    path = backend.save_bytes(ref, b'A=1\n')
    assert path == backend.path(ref)
    assert backend.remove(ref) is True
    assert not path.exists()


@pytest.mark.parametrize('ref', [GLOBAL, PROJECT])
def test_remove_missing_returns_false(backend, ref):
    assert backend.remove(ref) is False


def test_remove_user_ref_returns_false_and_keeps_team_file(backend):
    path = backend.save_bytes(GLOBAL, b'A=1\n')
    assert backend.remove(USER) is False
    assert path.exists()


def test_remove_failure_is_wrapped(backend, monkeypatch):
    path = backend.save_bytes(GLOBAL, b'A=1\n')

    def fail(self, *args, **kwargs):
        raise PermissionError('denied')
    monkeypatch.setattr(Path, 'unlink', fail)

    with pytest.raises(SecretStoreError) as e:
        backend.remove(GLOBAL)
    assert str(e.value) == f"削除に失敗しました ({path}): denied"


def test_save_bytes_failure_is_wrapped(backend, monkeypatch):
    def fail(path, data):
        raise OSError('disk full')
    monkeypatch.setattr(_io_common, 'write_secure_bytes_atomic', fail)

    with pytest.raises(SecretStoreError) as e:
        backend.save_bytes(GLOBAL, b'A=1\n')
    assert str(e.value) == f"書き込みに失敗しました ({backend.path(GLOBAL)}): disk full"


def test_save_bytes_rejects_user_ref(backend):
    with pytest.raises(SecretStoreError):
        backend.save_bytes(USER, b'A=1\n')
    assert not backend.path(GLOBAL).exists()


def test_save_bytes_roundtrip(backend):
    backend.save_bytes(PROJECT, b'# c\nA=1\n')
    assert backend.load_bytes(PROJECT) == b'# c\nA=1\n'
    assert backend.load(PROJECT) == {'A': '1'}
