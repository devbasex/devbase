"""NDF 12.4.49 に設定を合わせた記録と、対応の前の設定の値が残っていることを確かめる (#580)。

対応の前の設定は data/before/ に写してある。12.4.49 の旧いキーの書き換え（`ndf settings upgrades`）は
このリポジトリでは 0 件だったので、写しの値はどれも同じパスに同じ値で残っていなければならない。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
NDF_DIR = REPO_ROOT / ".ndf"
BEFORE_DIR = Path(__file__).resolve().parent / "data" / "before"

# Issue #580 の表の項目のうち、人の承認が要らないもの
ITEMS = ["regenerate", "worktree-deps"]
# 人の承認が要る項目と、オーナーが 2026-12-22 に決めた結果の記録（Issue #580 の「ndf supervisor の追記」）
DECIDED_STATES = {
    "boundary-paths": "done",
    "phase": "done",
    "verify-environments": "declined",
}
# 触れる変更が人の承認を待つ所として、オーナーが決めた 5 か所
BOUNDARY_PATHS = {
    "containers/base/**",
    "install.sh",
    "lib/devbase/snapshot/**",
    "lib/devbase/volume/**",
    "lib/devbase/env/**",
}
DONE_STATES = {"done", "declined", "not_applicable"}
# NDF が自分で書く解析の記録（利用者の値ではない）は比べない
NDF_WRITTEN = {("analysis",)}


def _leaves(value, path=()):
    """JSON の値を、葉のパス → 値の組へ開く。"""
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _leaves(child, path + (key,))
    else:
        yield path, value


def _lookup(value, path):
    for key in path:
        if not isinstance(value, dict) or key not in value:
            raise KeyError(".".join(path))
        value = value[key]
    return value


@pytest.mark.parametrize("item", ITEMS)
def test_upgrade_item_is_recorded(item):
    record = json.loads((NDF_DIR / "upgrades.json").read_text(encoding="utf-8"))
    assert record["version"] == 1
    entry = record["items"].get(item)
    assert entry is not None, f"{item} が .ndf/upgrades.json に記録されていない"
    assert entry["state"] in DONE_STATES
    if entry["state"] == "declined":
        assert entry.get("reason"), f"{item} を行わない理由が無い"


@pytest.mark.parametrize("name", ["project.json", "worktree.json"])
def test_settings_before_upgrade_are_kept(name):
    before = json.loads((BEFORE_DIR / name).read_text(encoding="utf-8"))
    after = json.loads((NDF_DIR / name).read_text(encoding="utf-8"))
    changed = []
    for path, value in _leaves(before):
        if any(path[: len(prefix)] == prefix for prefix in NDF_WRITTEN):
            continue
        try:
            if _lookup(after, path) != value:
                changed.append(".".join(path))
        except KeyError:
            changed.append(".".join(path))
    assert changed == [], f"{name} の対応の前の値が変わった: {changed}"


@pytest.mark.parametrize("item", sorted(DECIDED_STATES))
def test_approved_item_is_recorded_as_decided(item):
    record = json.loads((NDF_DIR / "upgrades.json").read_text(encoding="utf-8"))
    entry = record["items"].get(item)
    assert entry is not None, f"{item} が .ndf/upgrades.json に記録されていない"
    assert entry["state"] == DECIDED_STATES[item]
    if entry["state"] == "declined":
        assert entry.get("reason"), f"{item} を行わない理由が無い"


def test_phase_is_early():
    settings = json.loads((NDF_DIR / "project.json").read_text(encoding="utf-8"))
    assert settings.get("phase") == "early"


def test_boundary_paths_are_the_approved_ones():
    pace = NDF_DIR / "pace.json"
    assert pace.is_file(), "boundary_paths を書く .ndf/pace.json が無い"
    paths = json.loads(pace.read_text(encoding="utf-8")).get("boundary_paths", [])
    assert sorted(paths) == sorted(BOUNDARY_PATHS)
