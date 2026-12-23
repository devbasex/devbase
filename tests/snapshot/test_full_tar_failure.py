"""tar が失敗し zstd が成功した控えを、成功として記録しない (#586)

実際の GNU tar を手元で走らせる (Docker は起動しない)。確かめたいのは終了コードの扱いなので、
zstd は圧縮せず必ず 0 で終わる代役に替える。zstd の無い環境でも飛ばさずに測れる。
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from devbase.errors import SnapshotError
from devbase.snapshot.manager import FULL_ARCHIVE, SnapshotManager

from .test_backup_real_tar import VOLUMES, LocalTarManager, _has_gnu_tar

pytestmark = [
    pytest.mark.skipif(not _has_gnu_tar(), reason="GNU tar が要る"),
    pytest.mark.usefixtures("no_running_containers"),
]

# 控えは ``zstd -1 -T0 -o <file>``、展開は ``zstd -d <file> -c`` の形で呼ばれる
_FAKE_ZSTD = """#!/bin/sh
case "$1" in
  -d) cat "$2" ;;
  *) cat > "$4" ;;
esac
exit 0
"""


@pytest.fixture(autouse=True)
def _fake_zstd(tmp_path_factory, monkeypatch):
    bin_dir = tmp_path_factory.mktemp("bin")
    (bin_dir / "zstd").write_text(_FAKE_ZSTD)
    (bin_dir / "zstd").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")


def _generation(tmp_path: Path) -> LocalTarManager:
    """成功した full を 1 つ持つ世代 ``g`` を作る。"""
    for root in ("source", "target"):
        for sub in VOLUMES:
            (tmp_path / root / sub).mkdir(parents=True)
    (tmp_path / "source" / "ai" / "a").write_text("a1")
    mgr = LocalTarManager(tmp_path, tmp_path / "source", tmp_path / "target")
    mgr.create(name="g")
    return mgr


def _recorded(mgr: SnapshotManager) -> dict:
    """``snapshot.yml`` に載った世代と、その記録。"""
    return {s["name"]: (s["updated_at"], s["incremental_count"]) for s in mgr.list()}


@pytest.mark.parametrize("backup", [
    pytest.param(lambda mgr: mgr.create(name="new"), id="new-generation"),
    pytest.param(lambda mgr: mgr.restore("g"), id="pre-restore"),
    pytest.param(lambda mgr: mgr.create(name="g", full=True), id="rebuild"),
    pytest.param(lambda mgr: mgr.create(name="g"), id="incremental"),
])
def test_backup_is_not_recorded_when_tar_fails_even_if_zstd_succeeds(tmp_path, backup):
    """控えの 4 経路。落ちた件数が、tar の失敗を成功として記録する経路の数になる。"""
    mgr = _generation(tmp_path)
    before = _recorded(mgr)
    shutil.rmtree(tmp_path / "source" / "group")  # tar は Cannot stat で 2 を返す

    try:
        backup(mgr)
    except SnapshotError:
        pass  # 復元は控えに失敗しても続くので、止まったかでなく記録で判定する

    assert _recorded(mgr) == before


def test_new_generation_raises_when_tar_fails_even_if_zstd_succeeds(tmp_path):
    mgr = _generation(tmp_path)
    shutil.rmtree(tmp_path / "source" / "group")

    with pytest.raises(SnapshotError):
        mgr.create(name="new")


def test_restore_does_not_point_to_a_pre_restore_backup_whose_tar_failed(tmp_path, caplog):
    """復元前バックアップの tar が失敗し、続く展開も失敗したら、控えが無いと案内する。"""
    mgr = _generation(tmp_path)
    shutil.rmtree(tmp_path / "source" / "group")
    (tmp_path / "backups" / "g" / FULL_ARCHIVE).write_bytes(b"broken")

    with caplog.at_level("WARNING", logger="devbase"), pytest.raises(SnapshotError) as e:
        mgr.restore("g")

    assert "復元前バックアップに失敗しました" in caplog.text
    assert "復元前の自動バックアップは作成できていません" in str(e.value)
    assert not list((tmp_path / "backups").glob("pre-restore-*"))


def test_new_generation_passes_when_tar_exits_with_1(tmp_path, monkeypatch):
    """tar の 1 (読む間にファイルが変わった) は失敗にしない。"""
    mgr = _generation(tmp_path)
    run = mgr._run_docker_tar
    monkeypatch.setattr(mgr, "_run_docker_tar", lambda snap_dir, mode, command, volumes=None: run(
        snap_dir, mode, f'tar() {{ command tar "$@"; return 1; }}; {command}', volumes))

    mgr.create(name="new")

    assert "new" in _recorded(mgr)
    archive = tmp_path / "backups" / "new" / FULL_ARCHIVE
    members = subprocess.run(["tar", "-tf", archive], check=True, capture_output=True, text=True)
    assert "ai/a" in members.stdout.splitlines()
