"""Plugin updater - handles update and migration operations"""

from pathlib import Path
from typing import Optional

from devbase.errors import PluginError
from devbase.log import get_logger

from .installer import parse_registry_yml
from .models import InstalledPlugin, RegistryInfo
from .registry import PluginRegistry
from .repo_manager import _git_pull
from .requirements import warn_unmet_devbase_requirement
from .syncer import sync_projects, discover_projects

logger = get_logger("devbase.plugin.updater")


def _discover_source_projects(
    clone_dir: Path, reg_info: RegistryInfo,
) -> dict[str, str]:
    """Build project_name -> plugin_name mapping from source repository."""
    project_to_plugin: dict[str, str] = {}
    for entry in reg_info.plugins:
        plugin_path = clone_dir / entry.path.rstrip('/')
        for proj_name in discover_projects(plugin_path):
            project_to_plugin[proj_name] = entry.name
    return project_to_plugin


def _migrate_removed_plugin(
    registry: PluginRegistry,
    plugin: InstalledPlugin,
    clone_dir: Path,
    reg_info: RegistryInfo,
    pre_pull_projects: Optional[set[str]] = None,
) -> bool:
    """Migrate a plugin that no longer exists in the source.

    Detects which new plugins contain the old plugin's projects
    and replaces the old plugin with them.

    Args:
        pre_pull_projects: Project names captured BEFORE git pull.
            If provided, used instead of reading the (now-updated) working tree
            so that renamed/moved plugin directories are still detected.
    """
    old_projects = _old_plugin_projects(registry, plugin, pre_pull_projects)

    if not old_projects:
        logger.info("  Plugin '%s' has no projects — removing", plugin.name)
        registry.remove(plugin.name)
        return True

    project_to_plugin = _discover_source_projects(clone_dir, reg_info)

    replacement_plugins, unmapped_projects = _group_by_new_plugin(old_projects, project_to_plugin)

    if not replacement_plugins:
        logger.error("No replacement found for plugin '%s' projects", plugin.name)
        return False

    logger.info("  Migrating '%s' (%d projects):", plugin.name, len(old_projects))
    for new_name, projects in sorted(replacement_plugins.items()):
        logger.info("    -> '%s' (%d projects)", new_name, len(projects))
    if unmapped_projects:
        logger.warning("    %d project(s) not found in source:", len(unmapped_projects))
        for p in unmapped_projects:
            logger.warning("      - %s", p)

    registry.remove(plugin.name)

    _register_replacements(registry, plugin, clone_dir, reg_info, sorted(replacement_plugins))
    return True


def _old_plugin_projects(
    registry: PluginRegistry,
    plugin: InstalledPlugin,
    pre_pull_projects: Optional[set[str]],
) -> set[str]:
    """移行元のプラグインが持っていたプロジェクト名 (pull の前に控えたものがあればそれ)"""
    if pre_pull_projects is not None:
        return pre_pull_projects
    old_plugin_dir = registry.devbase_root / plugin.path
    if old_plugin_dir.is_dir():
        return set(discover_projects(old_plugin_dir))
    return set()


def _group_by_new_plugin(
    old_projects: set[str],
    project_to_plugin: dict[str, str],
) -> tuple[dict[str, list[str]], list[str]]:
    """プロジェクトを移行先のプラグインごとに分ける。移行先が無いものは 2 つ目に返す"""
    replacement_plugins: dict[str, list[str]] = {}
    unmapped_projects: list[str] = []
    for proj in sorted(old_projects):
        new_plugin = project_to_plugin.get(proj)
        if new_plugin:
            replacement_plugins.setdefault(new_plugin, []).append(proj)
        else:
            unmapped_projects.append(proj)
    return replacement_plugins, unmapped_projects


def _register_replacements(
    registry: PluginRegistry,
    plugin: InstalledPlugin,
    clone_dir: Path,
    reg_info: RegistryInfo,
    new_names: list[str],
) -> None:
    """移行先のプラグインを登録する (既に入っているものは飛ばす)"""
    repo_reg = registry.get_repository_by_url(plugin.source)
    repo_local_path = repo_reg.local_path if repo_reg else ""

    for new_name in new_names:
        if registry.get(new_name):
            logger.info("  Skip: '%s' already installed", new_name)
            continue
        entry = next((e for e in reg_info.plugins if e.name == new_name), None)
        if entry and repo_local_path:
            from .installer import _register_repo_plugin
            plugin_path = clone_dir / entry.path.rstrip('/')
            # 旧登録は上で削除済み。ここで例外にすると移行先が登録されないまま
            # 旧登録も失われるため、要件違反は警告に留める。
            _register_repo_plugin(
                registry, entry.name, plugin_path,
                plugin.source, repo_local_path,
                enforce_requirements=False,
            )


def _snapshot_plugin_projects(
    registry: PluginRegistry,
    plugins: list[InstalledPlugin],
) -> dict[str, set[str]]:
    """Snapshot project names for each plugin BEFORE git pull.

    Returns {plugin_name: {project_names}} so migration can detect
    where old projects moved even after the working tree is updated.
    """
    result: dict[str, set[str]] = {}
    for plugin in plugins:
        plugin_dir = registry.devbase_root / plugin.path
        if plugin_dir.is_dir():
            result[plugin.name] = set(discover_projects(plugin_dir))
        else:
            result[plugin.name] = set()
    return result


def _update_repo_plugins(
    registry: PluginRegistry,
    repo_url: str,
    clone_dir: Path,
    pre_pull_projects: Optional[dict[str, set[str]]] = None,
) -> list[str]:
    """Re-read registry.yml and update ALL installed plugins from the given repo.

    After git pull updates the working tree, every installed plugin from the
    same repository must have its plugins.yml metadata (version, path) refreshed
    — not just the one the user asked for.

    Args:
        pre_pull_projects: {plugin_name: {project_names}} captured before pull.
            Passed to _migrate_removed_plugin so it can detect project moves
            even when the old directory was renamed/deleted by pull.

    Returns a list of error messages (empty on full success).
    """
    reg_info = parse_registry_yml(clone_dir)
    if not reg_info:
        return [f"No registry.yml in source for repo '{repo_url}'"]

    errors: list[str] = []
    installed = registry.list_installed()
    repo_plugins = [p for p in installed if p.source == repo_url and not p.linked]

    for plugin in repo_plugins:
        target_entry = next(
            (e for e in reg_info.plugins if e.name == plugin.name), None,
        )

        if not target_entry:
            logger.info("  Plugin '%s' no longer exists in source", plugin.name)
            snapshot = (
                pre_pull_projects.get(plugin.name)
                if pre_pull_projects else None
            )
            if not _migrate_removed_plugin(
                registry, plugin, clone_dir, reg_info,
                pre_pull_projects=snapshot,
            ):
                errors.append(f"Migration failed for '{plugin.name}'")
            continue

        plugin_path = clone_dir / target_entry.path.rstrip('/')
        if not plugin_path.is_dir():
            errors.append(
                f"Plugin directory not found for '{plugin.name}': {plugin_path}"
            )
            logger.warning(
                "Skipping '%s': registry.yml path '%s' does not exist",
                plugin.name, target_entry.path,
            )
            continue

        from .syncer import load_plugin_info
        info = load_plugin_info(plugin_path)
        version = info.version if info else '0.1.0'
        # pull で requires.devbase が上がることがある。更新はもう済んでいて
        # 止められないので、気づけるように警告だけ出す。
        warn_unmet_devbase_requirement(info)

        rel_path = str(plugin_path.relative_to(registry.devbase_root))
        registry.add(InstalledPlugin(
            name=plugin.name,
            version=version,
            source=plugin.source,
            installed_at=plugin.installed_at,
            path=rel_path,
            linked=False,
        ))
        logger.info("Updated plugin '%s' (v%s)", plugin.name, version)

    return errors


def _plugin_clone(registry: PluginRegistry, plugin: InstalledPlugin) -> tuple[str, Path]:
    """プラグインの取得元のリポジトリの URL と、手元の clone の場所を返す。

    取得元・リポジトリの登録・clone のどれかが無ければ、更新の失敗として積む文言で PluginError を出す。
    """
    if not plugin.source:
        raise PluginError(
            f"Plugin '{plugin.name}' has no source URL recorded. "
            "Use 'devbase plugin install <repo>:<name>' to reinstall."
        )

    repo_reg = registry.get_repository_by_url(plugin.source)
    if not repo_reg or not repo_reg.local_path:
        raise PluginError(
            f"Plugin '{plugin.name}': repository not found or has no local clone. "
            "Use 'devbase plugin repo add' to re-register."
        )

    clone_dir = registry.devbase_root / repo_reg.local_path
    if not clone_dir.is_dir():
        raise PluginError(
            f"Plugin '{plugin.name}': clone directory not found: {clone_dir}"
        )
    return repo_reg.url, clone_dir


def update_plugin(registry: PluginRegistry, name: Optional[str] = None) -> None:
    """Update a plugin (or all if name is None) via git pull.

    Raises PluginError on failure.
    """
    from .installer import _auto_migrate
    _auto_migrate(registry)

    installed = registry.list_installed()
    if not installed:
        logger.info("No plugins installed")
        return

    targets = installed if name is None else [
        p for p in installed if p.name == name
    ]

    if name and not targets:
        raise PluginError(f"Plugin '{name}' is not installed")

    # Snapshot project lists BEFORE pull so migration can detect moves
    # even after the working tree is overwritten by git pull.
    _pre_pull_projects = _snapshot_plugin_projects(registry, installed)

    updated_repos: set[str] = set()
    errors = []

    for plugin in targets:
        if plugin.linked:
            logger.info("Skip: '%s' is locally linked (update manually)", plugin.name)
            continue

        try:
            repo_url, clone_dir = _plugin_clone(registry, plugin)
        except PluginError as e:
            errors.append(str(e))
            continue

        if repo_url in updated_repos:
            logger.info("Skip: '%s' (repo already pulled and refreshed)", plugin.name)
            continue

        logger.info("Updating '%s' via git pull in %s...", plugin.name, clone_dir)
        try:
            _git_pull(clone_dir)
        except PluginError as e:
            errors.append(str(e))
            continue
        updated_repos.add(repo_url)

        # After pull, update ALL installed plugins from this repo
        # (not just the named target) so metadata stays in sync.
        repo_errors = _update_repo_plugins(
            registry, repo_url, clone_dir,
            pre_pull_projects=_pre_pull_projects,
        )
        errors.extend(repo_errors)

    sync_projects(registry)

    if errors:
        raise PluginError(
            "Some plugins failed to update:\n" + "\n".join(f"  - {e}" for e in errors)
        )
