"""新しい世代の控えの失敗 (#585)

新しい世代の控えが失敗したら、その呼び出しで作ったディレクトリだけを消す。残ると一覧にも
ローテーションにも載らない。既にあった世代には触らない。
Docker は起動せず、``_run_docker_tar`` を差し替えて書きかけのファイルを置いてから失敗させる。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from devbase.errors import SnapshotCommandError, SnapshotError
from devbase.snapshot import manager as manager_mod
from devbase.snapshot.manager import SNAP_META_FILE, SnapshotManager

from .fake_tar import write_backup_outputs


@pytest.fixture(autouse=True)
def _group_env(monkeypatch):
    monkeypatch.setenv("DEVBASE_ACCOUNT_GROUP", "acme")


class FailingManager(SnapshotManager):
    """控えのコマンドの代わり。``fail`` が None なら成功し、"tar"・"meta"・"record" ならそこで失敗する。"""

    fail: str | None = None

    def _run_docker_tar(self, snap_dir, mode, command, volumes=None):
        write_backup_outputs(snap_dir, command)
        if self.fail == "tar":
            raise SnapshotCommandError("No space left on device", stderr="No space left on device")
        if self.fail == "meta":
            # 同じ名前のディレクトリを置き、続く meta.yml の書き込みを OSError で失敗させる
            (snap_dir / SNAP_META_FILE).mkdir()

    def _save_metadata(self, meta):
        if self.fail == "record":
            raise OSError("snapshot.yml is not writable")
        super()._save_metadata(meta)


def _files(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("fail", ["tar", "meta", "record"])
def test_failed_new_generation_removes_only_its_own_directory(tmp_path, fail):
    mgr = FailingManager(tmp_path)
    mgr.create(name="old")
    before = _files(tmp_path / "backups")
    mgr.fail = fail

    with pytest.raises(SnapshotError):
        mgr.create(name="new")

    assert not (tmp_path / "backups" / "new").exists()
    assert _files(tmp_path / "backups") == before


@pytest.mark.parametrize("full", [True, False], ids=["rebuild", "incremental"])
def test_failed_backup_keeps_an_existing_generation(tmp_path, full):
    mgr = FailingManager(tmp_path)
    mgr.create(name="old")
    before = _files(tmp_path / "backups")
    mgr.fail = "tar"

    with pytest.raises(SnapshotError):
        mgr.create(name="old", full=full)

    assert _files(tmp_path / "backups") == before


def test_failed_backup_keeps_an_existing_directory_without_archives(tmp_path):
    """アーカイブの有無でなく、この呼び出しで作ったかどうかで消すかを決める。"""
    existing = tmp_path / "backups" / "old"
    existing.mkdir(parents=True)
    (existing / "note.txt").write_text("keep")
    mgr = FailingManager(tmp_path)
    mgr.fail = "tar"

    with pytest.raises(SnapshotError):
        mgr.create(name="old", full=True)

    assert (existing / "note.txt").read_text() == "keep"


def test_undeletable_new_generation_warns_with_its_location(tmp_path, monkeypatch, caplog):
    def refuse(*args, **kwargs):
        raise PermissionError("denied")

    mgr = FailingManager(tmp_path)
    mgr.fail = "tar"
    monkeypatch.setattr(manager_mod.shutil, "rmtree", refuse)

    # 消せないことの例外でなく、控えの失敗の理由が返る
    with caplog.at_level("WARNING", logger="devbase"), \
            pytest.raises(SnapshotError, match="No space left on device"):
        mgr.create(name="new")

    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert any(str(tmp_path / "backups" / "new") in w for w in warnings)
