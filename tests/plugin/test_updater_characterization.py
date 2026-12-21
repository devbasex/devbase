"""現状固定テスト: プラグインの更新・移行・同期と、plugin のサブコマンドの振り分け (#577)

NOTE: 現状固定。期待値は仕様からではなく、#577 のリファクタリングの前のコードの出力から取った。
      update_plugin・_migrate_removed_plugin・sync_projects の構造を変えても、利用者から
      見える結果 (例外の文・ログ・登録の中身) が変わらないことを確かめる。
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import yaml

from devbase.errors import PluginError
from devbase.plugin.installer import parse_registry_yml
from devbase.plugin.models import AvailablePlugin, InstalledPlugin, RegisteredRepository
from devbase.plugin.registry import PluginRegistry
from devbase.plugin.syncer import sync_projects
from devbase.plugin.updater import _migrate_removed_plugin, update_plugin

URL = "https://github.com/testorg/testrepo.git"
DIR_NAME = "github.com--testorg--testrepo"


@pytest.fixture
def devbase_root(tmp_path):
    (tmp_path / "projects").mkdir()
    return tmp_path


@pytest.fixture
def registry(devbase_root):
    return PluginRegistry(devbase_root)


def _write_repo(devbase_root, plugins):
    """repos/<DIR_NAME>/ に registry.yml とプラグインのディレクトリを作る"""
    clone_dir = devbase_root / "repos" / DIR_NAME
    (clone_dir / ".git").mkdir(parents=True, exist_ok=True)
    for p in plugins:
        pdir = clone_dir / p["path"]
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "plugin.yml").write_text(yaml.dump({"name": p["name"], "version": "1.0.0"}))
        for proj in p.get("projects", []):
            (pdir / "projects" / proj).mkdir(parents=True, exist_ok=True)
    (clone_dir / "registry.yml").write_text(yaml.dump({
        "name": "testrepo",
        "plugins": [{"name": p["name"], "path": p["path"], "description": ""} for p in plugins],
    }))
    return clone_dir


def _register_repo(registry, plugins, local_path=f"repos/{DIR_NAME}"):
    registry.add_repository(RegisteredRepository(
        name="testrepo", url=URL, added_at=registry.now_iso(), local_path=local_path,
        plugins=[AvailablePlugin(name=p["name"], description="", path=p["path"]) for p in plugins],
    ))


def _install(registry, name, source=URL):
    registry.add(InstalledPlugin(
        name=name, version="1.0.0", source=source, installed_at=registry.now_iso(),
        path=f"repos/{DIR_NAME}/{name}",
    ))


def _messages(caplog, level=logging.INFO):
    return [r.getMessage() for r in caplog.records if r.levelno >= level]


# --- update_plugin ----------------------------------------------------------

def test_update_with_nothing_installed_logs_and_returns(registry, caplog):
    caplog.set_level(logging.INFO)
    with patch("devbase.plugin.updater._git_pull") as pull:
        assert update_plugin(registry) is None
    pull.assert_not_called()
    assert "No plugins installed" in _messages(caplog)


def test_update_unknown_name_raises(registry):
    _install(registry, "p1")
    with pytest.raises(PluginError) as e:
        update_plugin(registry, "missing")
    assert str(e.value) == "Plugin 'missing' is not installed"


def test_update_plugin_without_source_is_reported(registry):
    _install(registry, "p1", source="")
    with patch("devbase.plugin.updater._git_pull") as pull, pytest.raises(PluginError) as e:
        update_plugin(registry, "p1")
    pull.assert_not_called()
    assert str(e.value) == (
        "Some plugins failed to update:\n"
        "  - Plugin 'p1' has no source URL recorded. "
        "Use 'devbase plugin install <repo>:<name>' to reinstall."
    )


def test_update_plugin_whose_repository_is_not_registered_is_reported(registry):
    _install(registry, "p1")
    with patch("devbase.plugin.updater._git_pull") as pull, pytest.raises(PluginError) as e:
        update_plugin(registry, "p1")
    pull.assert_not_called()
    assert str(e.value) == (
        "Some plugins failed to update:\n"
        "  - Plugin 'p1': repository not found or has no local clone. "
        "Use 'devbase plugin repo add' to re-register."
    )


def test_update_plugin_whose_clone_is_missing_is_reported(registry, devbase_root):
    _register_repo(registry, [{"name": "p1", "path": "p1"}])
    _install(registry, "p1")
    with patch("devbase.plugin.updater._git_pull") as pull, pytest.raises(PluginError) as e:
        update_plugin(registry, "p1")
    pull.assert_not_called()
    assert str(e.value) == (
        "Some plugins failed to update:\n"
        f"  - Plugin 'p1': clone directory not found: {devbase_root / 'repos' / DIR_NAME}"
    )


def test_update_pull_failure_is_reported_and_metadata_untouched(registry, devbase_root):
    _write_repo(devbase_root, [{"name": "p1", "path": "p1", "projects": ["proj1"]}])
    _register_repo(registry, [{"name": "p1", "path": "p1"}])
    _install(registry, "p1")
    with patch("devbase.plugin.updater._git_pull", side_effect=PluginError("pull failed")), \
            pytest.raises(PluginError) as e:
        update_plugin(registry, "p1")
    assert str(e.value) == "Some plugins failed to update:\n  - pull failed"
    assert registry.get("p1").version == "1.0.0"


def test_update_collects_every_error_and_still_syncs(registry, devbase_root):
    """エラーは 1 件目で止めずに集め、最後に同期してから 1 つの例外で返す"""
    _write_repo(devbase_root, [{"name": "p1", "path": "p1", "projects": ["proj1"]}])
    _register_repo(registry, [{"name": "p1", "path": "p1"}])
    _install(registry, "p1")
    _install(registry, "p0", source="")
    with patch("devbase.plugin.updater._git_pull"), pytest.raises(PluginError) as e:
        update_plugin(registry)
    lines = str(e.value).splitlines()
    assert lines[0] == "Some plugins failed to update:"
    assert lines[1:] == [
        "  - Plugin 'p0' has no source URL recorded. "
        "Use 'devbase plugin install <repo>:<name>' to reinstall.",
    ]
    assert (devbase_root / "projects" / "proj1").is_symlink()


def test_update_second_plugin_of_pulled_repo_is_skipped(registry, devbase_root, caplog):
    caplog.set_level(logging.INFO)
    _write_repo(devbase_root, [
        {"name": "p1", "path": "p1", "projects": ["proj1"]},
        {"name": "p2", "path": "p2", "projects": ["proj2"]},
    ])
    _register_repo(registry, [{"name": "p1", "path": "p1"}, {"name": "p2", "path": "p2"}])
    _install(registry, "p1")
    _install(registry, "p2")
    with patch("devbase.plugin.updater._git_pull"):
        update_plugin(registry)
    assert "Skip: 'p2' (repo already pulled and refreshed)" in _messages(caplog)


# --- _migrate_removed_plugin ------------------------------------------------

def test_migration_warns_unmapped_projects_and_skips_installed_targets(
        registry, devbase_root, caplog):
    """移行先に無いプロジェクトは警告し、既に入っている移行先は登録し直さない"""
    caplog.set_level(logging.INFO)
    clone_dir = _write_repo(devbase_root, [
        {"name": "new-a", "path": "new-a", "projects": ["proj1"]},
        {"name": "new-b", "path": "new-b", "projects": ["proj2"]},
    ])
    _register_repo(registry, [{"name": "new-a", "path": "new-a"}])
    _install(registry, "old")
    _install(registry, "new-b")
    old = registry.get("old")
    before_b = registry.get("new-b")

    result = _migrate_removed_plugin(
        registry, old, clone_dir, parse_registry_yml(clone_dir),
        pre_pull_projects={"proj1", "proj2", "gone"},
    )

    assert result is True
    assert registry.get("old") is None
    assert registry.get("new-a").path == f"repos/{DIR_NAME}/new-a"
    assert registry.get("new-b") == before_b
    messages = [r.getMessage() for r in caplog.records if r.name == "devbase.plugin.updater"]
    assert messages == [
        "  Migrating 'old' (3 projects):",
        "    -> 'new-a' (1 projects)",
        "    -> 'new-b' (1 projects)",
        "    1 project(s) not found in source:",
        "      - gone",
        "  Skip: 'new-b' already installed",
    ]


def test_migration_without_repository_removes_old_but_registers_nothing(
        registry, devbase_root):
    """リポジトリの登録が無いと、旧登録を消したうえで移行先を登録しない"""
    clone_dir = _write_repo(devbase_root, [{"name": "new-a", "path": "new-a", "projects": ["proj1"]}])
    _install(registry, "old")
    old = registry.get("old")

    result = _migrate_removed_plugin(
        registry, old, clone_dir, parse_registry_yml(clone_dir), pre_pull_projects={"proj1"},
    )

    assert result is True
    assert registry.get("old") is None
    assert registry.get("new-a") is None


# --- sync_projects ----------------------------------------------------------

def test_sync_skips_project_shadowed_by_real_directory(registry, devbase_root, caplog):
    caplog.set_level(logging.INFO)
    _write_repo(devbase_root, [{"name": "p1", "path": "p1", "projects": ["proj1", "proj2"]}])
    _register_repo(registry, [{"name": "p1", "path": "p1"}])
    _install(registry, "p1")
    (devbase_root / "projects" / "proj1").mkdir()

    assert sync_projects(registry) == 1

    assert not (devbase_root / "projects" / "proj1").is_symlink()
    assert (devbase_root / "projects" / "proj2").is_symlink()
    assert "  Skip: proj1 (real directory exists)" in _messages(caplog)
    assert "Synced 1 project(s) from 1 plugin(s)" in _messages(caplog)


def test_sync_quiet_logs_nothing_for_skips(registry, devbase_root, caplog):
    caplog.set_level(logging.INFO)
    _write_repo(devbase_root, [{"name": "p1", "path": "p1", "projects": ["proj1"]}])
    _register_repo(registry, [{"name": "p1", "path": "p1"}])
    _install(registry, "p1")
    (devbase_root / "projects" / "proj1").mkdir()

    assert sync_projects(registry, verbose=False) == 0
    assert not any("Skip" in m or "Synced" in m for m in _messages(caplog))


# --- cmd_plugin の振り分け --------------------------------------------------

@pytest.mark.parametrize("subcommand", [None, "unknown"])
def test_cmd_plugin_without_known_subcommand_lists_them(devbase_root, caplog, subcommand):
    from devbase.commands.plugin import cmd_plugin

    assert cmd_plugin(devbase_root, SimpleNamespace(subcommand=subcommand)) == 1
    assert _messages(caplog, logging.ERROR) == [
        "サブコマンドを指定してください: list, install, uninstall, update, info, sync, "
        "migrate, repo, create",
    ]
