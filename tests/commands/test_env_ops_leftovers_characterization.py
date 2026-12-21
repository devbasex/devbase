"""現状固定テスト: env doctor が移行の後に取り残された平文を探す点検 (#577)

NOTE: 現状固定。期待値は仕様からではなく、#577 のリファクタリングの前のコードの出力から取った。
      _check_leftovers は退避先の平文と、平文の控えファイルの 2 つを探す。分けても、出す
      指摘（重さ・題・詳細・助言）と順序が変わらないことを確かめる。
"""

from __future__ import annotations

import pytest

from devbase.commands import env_ops
from devbase.env.secret_store import SecretStore

ENCRYPT_HINT = '内容を確認したうえで削除してください: rm -rf <root>/backups/env-encrypt'
IMPORT_HINT = '内容を確認したうえで削除してください: rm -rf <root>/backups/env-import'


def _findings(root):
    report = env_ops.Report()
    env_ops._check_leftovers(root, SecretStore(root), report)
    return [(f.level, f.title,
             f.detail.replace(str(root), '<root>'), f.hint.replace(str(root), '<root>'))
            for f in report.findings]


def _write(path, text='A=1\n'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def root(tmp_path):
    (tmp_path / 'projects' / 'web').mkdir(parents=True)
    return tmp_path


@pytest.fixture
def encrypted(root):
    _write(root / 'secrets' / 'global.env.age', 'ciphertext')
    return root


def test_nothing_left(root):
    assert _findings(root) == []


def test_unencrypted_keeps_quiet_about_import_backups_but_not_encrypt_backups(root):
    _write(root / 'backups' / 'env-import' / 'b1' / 'global.env')
    _write(root / 'backups' / 'env-encrypt' / 'b2' / 'global.env')

    assert _findings(root) == [
        ('warning', '暗号化への移行時に退避した平文が残っています',
         '<root>/backups/env-encrypt/b2/global.env', ENCRYPT_HINT),
    ]


def test_encrypted_reports_both_backups_and_skips_age_files(encrypted):
    _write(encrypted / 'backups' / 'env-encrypt' / 'b1' / 'global.env')
    _write(encrypted / 'backups' / 'env-import' / 'b2' / 'global.env')
    _write(encrypted / 'backups' / 'env-import' / 'b2' / 'web.env.age', 'ciphertext')

    assert _findings(encrypted) == [
        ('warning', '暗号化への移行時に退避した平文が残っています',
         '<root>/backups/env-encrypt/b1/global.env', ENCRYPT_HINT),
        ('warning', '取り込み時に退避した設定が残っています',
         '<root>/backups/env-import/b2/global.env', IMPORT_HINT),
    ]


def test_long_lists_are_cut_after_ten(encrypted):
    for i in range(12):
        _write(encrypted / 'backups' / 'env-encrypt' / 'b1' / f'p{i:02d}.env')

    listed = '\n    '.join(f'<root>/backups/env-encrypt/b1/p{i:02d}.env' for i in range(10))
    assert _findings(encrypted) == [
        ('warning', '暗号化への移行時に退避した平文が残っています',
         listed + '\n    ... 他 2 件', ENCRYPT_HINT),
    ]


def test_stale_copies_in_root_and_projects(root):
    _write(root / '.env.bak-1')
    _write(root / '.env.orig')
    _write(root / 'projects' / 'web' / '.env.save')
    _write(root / 'projects' / 'web' / '.env.backup2')

    assert _findings(root) == [
        ('warning', '平文の控えファイルが残っています',
         '<root>/.env.bak-1\n'
         '    <root>/projects/web/.env.backup2\n'
         '    <root>/.env.orig\n'
         '    <root>/projects/web/.env.save',
         '不要なら削除してください'),
    ]
