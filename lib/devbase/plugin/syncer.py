"""Project symlink synchronization for plugins"""

import yaml
from pathlib import Path
from typing import Optional

from devbase.log import get_logger
from devbase.utils import names

from .registry import PluginRegistry
from .models import InstalledPlugin, PluginInfo

logger = get_logger("devbase.plugin.syncer")


def load_plugin_info(plugin_dir: Path) -> Optional[PluginInfo]:
    """Load plugin.yml from a plugin directory"""
    yml_path = plugin_dir / 'plugin.yml'
    if not yml_path.exists():
        return None
    with open(yml_path) as f:
        data = yaml.safe_load(f) or {}
    return PluginInfo(
        name=data.get('name', plugin_dir.name),
        version=data.get('version', '0.1.0'),
        description=data.get('description', ''),
        priority=data.get('priority', 0),
        requires_devbase=_requires_devbase(data),
    )


def _requires_devbase(data: dict) -> Optional[str]:
    """requires.devbase を文字列で返す。文字列でなければ None (検証不能)。

    `devbase: 3.10` とクォート無しで書かれると YAML が float の 3.1 にしてしまい、
    元の版を復元できない (str へ寄せると "3.1" となり 3.10 とは別物になる)。
    誤った版で比較するより、検証できないものとして扱い、クォートを促す。
    """
    requires = data.get('requires')
    if not isinstance(requires, dict) or requires.get('devbase') is None:
        return None
    value = requires['devbase']
    if not isinstance(value, str):
        logger.warning(
            "plugin.yml の requires.devbase (%r) が文字列ではないため検証できません。"
            "YAML が数値として解釈しており元の表記を復元できません "
            '(例: 3.10 → 3.1)。クォートして書いてください: devbase: ">=3.10"',
            value)
        return None
    return value


def discover_projects(plugin_dir: Path) -> list[str]:
    """Discover project directories within a plugin"""
    return [d.name for d in names.project_dirs(plugin_dir / 'projects')]


def _collision_suffix(plugin: InstalledPlugin) -> str:
    """Extract a unique suffix identifier from a plugin for collision resolution.

    For repos/-based plugins: full dirname from repos/<host>--<owner>--<repo>/...
      (e.g. github.com--example-org--devbase-plugins)
      This ensures uniqueness when the same owner has multiple repos.
    For --link plugins: basename of the source path
    """
    if plugin.linked:
        return Path(plugin.source).name if plugin.source else plugin.name

    parts = Path(plugin.path).parts
    if len(parts) >= 2 and parts[0] == 'repos':
        # Return full dir_name (host--owner--repo) to avoid collision
        # between repos from the same owner
        return parts[1]
    return plugin.name


def _collect_project_candidates(
    registry: PluginRegistry,
    installed: list[InstalledPlugin],
    verbose: bool,
) -> dict[str, list[tuple[InstalledPlugin, int]]]:
    """全 plugin のプロジェクトを project 名 -> [(plugin, priority)] へ集約する。"""
    candidates: dict[str, list[tuple[InstalledPlugin, int]]] = {}
    for plugin in installed:
        plugin_dir = registry.devbase_root / plugin.path
        if not plugin_dir.is_dir():
            if verbose:
                logger.warning("Plugin directory missing: %s", plugin.path)
            continue

        info = load_plugin_info(plugin_dir)
        priority = info.priority if info else 0

        for proj_name in discover_projects(plugin_dir):
            candidates.setdefault(proj_name, []).append((plugin, priority))
    return candidates


#: ``_warn_unusable_name`` の ``source`` に渡す、``projects/`` 直下の実ディレクトリの出所
_SOURCE_REAL_DIRECTORY = "projects/ 直下の実ディレクトリ"


def _warn_unusable_name(name: str, source: str, base: Optional[str] = None) -> None:
    """``projects/`` に載る名前が名前の形に合わなければ、警告を 1 行出す (PLAN66)。

    弾かない (決定 1)。symlink を張るかどうかは呼び出し側が今と同じく決め、この関数の
    結果で分岐させないため戻り値を持たない。``verbose`` にも依存させない (知らせることが
    唯一の効果なので、黙る経路を作らない)。

    Args:
        name: ``projects/`` に載る名前
        source: 出所。プラグインのプロジェクトと別名ではプラグイン名、実ディレクトリでは
            ``_SOURCE_REAL_DIRECTORY``。末尾の案内の選択にも使う
        base: 別名 (``<base>.<owner>``) のときだけ渡す元のプロジェクト名
    """
    if names.is_single_segment_name(name):
        return
    if source == _SOURCE_REAL_DIRECTORY:
        origin = source
        advice = f"projects/{name} 自身を改名すれば直ります（プラグインとは関係しません）。"
    elif base is None:
        origin = f"プラグイン {source}"
        advice = f"プラグイン {source} の projects/{name} を改名すれば直ります。"
    elif not names.is_single_segment_name(base):
        # 別名の元の名前の側が形に合わない。winner の分として元の名前の知らせも出ている
        origin = f"プラグイン {source} の別名"
        advice = f"プラグイン {source} の projects/{base} を改名すれば直ります。"
    else:
        # 元の名前は形に合うので、合わない文字は devbase が合成した <owner> の側にある
        owner = name[len(base) + 1:]
        origin = f"プラグイン {source} の別名"
        advice = (
            f"'{owner}' は devbase が別名に付け足す部分です。--link で入れたプラグインなら"
            "元パスの末尾のディレクトリ名、repos/ 由来ならその置き場のディレクトリ名を"
            f"変えてください。プラグイン側の projects/{base} を改名しても直りません。")
    logger.warning(
        "プロジェクト名として使えない形の名前が projects/ に載ります: '%s'（出所: %s）。"
        "この名前では、名前を指定した操作（devbase up %s など）ができません（%s）。"
        "projects/%s の中で名前なしに打てば動きます。%s",
        name, origin, name, names.NAME_FORM_HINT, name, advice)


def _link_loser_projects(
    projects_dir: Path,
    proj_name: str,
    losers: list[tuple[InstalledPlugin, int]],
    real_projects: set,
    verbose: bool,
) -> int:
    """衝突に敗れた plugin のプロジェクトを <proj>.<owner> サフィックスで symlink する。

    Returns the number of symlinks created.
    """
    created = 0
    for loser_plugin, _ in losers:
        suffix = _collision_suffix(loser_plugin)
        suffix_name = f"{proj_name}.{suffix}"

        if suffix_name in real_projects:
            if verbose:
                logger.info("  Skip: %s (real directory exists)", suffix_name)
            continue

        suffix_link = projects_dir / suffix_name
        if suffix_link.exists() or suffix_link.is_symlink():
            if verbose:
                logger.warning("  Skip: %s (symlink already exists)", suffix_name)
            continue
        _warn_unusable_name(suffix_name, loser_plugin.name, base=proj_name)
        suffix_link.symlink_to(_make_relative_target(loser_plugin, proj_name))
        created += 1
    return created


def _reset_projects_dir(projects_dir: Path) -> set:
    """projects/ の symlink をすべて消し、残る実ディレクトリの名前を返す"""
    real_projects = {
        entry.name for entry in projects_dir.iterdir()
        if not entry.is_symlink() and entry.is_dir()
    }
    # 実ディレクトリは同期が作らないが、ここが唯一それを列挙する場所 (決定 2)。
    # `.` 始まり (.vscode など) はプロジェクトとして扱わず知らせも出さない (決定 8)。
    # set のままだと警告の順が実行ごとに変わるため並べる
    for name in sorted(real_projects):
        if names.counts_as_project(name):
            _warn_unusable_name(name, _SOURCE_REAL_DIRECTORY)

    for entry in projects_dir.iterdir():
        if entry.is_symlink():
            entry.unlink()
    return real_projects


def _link_project(
    projects_dir: Path,
    proj_name: str,
    candidates: list[tuple[InstalledPlugin, int]],
    real_projects: set,
    verbose: bool,
) -> int:
    """1 つのプロジェクト名の symlink を作る (衝突に敗れた分のサフィックス付きも)。

    Returns the number of symlinks created.
    """
    if proj_name in real_projects:
        if verbose:
            logger.info("  Skip: %s (real directory exists)", proj_name)
        return 0

    # 優先度降順 → plugin 名昇順。先頭が bare 名を獲得する winner。
    candidates.sort(key=lambda c: (-c[1], c[0].name))
    (winner_plugin, winner_priority), losers = candidates[0], candidates[1:]

    if losers and verbose:
        logger.warning(
            "Project '%s' exists in multiple plugins — using '%s' (priority: %d)",
            proj_name, winner_plugin.name, winner_priority,
        )
        for loser_plugin, _ in losers:
            logger.info(
                "  Also available as: projects/%s.%s",
                proj_name, _collision_suffix(loser_plugin),
            )

    _warn_unusable_name(proj_name, winner_plugin.name)
    link_path = projects_dir / proj_name
    link_path.symlink_to(_make_relative_target(winner_plugin, proj_name))
    return 1 + _link_loser_projects(
        projects_dir, proj_name, losers, real_projects, verbose,
    )


def sync_projects(registry: PluginRegistry, verbose: bool = True) -> int:
    """Synchronize project symlinks from all installed plugins.

    Creates symlinks in projects/ pointing to plugin directories:
    - repos/-based plugins: projects/<proj> -> ../repos/<host>--<owner>--<repo>/<plugin>/projects/<proj>
    - --link plugins: projects/<proj> -> ../plugins/<name>/projects/<proj>

    On name collision, the winner (highest priority) gets the bare name,
    losers get <proj>.<owner> suffix symlinks.

    Returns:
        Number of symlinks created
    """
    # symlink を消す前に読む。plugins.yml を読めずに止まるとき、symlink を残すため (#589)
    installed = registry.list_installed()

    projects_dir = registry.get_projects_dir()
    projects_dir.mkdir(exist_ok=True)
    real_projects = _reset_projects_dir(projects_dir)

    if not installed:
        if verbose:
            logger.info("No plugins installed")
        return 0

    project_candidates = _collect_project_candidates(registry, installed, verbose)

    created = 0
    for proj_name, candidates in sorted(project_candidates.items()):
        created += _link_project(projects_dir, proj_name, candidates, real_projects, verbose)

    if verbose:
        logger.info("Synced %d project(s) from %d plugin(s)", created, len(installed))

    return created


def _make_relative_target(plugin: InstalledPlugin, proj_name: str) -> Path:
    """Build the relative symlink target from projects/ to a plugin's project."""
    return Path('..') / plugin.path / 'projects' / proj_name
