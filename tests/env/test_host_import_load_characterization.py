"""現状固定テスト: 取り込みを許すグループの設定 (secrets/host-import.yml) の誤りの文言 (#577)

NOTE: 現状固定。期待値は仕様からではなく、#577 のリファクタリングの前のコードの出力から取った。
      host_import.load の検証を分けても、受け付けるもの・止める理由の文言が変わらないことを確かめる。
"""

from __future__ import annotations

import pytest

from devbase.env import host_import
from devbase.env.host_import import HostImportConfigError, ImportPolicy

ACCEPTED = '(受け付ける値: ask, skip, import)'


def _write(root, text):
    path = root / 'secrets' / 'host-import.yml'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.mark.parametrize('text, what', [
    ('- a\n', '最上位は groups を持つマッピングにします'),
    ('groups: {}\nzeta: 1\nalpha: 2\n',
     'alpha, zeta は使えないキーです。最上位に置けるのは groups だけです'),
    ('groups: [acme]\n', 'groups はグループ名から方針へのマッピングにします'),
    ('groups:\n  acme: always\n', "groups.acme の方針が不正です: 'always'"),
    ('groups:\n  acme: 1\n', 'groups.acme の方針が不正です: 1'),
    ('groups:\n  acme:\n', 'groups.acme の方針が不正です: None'),
])
def test_rejects_with_the_same_message(tmp_path, text, what):
    path = _write(tmp_path, text)

    with pytest.raises(HostImportConfigError) as e:
        host_import.load(tmp_path)

    assert str(e.value) == f'{path}: {what} {ACCEPTED}'


@pytest.mark.parametrize('name', ['ubuntu', '123', '-bad'])
def test_rejects_unusable_group_names(tmp_path, name):
    path = _write(tmp_path, f"groups:\n  '{name}': import\n")

    with pytest.raises(HostImportConfigError) as e:
        host_import.load(tmp_path)

    message = str(e.value)
    assert message.startswith(f'{path}: groups.{name} は使えないグループ名です: ')
    assert message.endswith(ACCEPTED)


def test_rejects_broken_yaml(tmp_path):
    path = _write(tmp_path, 'groups: [\n')

    with pytest.raises(HostImportConfigError) as e:
        host_import.load(tmp_path)

    assert str(e.value).startswith(f'{path}: YAML として読めません: ')


def test_group_names_are_trimmed(tmp_path):
    _write(tmp_path, "groups:\n  ' acme ': skip\n")

    assert host_import.load(tmp_path) == {'acme': ImportPolicy.SKIP}
