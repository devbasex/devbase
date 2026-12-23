"""plugins.yml が YAML として読めないときに、登録と symlink を失わないこと (#589)"""

import os
import textwrap

import pytest
import yaml

from devbase.commands.status import _print_plugin_section
from devbase.errors import PluginError
from devbase.plugin.models import InstalledPlugin, RegisteredRepository
from devbase.plugin.registry import PluginRegistry
from devbase.plugin.syncer import sync_projects

NEW_REPO = RegisteredRepository(name='new/repo', url='https://example.com/new/repo.git')
NEW_PLUGIN = InstalledPlugin(
    name='new', version='0.1.0', source='', installed_at='', path='plugins/new',
)

#: 登録済みの plugins.yml に Git の競合の印が残った形（印を行頭に書くと git diff --check が衝突の残りとみなすので字下げする）
CONFLICTED = textwrap.dedent("""\
    repositories:
    - name: old/repo
      url: https://example.com/old/repo.git
    installed_plugins:
    <<<<<<< HEAD
    - name: old
      version: 0.1.0
    =======
    - name: old
      version: 0.2.0
    >>>>>>> 登録の変更
""").encode()

OPERATIONS = {
    'add_repository': lambda r: r.add_repository(NEW_REPO),
    'remove_repository': lambda r: r.remove_repository('old/repo'),
    'add': lambda r: r.add(NEW_PLUGIN),
    'remove': lambda r: r.remove('old'),
    'save_migration': lambda r: r.save_migration([NEW_REPO], [NEW_PLUGIN]),
    'sync': lambda r: sync_projects(r, verbose=False),
}


@pytest.fixture
def unreadable(tmp_path):
    """読めない plugins.yml と、導入済みプラグインへの symlink を持つ root"""
    (tmp_path / 'plugins.yml').write_bytes(CONFLICTED)
    (tmp_path / 'plugins' / 'old' / 'projects' / 'app').mkdir(parents=True)
    (tmp_path / 'projects').mkdir()
    (tmp_path / 'projects' / 'app').symlink_to('../plugins/old/projects/app')
    return PluginRegistry(tmp_path)


@pytest.mark.parametrize('operation', OPERATIONS.values(), ids=OPERATIONS.keys())
def test_unreadable_registry_stops_with_path_and_reason(unreadable, operation):
    with pytest.raises(yaml.MarkedYAMLError) as parse_error:
        yaml.safe_load(CONFLICTED)

    with pytest.raises(PluginError) as error:
        operation(unreadable)

    assert str(unreadable.registry_file) in str(error.value)
    assert parse_error.value.problem in str(error.value)


@pytest.mark.parametrize('operation', OPERATIONS.values(), ids=OPERATIONS.keys())
def test_unreadable_registry_keeps_file_and_symlinks(unreadable, operation):
    try:
        operation(unreadable)
    except PluginError:
        pass  # 止まり方は上のテストが確かめる

    assert unreadable.registry_file.read_bytes() == CONFLICTED
    links = {p.name: os.readlink(p) for p in unreadable.get_projects_dir().iterdir()}
    assert links == {'app': '../plugins/old/projects/app'}


@pytest.mark.parametrize('content', [
    b'',                          # 書き込みの途中で切れて空になった形
    b'- name: old\n',             # 最上位が辞書でない
    b'repositories: \xff\xfe\n',  # 文字として読めない
], ids=['empty', 'not_mapping', 'not_text'])
@pytest.mark.parametrize('operation', OPERATIONS.values(), ids=OPERATIONS.keys())
def test_other_unreadable_contents_stop_without_changes(unreadable, operation, content):
    unreadable.registry_file.write_bytes(content)

    with pytest.raises(PluginError, match='plugins.yml'):
        operation(unreadable)

    assert unreadable.registry_file.read_bytes() == content
    assert (unreadable.get_projects_dir() / 'app').is_symlink()


def test_status_reports_unreadable_registry(unreadable, caplog):
    _print_plugin_section(unreadable.devbase_root)

    assert str(unreadable.registry_file) in caplog.text


def test_missing_registry_is_treated_as_empty(tmp_path):
    registry = PluginRegistry(tmp_path)

    assert registry.list_repositories() == []
    assert registry.list_installed() == []
    assert sync_projects(registry, verbose=False) == 0

    registry.add_repository(NEW_REPO)
    assert [r.name for r in registry.list_repositories()] == ['new/repo']
