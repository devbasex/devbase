"""dev のインスタンスの NDF の状態の置き場とホスト名 (#574)

dev コンテナを作り直すと、コンテナの書き込み層とコンテナ ID 由来のホスト名が変わる。
NDF は状態を ``$NDF_STATE_HOME`` に置き、マシンをホスト名で見分けるので、作り直しの後も
次が同じでなければならない。生成する compose で確かめる。

- ``NDF_STATE_HOME`` が dev のインスタンスごとの名前付きボリュームの中を指す
  (コンテナを作り直してもボリュームは残る)。同じグループの dev-1 と dev-2 で混ざらない
- ホスト名が compose に書かれ、生成し直しても変わらない。dev-1 と dev-2 で違う

Docker には触らない。ボリュームの作成は ``_volume_exists`` と ``create_volume`` を置き換える。
"""

from __future__ import annotations

import posixpath

import pytest

from devbase.volume import compose, manager
from tests.volume.conftest import load_scaled, write_compose


# 全コンテナ・グループ・作業場所で共有する置き場。NDF の状態を置くと別のインスタンスと混ざる
_SHARED_TARGETS = {"/persistent/ai", "/persistent/group", "/work"}


@pytest.fixture
def in_tmp_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DEV_SERVICE_NAME", raising=False)
    monkeypatch.delenv("NDF_STATE_HOME", raising=False)
    monkeypatch.setenv("DEVBASE_ACCOUNT_GROUP", "acme")  # up が宣言から置いた後 (#315)
    return tmp_path


def _env_value(service: dict, name: str):
    env = service.get("environment")
    if isinstance(env, dict):
        return env.get(name)
    if isinstance(env, list):
        for entry in env:
            if isinstance(entry, str) and entry.split("=", 1)[0].strip() == name:
                return entry.split("=", 1)[1].strip() if "=" in entry else None
    return None


def _mounts(service: dict) -> list[tuple[str, str]]:
    """``(source, target)`` の一覧 (短い記法と長い記法)"""
    result = []
    for vol in service.get("volumes", []):
        if isinstance(vol, str):
            parts = vol.split(":")
            if len(parts) >= 2:
                result.append((parts[0], parts[1]))
        elif isinstance(vol, dict):
            result.append((vol.get("source"), vol.get("target")))
    return result


def _state_location(scaled: dict, service_name: str) -> tuple[str, str]:
    """``NDF_STATE_HOME`` が指す ``(ボリューム名, ボリュームの中の位置)`` を返す。

    ``NDF_STATE_HOME`` を含むマウントのうち最も深いものを、その置き場とみなす。
    """
    service = scaled["services"][service_name]
    state_home = _env_value(service, "NDF_STATE_HOME")
    assert state_home, f"{service_name} に NDF_STATE_HOME が無い"
    assert posixpath.isabs(state_home), state_home
    state_home = posixpath.normpath(state_home)

    covering = [
        (source, posixpath.normpath(target))
        for source, target in _mounts(service)
        if source and target and (
            state_home == posixpath.normpath(target)
            or state_home.startswith(posixpath.normpath(target).rstrip("/") + "/"))
    ]
    assert covering, f"{service_name} の NDF_STATE_HOME ({state_home}) がボリュームの外にある"
    source, target = max(covering, key=lambda st: len(st[1]))
    return source, posixpath.relpath(state_home, target)


def test_state_home_is_on_a_named_volume_that_survives_recreation(in_tmp_cwd):
    """作り直しても中身が残る: NDF_STATE_HOME が external の名前付きボリュームの中を指す。

    コンテナの書き込み層 (今の ~/.local/state/ndf) や共有の置き場ではない。
    """
    write_compose(in_tmp_cwd, {"dev": {"image": "dev:latest"}})

    compose.generate_scaled_compose(scale=1)
    scaled = load_scaled(in_tmp_cwd)

    source, _ = _state_location(scaled, "dev-1")
    service = scaled["services"]["dev-1"]
    target = dict((s, t) for s, t in _mounts(service))[source]
    assert target not in _SHARED_TARGETS, (
        f"NDF_STATE_HOME が共有の置き場 {target} にある")
    assert "/" not in source, f"{source} は名前付きボリュームではない"
    assert scaled["volumes"][source] == {"external": True}


def test_state_home_differs_between_instances_of_the_same_group(in_tmp_cwd):
    """同じグループの dev-1 と dev-2 の NDF_STATE_HOME が別の場所を指す。"""
    write_compose(in_tmp_cwd, {"dev": {"image": "dev:latest"}})

    compose.generate_scaled_compose(scale=2)
    scaled = load_scaled(in_tmp_cwd)

    dev1_volume, _ = _state_location(scaled, "dev-1")
    dev2_volume, _ = _state_location(scaled, "dev-2")
    assert dev1_volume != dev2_volume


def test_state_home_is_the_same_after_regenerating(in_tmp_cwd):
    """作り直し (構成の生成し直し) の前後で、同じインスタンスの置き場が変わらない。"""
    write_compose(in_tmp_cwd, {"dev": {"image": "dev:latest"}})

    compose.generate_scaled_compose(scale=2)
    before = load_scaled(in_tmp_cwd)
    compose.generate_scaled_compose(scale=2)
    after = load_scaled(in_tmp_cwd)

    for name in ("dev-1", "dev-2"):
        assert _state_location(before, name) == _state_location(after, name)


def test_ensure_volumes_creates_the_state_volumes(in_tmp_cwd, monkeypatch):
    """compose が external で宣言する状態のボリュームを、起動の前に作る。

    作られていないと external のボリュームが無いため ``docker compose up`` が落ちる。
    """
    write_compose(in_tmp_cwd, {"dev": {"image": "dev:latest"}})
    compose.generate_scaled_compose(scale=2)
    scaled = load_scaled(in_tmp_cwd)
    state_volumes = {_state_location(scaled, name)[0] for name in ("dev-1", "dev-2")}

    created: set[str] = set()
    monkeypatch.setattr(manager.VolumeManager, "_volume_exists",
                        lambda self, name: name in created)

    def create_volume(self, name):
        created.add(name)
        return True

    monkeypatch.setattr(manager.VolumeManager, "create_volume", create_volume)

    manager.VolumeManager().ensure_volumes(2)

    assert state_volumes <= created


def test_hostname_is_fixed_and_the_same_after_regenerating(in_tmp_cwd):
    """ホスト名を compose に書く。書かないとコンテナ ID になり、作り直すと変わる。"""
    write_compose(in_tmp_cwd, {"dev": {"image": "dev:latest"}})

    compose.generate_scaled_compose(scale=2)
    before = load_scaled(in_tmp_cwd)["services"]
    compose.generate_scaled_compose(scale=2)
    after = load_scaled(in_tmp_cwd)["services"]

    for name in ("dev-1", "dev-2"):
        assert before[name].get("hostname"), f"{name} にホスト名が無い"
        assert before[name]["hostname"] == after[name]["hostname"]


def test_hostname_differs_between_instances(in_tmp_cwd):
    """dev-1 と dev-2 は NDF から別のマシンに見える。"""
    write_compose(in_tmp_cwd, {"dev": {"image": "dev:latest"}})

    compose.generate_scaled_compose(scale=2)
    services = load_scaled(in_tmp_cwd)["services"]

    assert services["dev-1"].get("hostname")
    assert services["dev-1"].get("hostname") != services["dev-2"].get("hostname")


def test_hostname_is_not_written_when_the_dev_shares_the_host_network(in_tmp_cwd):
    """network_mode: host の dev にはホスト名を書かない (Docker が退けるため)。"""
    write_compose(in_tmp_cwd, {"dev": {"image": "dev:latest", "network_mode": "host"}})

    compose.generate_scaled_compose(scale=1)
    service = load_scaled(in_tmp_cwd)["services"]["dev-1"]

    assert "hostname" not in service
