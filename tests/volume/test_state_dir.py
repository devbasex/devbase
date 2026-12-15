"""起動の後の処理で、インスタンスごとの状態のボリュームの所有者を揃える (#574)

空の ``devbase_state_<i>`` は root の所有で ``/persistent/state`` に付き、NDF (開発ユーザー)
が ``$NDF_STATE_HOME`` を作れない。``prepare_state_dir`` は ``docker exec -u 0`` を 1 回打ち、
``/persistent/state`` の所有者をホームの所有者へ揃える。手順は一時のディレクトリに当てて
確かめる。``chown`` は差し替えて呼び出しを見る。
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from devbase.volume import state


def test_runs_one_docker_exec_as_root():
    calls = []

    def runner(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    assert state.prepare_state_dir("proj-a-dev-1", runner=runner) is True

    assert len(calls) == 1
    cmd = calls[0]
    assert cmd[:7] == ["docker", "exec", "-u", "0", "proj-a-dev-1", "sh", "-c"]
    assert "/persistent/state" in cmd[7]
    assert "-R" not in cmd[7]


def test_failure_returns_false_without_raising():
    def failing(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, "", "no such container")

    def raising(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 10)

    assert state.prepare_state_dir("x", runner=failing) is False
    assert state.prepare_state_dir("x", runner=raising) is False


@pytest.fixture
def fake_bin(tmp_path: Path) -> Path:
    """呼ばれた引数を記録する chown を PATH の先頭へ置く"""
    path = tmp_path / "fakebin"
    path.mkdir()
    chown = path / "chown"
    chown.write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/chown.log"\n')
    chown.chmod(0o755)
    return path


def _run(home: Path, state_dir: Path, fake_bin: Path, stat_stub: str | None = None):
    if stat_stub is not None:
        stat = fake_bin / "stat"
        stat.write_text(stat_stub)
        stat.chmod(0o755)
    env = {**os.environ, "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"}
    return subprocess.run(
        ["sh", "-c", state.state_fix_script(str(home), str(state_dir))],
        env=env, capture_output=True, text=True)


def _chowns(tmp_path: Path) -> list[str]:
    log = tmp_path / "chown.log"
    return log.read_text().splitlines() if log.exists() else []


def test_missing_state_dir_does_nothing(tmp_path: Path, fake_bin: Path):
    home = tmp_path / "home"
    home.mkdir()

    result = _run(home, tmp_path / "state", fake_bin)

    assert result.returncode == 0, result.stderr
    assert _chowns(tmp_path) == []


def test_same_owner_does_nothing(tmp_path: Path, fake_bin: Path):
    home = tmp_path / "home"
    home.mkdir()
    state_dir = tmp_path / "state"
    state_dir.mkdir()

    result = _run(home, state_dir, fake_bin)

    assert result.returncode == 0, result.stderr
    assert _chowns(tmp_path) == []


def test_root_owned_state_dir_is_aligned_to_the_home(tmp_path: Path, fake_bin: Path):
    """状態の置き場が root、ホームが開発ユーザーなら、置き場 1 つだけを揃える"""
    home = tmp_path / "home"
    home.mkdir()
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    stub = (
        "#!/bin/sh\n"
        'for a in "$@"; do last="$a"; done\n'
        'case "$last" in */state) echo 0:0 ;; *) echo 1000:1000 ;; esac\n'
    )

    result = _run(home, state_dir, fake_bin, stat_stub=stub)

    assert result.returncode == 0, result.stderr
    assert _chowns(tmp_path) == [f"1000:1000 {state_dir}"]
