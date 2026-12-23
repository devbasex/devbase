"""Plugin registry management - handles plugins.yml"""

import os
import tempfile
import yaml
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from devbase.errors import PluginError
from devbase.log import get_logger

from .models import InstalledPlugin, RegisteredRepository, AvailablePlugin

logger = get_logger("devbase.plugin.registry")


class PluginRegistry:
    """Manages the plugins.yml file"""

    def __init__(self, devbase_root: Path):
        self.devbase_root = devbase_root
        self.registry_file = devbase_root / 'plugins.yml'

    def _load(self) -> dict:
        """Load plugins.yml

        空の登録を返すのはファイルが無いときだけ。読めないファイルを空とみなすと、続く
        保存と同期が登録と symlink を失わせるため、PluginError で止める (#589)。
        """
        if not self.registry_file.exists():
            return {'repositories': [], 'installed_plugins': []}
        try:
            with open(self.registry_file) as f:
                data = yaml.safe_load(f)
        except (OSError, ValueError, yaml.YAMLError) as e:
            raise self._unreadable(e) from e
        if not isinstance(data, dict):
            raise self._unreadable("最上位が辞書ではありません")
        return data

    def _unreadable(self, reason: object) -> PluginError:
        return PluginError(
            f"{self.registry_file} を読めません: {reason}\n"
            "登録を失わないよう、このファイルは変えていません。直してからやり直してください。"
        )

    def _save(self, data: dict) -> None:
        """Save plugins.yml (atomic write via temp file + rename)"""
        dir_path = self.registry_file.parent
        try:
            fd, tmp_path = tempfile.mkstemp(
                dir=dir_path, suffix='.tmp', prefix='.plugins-'
            )
            with os.fdopen(fd, 'w') as f:
                yaml.dump(data, f, default_flow_style=False, allow_unicode=True,
                          sort_keys=False)
            os.replace(tmp_path, self.registry_file)
        except OSError as e:
            # 一時ファイルが残っていれば削除
            if 'tmp_path' in locals() and os.path.exists(tmp_path):
                os.unlink(tmp_path)
            logger.error("plugins.ymlの保存に失敗しました: %s", e)
            raise

    def list_installed(self) -> list[InstalledPlugin]:
        """List all installed plugins"""
        data = self._load()
        return [InstalledPlugin.from_dict(p) for p in data['installed_plugins']]

    def get(self, name: str) -> Optional[InstalledPlugin]:
        """Get an installed plugin by name"""
        for p in self.list_installed():
            if p.name == name:
                return p
        return None

    def add(self, plugin: InstalledPlugin) -> None:
        """Add a plugin to the registry"""
        self.add_many([plugin])

    @staticmethod
    def _apply_plugins(data: dict, plugins: list[InstalledPlugin]) -> None:
        """Upsert `plugins` into `data['installed_plugins']` (in place).

        Duplicate names within `plugins` are de-duplicated (last one wins) so a
        caller passing the same plugin twice can't leave two conflicting entries
        in plugins.yml.  Does not touch disk — callers persist `data` once.
        """
        if not plugins:
            return
        # Keep only the last entry per name; dict preserves insertion order so
        # the surviving entries stay in the order they were last supplied.
        unique = list({p.name: p for p in plugins}.values())
        names = {p.name for p in unique}
        data['installed_plugins'] = [
            p for p in data['installed_plugins'] if p['name'] not in names
        ]
        data['installed_plugins'].extend(p.to_dict() for p in unique)

    @staticmethod
    def _apply_repositories(
        data: dict, repos: list[RegisteredRepository],
    ) -> None:
        """Upsert `repos` into `data['repositories']` (in place).

        Duplicate names (last one wins) are de-duplicated so accumulating the
        same repo twice can't leave two conflicting rows.  Does not touch disk.
        """
        if not repos:
            return
        unique = list({r.name: r for r in repos}.values())
        names = {r.name for r in unique}
        data['repositories'] = [
            r for r in data['repositories'] if r['name'] not in names
        ]
        data['repositories'].extend(r.to_dict() for r in unique)

    def add_many(self, plugins: list[InstalledPlugin]) -> None:
        """Add/replace multiple plugins with a single load+save.

        Saving plugins.yml once for a batch avoids the repeated read+atomic
        rewrite that calling add() per plugin would incur (e.g. during
        migration of many legacy installs).

        Duplicate names within `plugins` are de-duplicated (last one wins) so a
        caller passing the same plugin twice can't leave two conflicting entries
        in plugins.yml."""
        if not plugins:
            return
        data = self._load()
        self._apply_plugins(data, plugins)
        self._save(data)

    def save_migration(
        self,
        repositories: list[RegisteredRepository],
        plugins: list[InstalledPlugin],
    ) -> None:
        """Persist repository + plugin updates from a migration in ONE save.

        migrate() clones each legacy repo and rewrites each plugin's path; both
        the refreshed repository rows (local_path + plugin list) and the plugin
        path rewrites must land durably *before* any old copy is deleted.  This
        applies both sets of upserts to a single loaded snapshot and writes
        plugins.yml exactly once, so the save count stays O(1) regardless of how
        many repos were cloned (rather than one save per cloned repo)."""
        if not repositories and not plugins:
            return
        data = self._load()
        self._apply_repositories(data, repositories)
        self._apply_plugins(data, plugins)
        self._save(data)

    def remove(self, name: str) -> bool:
        """Remove a plugin from the registry. Returns True if found."""
        data = self._load()
        original_len = len(data['installed_plugins'])
        data['installed_plugins'] = [
            p for p in data['installed_plugins'] if p['name'] != name
        ]
        if len(data['installed_plugins']) < original_len:
            self._save(data)
            return True
        return False

    def get_plugins_dir(self) -> Path:
        """Get the plugins directory path (used for --link installs only)"""
        return self.devbase_root / 'plugins'

    def get_repos_dir(self) -> Path:
        """Get the repos directory path (persistent git clones)"""
        return self.devbase_root / 'repos'

    def get_projects_dir(self) -> Path:
        """Get the projects directory path"""
        return self.devbase_root / 'projects'

    @staticmethod
    def now_iso() -> str:
        """Current time in ISO format"""
        return datetime.now(timezone.utc).isoformat()

    # ── Repository management ───────────────────────────────────

    def list_repositories(self) -> list[RegisteredRepository]:
        """List all registered repositories"""
        data = self._load()
        return [RegisteredRepository.from_dict(r) for r in data['repositories']]

    def get_repository(self, name: str) -> Optional[RegisteredRepository]:
        """Get a registered repository by name"""
        for repo in self.list_repositories():
            if repo.name == name:
                return repo
        return None

    def get_repository_by_url(self, url: str) -> Optional[RegisteredRepository]:
        """Get a registered repository by URL"""
        for repo in self.list_repositories():
            if repo.url == url:
                return repo
        return None

    def add_repository(self, repo: RegisteredRepository) -> None:
        """Add or update a repository in the registry"""
        data = self._load()
        self._apply_repositories(data, [repo])
        self._save(data)

    def remove_repository(self, name: str) -> bool:
        """Remove a repository from the registry. Returns True if found."""
        data = self._load()
        original_len = len(data['repositories'])
        data['repositories'] = [
            r for r in data['repositories'] if r['name'] != name
        ]
        if len(data['repositories']) < original_len:
            self._save(data)
            return True
        return False

    def find_plugin_in_repos(
        self, plugin_name: str,
    ) -> Optional[tuple[RegisteredRepository, AvailablePlugin]]:
        """Find a plugin across all registered repositories"""
        for repo in self.list_repositories():
            plugin = repo.find_plugin(plugin_name)
            if plugin:
                return (repo, plugin)
        return None
