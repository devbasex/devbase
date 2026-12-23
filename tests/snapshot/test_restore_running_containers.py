"""復元の前に、対象ボリュームを付けた稼働中のコンテナを確かめる (#587)

``snapshot restore`` は対象ボリュームの直下を消してから書き戻す。付けたまま動いている
コンテナがあれば、名前を挙げて、復元前バックアップも消去も行わずに止まる。
コマンドの入口から呼び、差し替えるのは ``docker`` の呼び出しだけにする。
"""

from __future__ import annotations

import io
import subprocess
from argparse import Namespace
from pathlib import Path

import pytest
import yaml

from devbase.commands.snapshot import cmd_snapshot
from devbase.snapshot.manager import SnapshotManager

from .fake_tar import write_backup_outputs

SHARED = "devbase_home_ubuntu"
GROUP = "devbase_home_initech"
VOLUMES = {"ai": SHARED, "group": GROUP}


class FakeDocker:
    """``docker`` の呼び出しを記録し、稼働中のコンテナの状態で答える。"""

    def __init__(self):
        self.calls: list[list[str]] = []
        #: 稼働中のコンテナ → 付けたボリューム
        self.running: dict[str, list[str]] = {}
        self.ps_fails = False

    def __call__(self, cmd, **kwargs) -> subprocess.CompletedProcess:
        assert cmd[0] == "docker", f"docker のほかは呼ばない想定: {cmd}"
        self.calls.append(list(cmd))
        rc, out, err = 0, "", ""
        if self._is_ps(cmd):
            if self.ps_fails:
                rc, err = 1, "Cannot connect to the Docker daemon"
            else:
                out = "".join(f"{name}\n" for name in self._users(cmd))
        elif cmd[1] == "run" and "--listed-incremental=/backup/" in cmd[-1]:
            [backup] = [a for a in cmd if a.endswith(":/backup")]
            write_backup_outputs(Path(backup.removesuffix(":/backup")), cmd[-1])
        if rc and kwargs.get("check"):
            raise subprocess.CalledProcessError(rc, cmd, out, err)
        return subprocess.CompletedProcess(cmd, rc, out, err)

    @staticmethod
    def _is_ps(cmd) -> bool:
        return cmd[1] == "ps" or cmd[1:3] == ["container", "ls"]

    def _users(self, cmd) -> list[str]:
        """``volume=`` の絞り込みは、本物と同じく複数あれば「どれかに当たる」。"""
        wanted = {a.split("volume=", 1)[1] for a in cmd if "volume=" in a}
        return [name for name, volumes in self.running.items()
                if not wanted or wanted & set(volumes)]

    def runs(self) -> list[list[str]]:
        return [c for c in self.calls if c[1] == "run"]

    def checks_before_clear(self) -> int:
        """消去のコマンドより前に行った、稼働中のコンテナの確認の回数。"""
        clear = SnapshotManager.clear_command(VOLUMES)
        [first, *_] = [i for i, c in enumerate(self.calls)
                       if c[1] == "run" and clear in c[-1]]
        return sum(self._is_ps(c) for c in self.calls[:first])


@pytest.fixture
def docker(monkeypatch):
    monkeypatch.delenv("DEVBASE_ACCOUNT_GROUP", raising=False)
    # 端末から流しても確認の問いを待たない
    monkeypatch.setattr("sys.stdin", io.StringIO())
    fake = FakeDocker()
    monkeypatch.setattr(subprocess, "run", fake)
    return fake


@pytest.fixture
def root(tmp_path):
    snap_dir = tmp_path / "backups" / "X"
    snap_dir.mkdir(parents=True)
    (snap_dir / "full.tar.zst").write_text("archive")
    (snap_dir / "snapshot.snar").write_text("snar")
    (snap_dir / "meta.yml").write_text(yaml.safe_dump({
        "name": "X", "type": "full", "files": ["full.tar.zst"],
        "incremental_count": 0, "volumes": VOLUMES,
    }))
    return tmp_path


def _restore(root: Path) -> int:
    return cmd_snapshot(root, Namespace(subcommand="restore", name="X", point=None))


def _assert_nothing_touched(root: Path, docker: FakeDocker) -> None:
    assert docker.runs() == [], "ボリュームに触る docker run を打たない"
    assert [p.name for p in (root / "backups").iterdir()] == ["X"], \
        "復元前バックアップを作らない"


@pytest.mark.parametrize("volume", [SHARED, GROUP])
def test_restore_stops_when_a_running_container_uses_a_target_volume(
        root, docker, caplog, volume):
    """対象のどのボリュームでも、使うコンテナの名前と止め方を伝え、何も消さずに止まる。"""
    docker.running = {"proj-a-dev-1": [volume], "proj-b-db-1": ["proj-b_data"]}

    assert _restore(root) == 1

    _assert_nothing_touched(root, docker)
    errors = "\n".join(r.getMessage() for r in caplog.records if r.levelname == "ERROR")
    assert "proj-a-dev-1" in errors
    assert "devbase down" in errors
    # devbase down はローテーションで戻す世代を消し得るので、減らさない止め方も伝える
    assert "docker stop" in errors
    assert "proj-b-db-1" not in errors


def test_restore_checks_containers_before_clearing_and_proceeds_when_unused(root, docker):
    """対象を使うコンテナが無ければ、確かめたうえで消去と書き戻しへ進む。"""
    docker.running = {"proj-b-db-1": ["proj-b_data"]}

    assert _restore(root) == 0

    assert docker.checks_before_clear() >= 1


def test_restore_stops_when_running_containers_cannot_be_checked(root, docker):
    """稼働中のコンテナを確かめられなければ、確かめないまま消さずに止まる。"""
    docker.ps_fails = True

    assert _restore(root) == 1

    _assert_nothing_touched(root, docker)


def test_restore_stops_when_docker_is_missing(root, docker, monkeypatch):
    """``docker`` コマンドが無くても、例外を外へ出さずに同じく止まる。"""
    def missing(cmd, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", cmd[0])
    monkeypatch.setattr(subprocess, "run", missing)

    assert _restore(root) == 1

    _assert_nothing_touched(root, docker)
