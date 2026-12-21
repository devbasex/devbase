"""現状固定テスト: devbase userns apply の報告の行と分岐 (#577)

NOTE: 現状固定。期待値は仕様からではなく、#577 のリファクタリングの前のコードの出力から取った。
      既存のテスト (test_userns.py) は報告を部分一致で見る。apply の分岐を整理しても、
      利用者に見える行・警告・呼び出しの並びが変わらないことを、行ごとに固定する。
"""

from __future__ import annotations

import dataclasses

import pytest

from devbase.utils import userns
from tests.utils.userns_fake import FakeHost, make_paths, write_conf

CONTAINER_UNCONFIRMED = ('コンテナが動くカーネル:  未確認（devbase-base:latest が無い。'
                         'devbase build の後に devbase userns status で確かめる）')


@pytest.fixture
def root_user(monkeypatch):
    monkeypatch.setattr(userns, '_euid', lambda: 0)


@pytest.fixture
def plain_user(monkeypatch):
    monkeypatch.setattr(userns, '_euid', lambda: 1000)


def _explanation(devbase_file):
    return [
        '==> ホストの userns の制限を外します',
        f'    キー:     {userns.KEY}（今 1・再起動の後 値が無い → どちらも 0）',
        f'    ファイル: {devbase_file}（再起動の後も 0 のまま）',
        '    理由:     dev コンテナの中で bubblewrap（codex のサンドボックスなど）が '
        'user namespace を作るため',
        '    緩むこと: AppArmor のプロファイルを持たない、ホストのすべての特権の無いプロセスが '
        'user namespace を作れるようになる',
        f'    戻し方:   devbase userns revert（または sudo rm {devbase_file} '
        '&& sudo sysctl --system）',
        '    止め方:   DEVBASE_SKIP_USERNS=1 で init を打つ',
    ]


def test_devbase_file_outside_sysctl_dirs_warns_config_value(tmp_path, plain_user):
    """devbase のファイルが 0 を書くが、読む順の上では別のファイルが 1 を書く

    NOTE: make_paths の配置 (devbase のファイルが /etc/sysctl.d にある) では、この警告の分岐に
          入れない。devbase のファイルを sysctl.d の外へ置いたときだけ入る (到達しない分岐の候補)。
    """
    paths = make_paths(tmp_path, value=0)
    ten = write_conf(paths, '10-x.conf', 1)
    elsewhere = tmp_path / 'elsewhere' / '60-devbase-userns.conf'
    elsewhere.parent.mkdir()
    elsewhere.write_text(f'{userns.MARKER} test\n{userns.KEY} = 0\n')
    paths = dataclasses.replace(paths, devbase_file=elsewhere)
    host = FakeHost(paths, sudo_n=0)

    report = userns.apply(paths, host)

    assert (report.ok, report.changed) == (True, False)
    assert report.lines == [
        f'ホストの {userns.KEY} は既に 0（{elsewhere} が 0 を書く）',
        CONTAINER_UNCONFIRMED,
    ]
    assert report.warnings == [f'設定ファイルの上では 1（{ten}）なので、再起動の後に 1 へ戻る']
    assert host.non_docker() == []


def test_unmarked_file_report(tmp_path, root_user):
    paths = make_paths(tmp_path, value=1)
    write_conf(paths, '60-devbase-userns.conf', 1)
    host = FakeHost(paths)

    report = userns.apply(paths, host)

    assert (report.ok, report.changed) == (False, False)
    assert report.lines == [CONTAINER_UNCONFIRMED]
    assert report.warnings == [
        f'{paths.devbase_file} は devbase のファイルではない（1 行目に {userns.MARKER} が無い）'
        'ので書き換えない。直すか消してから devbase userns apply を打つ']
    assert host.non_docker() == []


def test_no_privilege_report(tmp_path, plain_user):
    paths = make_paths(tmp_path, value=1)
    host = FakeHost(paths)

    report = userns.apply(paths, host)

    marker_line, key_line = userns.FILE_CONTENT.splitlines()
    assert (report.ok, report.changed) == (False, False)
    assert report.lines == _explanation(paths.devbase_file) + [
        '次を打つと外せる:',
        f"    printf '%s\\n' '{marker_line}' '{key_line}' | sudo tee {paths.devbase_file} "
        '> /dev/null',
        f'    sudo sysctl -p {paths.devbase_file}',
        '    （または端末で devbase userns apply を打つ）',
        CONTAINER_UNCONFIRMED,
    ]
    assert report.warnings == ['root でなく、パスワード無しの sudo も端末も無いので、変えなかった']
    assert host.non_docker() == [['sudo', '-n', 'true']]


def test_root_success_report(tmp_path, root_user):
    paths = make_paths(tmp_path, value=1)
    host = FakeHost(paths)

    report = userns.apply(paths, host)

    assert (report.ok, report.changed) == (True, True)
    assert report.lines == _explanation(paths.devbase_file) + [
        f'ホストの {userns.KEY} を 0 にした（{paths.devbase_file}）',
        '再起動の後も 0 のまま',
        CONTAINER_UNCONFIRMED,
    ]
    assert report.warnings == []
    calls = host.non_docker()
    assert [c[:3] for c in calls] == [['install', '-m', '0644'], ['sysctl', '-p', str(paths.devbase_file)]]
    assert calls[0][-1] == str(paths.devbase_file)
    assert paths.devbase_file.read_text() == userns.FILE_CONTENT
