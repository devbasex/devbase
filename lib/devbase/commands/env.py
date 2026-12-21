"""devbase env コマンド実装"""

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, List, Optional

import yaml

from devbase.errors import DevbaseError
from devbase.log import get_logger
from devbase.env import keys
from devbase.env.store import EnvFile, safe_input
from devbase.env.sources import SourcesManager, file_hash, dir_hash
from devbase.env.collector import CollectorRegistry
from devbase.commands.subcommands import run_subcommand

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# 保存先の解決
# ---------------------------------------------------------------------------
#
# 設定の実体は秘密ストア (devbase.env.secret_store) が持ち、平文か暗号化かは
# ファイルの存在から自動判定される。以下のヘルパは「どの参照を扱うか」だけを決め、
# 各コマンドは保存形式を意識せず EnvFile 互換の操作で読み書きする。

def _secret_store(devbase_root: Path):
    from devbase.env.secret_store import SecretStore

    return SecretStore(devbase_root)


def _owner(user: bool) -> str:
    """``--user`` の有無を参照の持ち主へ写す (PLAN51 決定 14)"""
    return 'user' if user else 'team'


def _global_env(devbase_root: Path, user: bool = False, store=None, *, fresh: bool = False,
                group: Optional[str] = None):
    """共通設定のビューを返す (``user`` なら個人共通。``fresh`` なら控えへ落ちない)。

    ``group`` はグループ別の置き場 (PLAN56) で参照に持たせるグループ。
    """
    from devbase.env.secret_store import SecretRef
    from devbase.env.secret_view import SecretEnvFile

    store = store if store is not None else _secret_store(devbase_root)
    return SecretEnvFile(store, SecretRef.for_global(owner=_owner(user), group=group),
                         fresh=fresh)


#: ``--group`` の誤り (使えない名前・グループ別の置き場でない設定) の終了コード
EXIT_USAGE = 2


class GroupOptionError(DevbaseError):
    """``--group`` を受け付けられないときの誤り。``exit_code`` がコマンドの終了コード"""

    def __init__(self, message: str, exit_code: int = EXIT_USAGE):
        super().__init__(message)
        self.exit_code = exit_code


def check_group_option(settings, group: str, *, account_rule: bool = False) -> str:
    """``--group`` の名前を置き場のグループ名の検査 (``storage_group``) に通し、通った名前を返す。

    通らなければ「``--group に使えない名前です: …``」の :class:`GroupOptionError` (終了コード 2)。
    ``account_rule`` が真なら先に ``DEVBASE_ACCOUNT_GROUP`` の規則 (``validate_account_group``) を
    通し、その結果 (前後の空白を外した名前) を検査して返す。CLI は ``storage_group`` の中で同じ
    規則を通すため前段を持たず、名前の規則の誤りの文に「グループ名: 」が付く。TUI の選択は前段を
    通し、接頭の無い文を出す。
    """
    from devbase.volume.manager import validate_account_group

    try:
        if account_rule:
            group = validate_account_group(group)
        settings.storage_group(group)
    except DevbaseError as e:
        raise GroupOptionError(f"--group に使えない名前です: {e}") from None
    return group


def _target_group(devbase_root: Path, store, group: Optional[str]) -> Optional[str]:
    """コマンドが相手にするグループ (PLAN56「対象のグループ」・#315)。

    - プロジェクトの中では、backend を問わずプロジェクトの宣言を検査する (#315 決定 2)。
      宣言が無い・空・使えない名前なら :class:`GroupOptionError` (終了コード 1)
    - ``--group`` は、グループ別の置き場を選んだ設定でだけ受け付け、名前を
      ``DEVBASE_ACCOUNT_GROUP`` と同じ規則と読み替え後の予約語で検証する (通らなければ
      終了コード 2)
    - グループ別の置き場で ``--group`` が無ければ、プロジェクトの中なら宣言のグループ、
      外なら終了コード 2 で止める (既定の値は無い)。それ以外の設定では ``None``
    """
    from devbase.env import groups as _groups

    project = _current_project_name(devbase_root)
    declared = None
    if project is not None:
        try:
            declared = _groups.declare(devbase_root, project)
        except _groups.GroupDeclarationError as e:
            raise GroupOptionError(str(e), exit_code=1) from None
    grouped = store.grouped
    if group is None:
        if not grouped:
            return None
        if declared is None:
            raise GroupOptionError(
                "プロジェクトの外では対象のグループを決められません。"
                f"--group <名前> を付けてください (例: --group {_groups.EXAMPLE_GROUP})")
        return declared.name
    if not grouped:
        raise GroupOptionError(
            "--group はグループ別の置き場 (backend: openbao、version: 2) を選んだ設定で"
            "だけ使えます")
    return check_group_option(store.config.openbao, group)


def _project_group_mismatch(devbase_root: Path, store, group: Optional[str],
                            project: Optional[str]) -> Optional[str]:
    """``--group`` がプロジェクトのグループと違う置き場なら、その旨の文言を返す。

    比べるのは読み替えた後の名前 (``storage_group``) で、読み替えの対応があれば別の名前でも
    同じ置き場である (決定 6)。``--group`` が無い・プロジェクトの外なら ``None``。
    ``group`` は :func:`_target_group` で検証済みとする。
    """
    if group is None or project is None:
        return None
    from devbase.env import groups as _groups

    declared = _groups.declare(devbase_root, project)
    if store.storage_group(group) == store.storage_group(declared.name):
        return None
    settings = store.config.openbao
    source = _groups.describe_source(devbase_root, declared)
    return (f"--group {settings.display_group(group)} は、プロジェクト {project} のグループ "
            f"{settings.display_group(declared.name)} ({source}) と違う置き場です")


def _current_project_name(devbase_root: Path, cwd: Optional[Path] = None) -> Optional[str]:
    """CWD からプロジェクト名を解決する (実体は :mod:`devbase.env.runtime`)。

    同じ判定をコンテナ起動側 (機密の合成) でも使うため、実装は 1 箇所に置く。
    """
    from devbase.env import runtime as _runtime

    return _runtime.current_project_name(devbase_root, cwd)


def _project_env(devbase_root: Path, cwd: Optional[Path] = None,
                 user: bool = False, store=None, *, fresh: bool = False,
                 group: Optional[str] = None):
    """CWD のプロジェクト設定のビューを返す (projects/ 配下でなければ ``None``)。

    ``group`` はグループ別の置き場 (PLAN56) で参照に持たせるグループ。
    """
    from devbase.env.secret_store import SecretRef
    from devbase.env.secret_view import SecretEnvFile

    name = _current_project_name(devbase_root, cwd)
    if name is None:
        return None
    store = store if store is not None else _secret_store(devbase_root)
    return SecretEnvFile(store, SecretRef.for_project(name, owner=_owner(user), group=group),
                         fresh=fresh)


def _target_env(devbase_root: Path, project: bool, user: bool = False,
                group: Optional[str] = None):
    """``--project`` / ``--user`` から操作対象の設定ビューを返す (解決できなければ ``None``)。

    ``-p`` は適用範囲の軸を、``--user`` は持ち主の軸を選び、片方の指定がもう片方の軸を
    動かさない (PLAN51 決定 14)。指定の無い軸は既定 (共通 / チーム単位) を採る。

    ``projects/<name>`` 配下でない場所での ``--project`` は、どのプロジェクトの
    設定を指しているのか決められない。従来は CWD に ``.env`` を作っていたが、
    コンテナが読む先とは限らないため明示的に断る。

    set / delete / edit の 3 つが同じ判断とエラー文言を持つ必要があるので、
    ここへ集約して振る舞いがずれないようにする。

    3 つとも書き込みを伴うため、読み出しは控えへ落ちない (``fresh``)。控えから
    読んだ内容を元に書き戻すと、不達の間の他の利用者の更新を上書きする。

    ``group`` は ``--group`` (PLAN56)。参照は対象のグループ (:func:`_target_group`) で作る。
    受け付けられなければ読み書きの前に :class:`GroupOptionError` を送る。``-p`` で
    プロジェクトのグループと違う置き場を指したときは終了コード 1 (決定 6)。
    """
    store = _secret_store(devbase_root)
    target = _target_group(devbase_root, store, group)
    if not project:
        env_file = _global_env(devbase_root, user=user, store=store, fresh=True, group=target)
    else:
        name = _current_project_name(devbase_root)
        if name is None:
            logger.error(
                "--project は $DEVBASE_ROOT/projects/<name> 配下で実行してください")
            return None
        mismatch = _project_group_mismatch(devbase_root, store, group, name)
        if mismatch is not None:
            raise GroupOptionError(
                f"{mismatch}。-p で読み書きできるのはプロジェクトのグループの置き場だけです "
                f"(グループを変えるなら projects/{name}/env の "
                f"{keys.DEVBASE_ACCOUNT_GROUP} を直してください)", exit_code=1)
        env_file = _project_env(devbase_root, user=user, store=store, fresh=True, group=target)

    # ファイル backend は個人単位の参照を持たない。backend の path() はチーム単位の
    # ファイルを指すため、ここで止めないと `edit --user` がチームの .env を開き、
    # 個人の資格情報が全員から見える場所へ入る (PLAN51 設計 2)。
    if user and not env_file.has_user_refs():
        logger.error(
            "%s backend は個人単位の機密を扱えません (--user)。"
            "個人単位の機密を置くにはサーバ backend を設定してください: "
            "devbase env backend use openbao ...", env_file.mode_name())
        return None
    return env_file


def _open_target_env(devbase_root: Path, project: bool, user: bool = False,
                     group: Optional[str] = None):
    """set / delete / edit の入口。``(設定ビュー, None)`` か ``(None, 終了コード)`` を返す。

    :func:`_target_env` の :class:`GroupOptionError` を文言と終了コードへ写す処理を、
    3 つのコマンドで同じにするために 1 箇所へ置く。
    """
    try:
        env_file = _target_env(devbase_root, project, user=user, group=group)
    except GroupOptionError as e:
        logger.error("%s", e)
        return None, e.exit_code
    return (env_file, None) if env_file is not None else (None, 1)


def cmd_env(devbase_root: Path, args) -> int:
    """envサブコマンドの振り分け"""
    subcmd = getattr(args, 'subcommand', None)

    handlers = {
        'init':    lambda: cmd_env_init(devbase_root, reset=getattr(args, 'reset', False),
                                        group=getattr(args, 'group', None)),
        'sync':    lambda: cmd_env_sync(devbase_root, user=getattr(args, 'user', False),
                                        group=getattr(args, 'group', None)),
        'list':    lambda: cmd_env_list(devbase_root,
                                        global_only=getattr(args, 'global_only', False),
                                        project_only=getattr(args, 'project_only', False),
                                        reveal=getattr(args, 'reveal', False),
                                        keys_only=getattr(args, 'keys_only', False),
                                        user=getattr(args, 'user', False),
                                        group=getattr(args, 'group', None)),
        'set':     lambda: cmd_env_set(devbase_root, getattr(args, 'assignment', ''),
                                       project=getattr(args, 'project', False),
                                       user=getattr(args, 'user', False),
                                       group=getattr(args, 'group', None)),
        'get':     lambda: cmd_env_get(devbase_root, getattr(args, 'key', ''),
                                       user=getattr(args, 'user', False),
                                       group=getattr(args, 'group', None)),
        'delete':  lambda: cmd_env_delete(devbase_root, getattr(args, 'key', ''),
                                          project=getattr(args, 'project', False),
                                          user=getattr(args, 'user', False),
                                          group=getattr(args, 'group', None)),
        'edit':    lambda: cmd_env_edit(devbase_root,
                                        project=getattr(args, 'project', False),
                                        user=getattr(args, 'user', False),
                                        group=getattr(args, 'group', None)),
        'project': lambda: cmd_env_project(devbase_root),
        'export':  lambda: cmd_env_export(devbase_root, args),
        'import':  lambda: cmd_env_import(devbase_root, args),
        'token':   lambda: cmd_env_token(devbase_root,
                                         print_only=getattr(args, 'print_only', False),
                                         context=getattr(args, 'context', None)),
        'exec':    lambda: cmd_env_exec(devbase_root,
                                        list(getattr(args, 'argv', []) or []),
                                        context=getattr(args, 'context', None)),
        'encrypt': lambda: _migrate(args).cmd_env_encrypt(
            devbase_root,
            dry_run=getattr(args, 'dry_run', False),
            assume_yes=getattr(args, 'assume_yes', False),
            projects=list(getattr(args, 'projects', []) or []) or None),
        'decrypt': lambda: _migrate(args).cmd_env_decrypt(
            devbase_root,
            dry_run=getattr(args, 'dry_run', False),
            assume_yes=getattr(args, 'assume_yes', False),
            projects=list(getattr(args, 'projects', []) or []) or None),
        'rekey':   lambda: _ops().cmd_env_rekey(
            devbase_root,
            add=list(getattr(args, 'add_recipients', []) or []),
            remove=list(getattr(args, 'remove_recipients', []) or []),
            dry_run=getattr(args, 'dry_run', False),
            assume_yes=getattr(args, 'assume_yes', False)),
        'doctor':  lambda: _ops().cmd_env_doctor(devbase_root),
        'backend': lambda: _backend().cmd_env_backend(devbase_root, args),
        'keygen':  lambda: cmd_env_keygen(devbase_root,
                                          force=getattr(args, 'force', False),
                                          assume_yes=getattr(args, 'assume_yes', False)),
    }

    return run_subcommand(handlers, subcmd, missing_rc=1, logger=logger)


def _ops():
    """受信者更新 / 点検の実装モジュール (import を遅延させる)"""
    from devbase.commands import env_ops

    return env_ops


def _backend():
    """保存先の選択・移行の実装モジュール (import を遅延させる)"""
    from devbase.commands import env_backend

    return env_backend


def _migrate(_args=None):
    """移行コマンドの実装モジュール (import を遅延させる)"""
    from devbase.commands import env_migrate

    return env_migrate


def cmd_env_exec(devbase_root: Path, argv, context: Optional[str] = None) -> int:
    """機密を環境変数として渡した状態でコマンドを実行する。

    起動ラッパーは共通の機密ファイルを読み込まなくなったため、ホスト側で動く
    処理のうち値を必要とするもの (Docker Compose の変数展開など) は、この
    コマンドを通して実行する (plan35 §4.4)。復号結果は子プロセスの環境変数
    としてのみ渡り、ファイルには書き出さない。

    docker context (PLAN52) もここで子プロセスへ載せる。カレントディレクトリの
    ``project.local.yml`` と env、引数 ``--context`` から解決し、機密を載せた**後**の
    辞書へ反映するので、``.env`` の同名キーに負けない。gid・home・リモート判定は
    行わない (docker を呼ばない)。
    """
    from devbase.env import runtime as _runtime
    from devbase.project.local_config import load_project_local_config
    from devbase.utils import docker_context

    # argparse.REMAINDER は区切りの `--` も残すため、先頭のものだけ取り除く。
    # 2 つ目以降はコマンド自身への引数なのでそのまま渡す。
    if argv and argv[0] == '--':
        argv = argv[1:]

    if not argv:
        logger.error("実行するコマンドを指定してください: devbase env exec -- CMD [ARGS...]")
        return 1

    project = _runtime.current_project_name(devbase_root)
    env = _runtime.child_env(devbase_root, project)
    # project.local.yml は機密と同じくプロジェクト直下から読む。projects/<name>/sub から
    # 実行しても、機密の対象 (current_project_name) と設定の対象が食い違わない。
    project_dir = (Path(devbase_root) / 'projects' / project) if project else Path.cwd()
    settings = load_project_local_config(project_dir).docker
    docker_context.apply(docker_context.choose_context(settings, cli_context=context,
                                                       environ=env), env, track=False)
    try:
        return subprocess.run(argv, env=env).returncode
    except FileNotFoundError:
        logger.error("コマンドが見つかりません: %s", argv[0])
        return 127
    except OSError as e:
        logger.error("コマンドを実行できませんでした (%s): %s", argv[0], e)
        return 1


def _running_dev_containers(project: str, dev_service_name: str, runner) -> Optional[List[str]]:
    """起動中の dev コンテナの名前を ``<dev>-<n>`` の番号順に返す。docker を呼べなければ ``None``。

    列挙そのものは ``devbase open`` の起動中の判定と共有する (PLAN59 決定 8)。
    """
    from devbase.utils.docker import running_dev_instances

    instances = running_dev_instances(project, dev_service_name, runner=runner)
    if instances is None:
        return None
    return [name for _index, name in instances]


def _require_openbao_backend(store):
    """backend が openbao であることを確かめ、対象の backend を返す。満たさなければ ``None``。"""
    from devbase.env.secret_store import SecretRef, SecretStoreError

    try:
        backend_name = store.backend_name
    except SecretStoreError as e:
        logger.error("%s", e)
        return None
    if backend_name != 'openbao':
        logger.error("backend が openbao ではありません (現在: %s)。コンテナの bao へ渡す "
                     "token はサーバ backend でだけ発行できます", backend_name)
        return None
    return store.backend_for(SecretRef.for_global())


def _issue_or_error(backend) -> Optional[str]:
    """token を発行する。``DevbaseError`` はログへ落として ``None`` を返す。"""
    from devbase.errors import DevbaseError

    try:
        return backend.issue_token()
    except DevbaseError as e:
        logger.error("%s", e)
        return None


def _push_token_to_running(devbase_root: Path, backend, context: Optional[str],
                           run, runner) -> int:
    """起動中の dev コンテナへ token を配る。プロジェクト解決から書き込みまでを担う。

    ``run`` は列挙・context 反映で使う (``runner or subprocess.run``)。``runner`` は
    書き込みへそのまま渡す元の値 (未指定なら ``None``)。
    """
    from devbase.commands.container import _load_project_env
    from devbase.env import container_token
    from devbase.project.local_config import load_project_local_config
    from devbase.utils import docker_context
    from devbase.volume.compose import get_dev_service_name

    project = _current_project_name(devbase_root)
    if not project:
        logger.error("プロジェクトのディレクトリ ($DEVBASE_ROOT/projects/<name>) で実行してください")
        return 1
    project_dir = Path(devbase_root) / 'projects' / project

    # 起動ラッパーが source するのは実行時のディレクトリの env だけ。下位ディレクトリから
    # 打っても dev サービス名 (DEV_SERVICE_NAME) を取れるよう、プロジェクト直下の env を載せる
    _load_project_env(project_dir / 'env')
    dev_service_name = get_dev_service_name()

    settings = load_project_local_config(project_dir).docker
    docker_context.apply(docker_context.choose_context(settings, cli_context=context),
                         track=False)

    names = _running_dev_containers(project, dev_service_name, run)
    if names is None:
        return 1
    if not names:
        logger.error("起動中の dev コンテナがありません: %s", project)
        return 1

    token = _issue_or_error(backend)
    if token is None:
        return 1

    written = container_token.push(names, token, runner=runner)
    for name in written:
        print(name)
    failed = [name for name in names if name not in written]
    for name in failed:
        logger.error("token を書けませんでした: %s", name)
    return 1 if failed else 0


def cmd_env_token(devbase_root: Path, print_only: bool = False,
                  context: Optional[str] = None, runner=None) -> int:
    """起動中の dev コンテナの ``~/.vault-token`` を新しい token で置き換える (PLAN54)。

    コンテナの中の ``bao`` が使う token は 1 時間で切れる。コンテナに資格情報は置かず、
    ホストの資格情報でログインし直して届ける。処理の順は「backend の判定 → プロジェクト
    → dev サービス名 → 接続先 → 対象のコンテナ → ログイン → 書き込み」で、ログインを
    対象が見つかった後に置く (届け先が無いのに token を発行させない)。``--print`` は
    backend の判定の後すぐログインし、token だけを標準出力へ出す。
    """
    from devbase.env import runtime as _runtime

    run = runner or subprocess.run
    backend = _require_openbao_backend(_runtime.store_for(devbase_root))
    if backend is None:
        return 1

    if print_only:
        token = _issue_or_error(backend)
        if token is None:
            return 1
        print(token)
        return 0

    return _push_token_to_running(devbase_root, backend, context, run, runner)


def cmd_env_init(devbase_root: Path, reset: bool = False, group: Optional[str] = None) -> int:
    """全体環境の初期セットアップ（対話式）

    ``group`` を渡すと、そのグループのチーム共通の参照へ書く (PLAN56)。``up`` の子プロセスは
    ``cwd=$DEVBASE_ROOT`` で起動するため、プロジェクトのグループを明示して受け取る (決定 10)。
    """
    from devbase.env import host_import

    store = _secret_store(devbase_root)
    try:
        target_group = _target_group(devbase_root, store, group)
    except GroupOptionError as e:
        logger.error("%s", e)
        return e.exit_code
    try:
        # I4: 取り込みを許すグループの設定の誤りは、参照を開く前に止める (#314)
        policies = host_import.load(devbase_root)
    except host_import.HostImportConfigError as e:
        logger.error("%s", e)
        return 1
    env_file = _global_env(devbase_root, store=store, group=target_group)
    env_file.load()

    if env_file.count() > 0 and not reset:
        print(f"環境は既にセットアップ済みです ({env_file.count()}変数)")
        print("  更新: devbase env sync")
        print("  やり直し: devbase env init --reset")
        return 0

    if reset and env_file.file_exists():
        if not _reset_env_file(env_file):
            return 1

    print("\n" + "=" * 42)
    print("devbase 環境セットアップ")
    print("=" * 42)

    host = host_import.resolve(policies, _import_policy_group(devbase_root, target_group))
    _run_collectors(env_file, host)

    env_file.save()

    _update_source_metadata(devbase_root, env_file,
                            aws_selection=host.selections.get('aws', _KEEP_SELECTION),
                            ssh_selection=host.selections.get('ssh', _KEEP_SELECTION))

    logger.info("セットアップ完了: %s (%d変数)", env_file.path, env_file.count())
    return 0


def _reset_env_file(env_file) -> bool:
    """既存の設定を退避してから全キーを消す。退避を作れなければ消さずに ``False``。"""
    try:
        env_file.backup()
    except DevbaseError as e:
        # サーバ backend では退避を作れないまま消すことになる。退避が無ければ
        # 削除へ進まない (PLAN51 設計 2)
        logger.error("退避を作れないため、既存の設定を消さずに中止します: %s", e)
        return False
    logger.info("既存の設定をバックアップしました")
    for key in list(env_file.get_all().keys()):
        env_file.delete(key)
    return True


def _run_collectors(env_file, host) -> None:
    """登録された集め手を見つけ、順に対話で値を集める。

    ``host_import`` 属性を持つ集め手にだけ、ホストの資格情報の取り込みの方針を渡す。
    """
    registry = CollectorRegistry()
    registry.discover()

    for i, collector in enumerate(registry.collectors, 1):
        print(f"\n[{i}/{len(registry.collectors)}] {collector.display_name}")
        if getattr(collector, 'host_import', False):
            collector.collect_fn(env_file, host=host)
        else:
            collector.collect_fn(env_file)


def _import_policy_group(devbase_root: Path, target_group: Optional[str]) -> Optional[str]:
    """取り込みの方針を引くグループ (#314 前提 4)。

    対象のグループがあればそれ。``layout: flat`` などで対象のグループが無くても、プロジェクトの
    中なら宣言のグループ、外なら ``None`` (方針は「尋ねる」)。読み替える前の名前で引く (決定 11)。
    """
    if target_group is not None:
        return target_group
    project = _current_project_name(devbase_root)
    if project is None:
        return None
    from devbase.env import groups as _groups

    try:
        return _groups.declare(devbase_root, project).name
    except _groups.GroupDeclarationError:
        return None


#: 控えの更新で、AWS の取り込みの選択を今の控えの形のまま保つ印
_KEEP_SELECTION = object()

#: 控えの更新で、AWS の項目に触れない印 (sync が AWS の書き込みを見送ったとき)
_SKIP_SELECTION = object()

#: sync で参照にキーが無いときの案内 (#314 I5)
_NO_KEY_HINT = ("参照にキーが無いため書きません。取り込むなら devbase env init --reset、"
                "手で入れるなら devbase env set")


#: 個人共通へ書いた sync の行に付ける接尾辞 (#273)
_USER_SUFFIX = '（個人共通）'


class SyncTargets:
    """``env sync`` の書き込み先 (#273「同期の書き込み先」)。

    対象のグループのチーム共通と個人共通を持ち、キーごとの宛先を :meth:`target_for` の
    1 か所で決める (I2)。個人単位の参照を持たない backend では ``user`` が ``None`` で、
    宛先は常にチーム共通になる。
    """

    def __init__(self, team, user=None, *, forced_user: bool = False):
        self.team = team
        self.user = user
        self.forced_user = forced_user
        self._dirty: list = []

    @property
    def files(self) -> list:
        """重ね順で勝つ側 (個人共通) を先にした参照の並び"""
        return [f for f in (self.user, self.team) if f is not None]

    def get(self, key: str, default: Optional[str] = None) -> Optional[str]:
        """個人共通を先に見る (重ね順と同じ)"""
        for env_file in self.files:
            value = env_file.get(key)
            if value is not None:
                return value
        return default

    def holder(self, key: str):
        """キーが現にある参照 (個人共通が先)。どこにも無ければ ``None``"""
        for env_file in self.files:
            if env_file.exists(key):
                return env_file
        return None

    def target_for(self, key: str):
        """I2: ``--user`` なら個人共通。無ければ、キーがある参照、どちらにも無ければ個人共通"""
        if self.user is None:
            return self.team
        if self.forced_user or self.user.exists(key) or not self.team.exists(key):
            return self.user
        return self.team

    def suffix(self, key: str) -> str:
        """出力の行の接尾辞。個人共通へ書く行だけ ``（個人共通）``"""
        return _USER_SUFFIX if self.target_for(key) is self.user else ''

    def set(self, key: str, value: str):
        target = self.target_for(key)
        target.set(key, value)
        if not any(target is f for f in self._dirty):
            self._dirty.append(target)
        return target

    def save_dirty(self) -> list:
        """書いた参照を個人共通 → チーム共通の順に保存する (決定 3)。

        先の保存が失敗したら後を保存せず、例外をそのまま送る。保存した参照の一覧を返す。
        """
        saved = []
        for env_file in self.files:
            if any(env_file is f for f in self._dirty):
                env_file.save()
                saved.append(env_file.ref)
        return saved


class _SyncAborted(Exception):
    """``sync`` の書き込み先を開けなかった (理由は出力済み)。``exit_code`` で終える"""

    def __init__(self, exit_code: int):
        super().__init__(exit_code)
        self.exit_code = exit_code


class _SyncCounts:
    """``sync`` の集計 (更新した件数・控えへ新たに登録するソースがあったか)"""

    def __init__(self):
        self.updated = 0
        self.registered = False
        #: AWS の取り込みの選択 (控えの更新へ渡す。#314)
        self.aws_selection = _KEEP_SELECTION


@dataclass
class _SyncContext:
    """1 回の ``sync`` で同期の関数が共に使うもの (控え・書き込み先・置き場・集計)。

    更新件数は同期の関数がそれぞれ :meth:`write` を通して ``counts`` へ足す。
    """

    sources: SourcesManager
    targets: SyncTargets
    store: Any
    counts: _SyncCounts = field(default_factory=_SyncCounts)

    def write(self, key: str, encoded: str, head: str) -> None:
        """値を書き、``<head>更新しました<接尾辞>`` を出して更新件数を 1 足す"""
        tail = self.targets.suffix(key)
        self.targets.set(key, encoded)
        logger.info("%s更新しました%s", head, tail)
        self.counts.updated += 1


def _open_sync_targets(devbase_root: Path, user: bool, group: Optional[str]) -> _SyncContext:
    """``sync`` の書き込み先と控えを開く。開けなければ理由を出して :class:`_SyncAborted` を送る。

    2 つの参照は ``fresh`` で読み、控えへ落ちない (書き込みを伴うため)。
    """
    from devbase.env import host_import

    store = _secret_store(devbase_root)
    try:
        target_group = _target_group(devbase_root, store, group)
        # I4: sync は方針で分岐しないが、設定の誤りは参照を開く前に止める (#314 決定 9)
        host_import.load(devbase_root)
        team = _global_env(devbase_root, store=store, fresh=True, group=target_group)
        has_user = team.has_user_refs()
    except GroupOptionError as e:
        logger.error("%s", e)
        raise _SyncAborted(e.exit_code) from e
    except DevbaseError as e:
        logger.error("%s", e)
        raise _SyncAborted(1) from e
    if user and not has_user:
        # 決定 11: チーム共通へ落とさない。引数の誤りとして 2
        logger.error(
            "%s backend は個人単位の機密を扱えません (--user)。"
            "個人単位の機密を置くにはサーバ backend を設定してください: "
            "devbase env backend use openbao ...", team.mode_name())
        raise _SyncAborted(EXIT_USAGE)
    user_file = (_global_env(devbase_root, user=True, store=store, fresh=True, group=target_group)
                 if has_user else None)
    targets = SyncTargets(team, user_file, forced_user=user)
    for env_file in targets.files:
        try:
            env_file.load()
        except DevbaseError as e:
            logger.error("%sを読めないため、同期しません: %s",
                         store.display_label(env_file.ref), e)
            raise _SyncAborted(1) from e
    sources = SourcesManager(devbase_root, store.storage_group(team.ref.group))
    sources.load()
    return _SyncContext(sources, targets, store)


def cmd_env_sync(devbase_root: Path, user: bool = False, group: Optional[str] = None) -> int:
    """ソースファイルから認証情報を再同期する

    宛先は対象のグループの個人共通とチーム共通のうち、キーが現にある参照 (#273 I2)。
    同期済みのハッシュは対象のグループの控えを使う (PLAN56 決定 13)。
    ``user`` (``--user``) は全てのキーの宛先を個人共通にする。``group`` は ``--group``。
    """
    try:
        ctx = _open_sync_targets(devbase_root, user, group)
    except _SyncAborted as e:
        return e.exit_code
    counts, targets = ctx.counts, ctx.targets

    _sync_credential_sources(ctx)

    # GCP（プロファイル管理があるため個別処理）
    _sync_gcp(ctx)

    # Host 接続情報（ソースファイルを持たないため hash 比較せず欠落キーを補完）
    counts.updated += _sync_host(targets)

    if counts.updated > 0 or counts.registered:
        try:
            targets.save_dirty()
        except DevbaseError as e:
            logger.error("同期した値を保存できませんでした: %s", e)
            return 1
        _update_source_metadata(devbase_root, *targets.files,
                                aws_selection=counts.aws_selection)
    _report_sync_result(counts, ctx.sources)

    return 0


def _sync_credential_sources(ctx: _SyncContext) -> None:
    """AWS と Git の認証情報をソースから同期する (``ctx.counts`` に集計する)"""
    # AWS: 取り込みの選択の範囲だけで入れ直す (#314 I7)
    plan = _aws_sync_plan(ctx)
    if plan is None:
        # 書き込みを見送ったら控えの登録も見送る (丸ごとで登録すると次の変更で選択外まで送るため)
        ctx.counts.aws_selection = _SKIP_SELECTION
    else:
        encode_aws, ctx.counts.aws_selection = plan
        _sync_source(ctx, 'aws', 'AWS認証', encode_aws,
                     env_key=keys.AWS_CONFIG_BASE64, same=_same_aws_payload)

    # Git
    def _encode_git():
        import base64
        cred_path = Path.home() / '.git-credentials'
        if cred_path.exists():
            content = cred_path.read_text(encoding='utf-8')
            return base64.b64encode(content.encode('utf-8')).decode('ascii')
        return None

    _sync_source(ctx, 'git_credentials', 'Git認証', _encode_git,
                 env_key=keys.GIT_CREDENTIALS_BASE64)

    _sync_ssh(ctx)


def _sync_ssh(ctx: _SyncContext) -> None:
    """ssh の設定を取り込みの選択から同期する (#552)。控えに項目が無ければ何もしない"""
    from devbase.env.collectors import ssh

    source = ctx.sources.get_source('ssh')
    if not source or source.get('type') != ssh.SOURCE_TYPE:
        return
    _sync_source(ctx, 'ssh', 'ssh設定', lambda: ssh.encode_selection(source),
                 env_key=keys.SSH_CONFIG_BASE64)


def _report_sync_result(counts, sources) -> None:
    """``sync`` の結果を 1 行で知らせる"""
    if counts.updated > 0:
        logger.info("同期完了 (%d件更新)", counts.updated)
    elif (not counts.registered
          and not any(sources.get_source(n) for n in ('aws', 'git_credentials', 'gcp', 'ssh'))):
        logger.info("ソース情報がありません。先に devbase env init を実行してください")
    else:
        logger.info("同期完了 (変更なし)")


def _sync_host(target):
    """ホスト接続情報の同期。更新件数を返す。

    ホスト情報はソースファイルを持たないため hash 比較は使わず、**欠落キーのみ既定値で
    補完**する。既存値 (WSL2 等での手動上書き) は尊重して上書きしない。これにより本機能
    導入前の ``.env`` への後付け backfill として機能する。

    ``target`` は ``get`` / ``set`` を持つもの (:class:`SyncTargets` か ``EnvFile``)。
    :class:`SyncTargets` なら両方の参照を見て、どちらにも無いときだけ補う (I2)。
    """
    from devbase.env.collectors.host import _default_host_user, DEFAULT_HOST_SSH_HOST

    suffix = getattr(target, 'suffix', lambda _key: '')
    updated = 0
    if not target.get(keys.HOST_SSH_USER):
        user = _default_host_user()
        if user:
            tail = suffix(keys.HOST_SSH_USER)
            target.set(keys.HOST_SSH_USER, user)
            logger.info("%s: %s を設定%s", keys.HOST_SSH_USER, user, tail)
            updated += 1
    if not target.get(keys.HOST_SSH_HOST):
        tail = suffix(keys.HOST_SSH_HOST)
        target.set(keys.HOST_SSH_HOST, DEFAULT_HOST_SSH_HOST)
        logger.info("%s: %s を設定%s", keys.HOST_SSH_HOST, DEFAULT_HOST_SSH_HOST, tail)
        updated += 1
    return updated


def _aws_payload(value: Optional[str]):
    """``AWS_CONFIG_BASE64`` の中身 (ファイル名 → バイト列)。読めなければ ``None``"""
    import base64
    import io
    import tarfile

    if not value:
        return None
    try:
        with tarfile.open(fileobj=io.BytesIO(base64.b64decode(value)), mode='r:*') as tar:
            return {m.name: tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}
    except (ValueError, tarfile.TarError, OSError, AttributeError):
        return None


def _same_aws_payload(stored: Optional[str], encoded: str) -> bool:
    """tar の時刻の違いを無視して、中のファイルが同じかを比べる"""
    if stored == encoded:
        return True
    current = _aws_payload(encoded)
    return current is not None and current == _aws_payload(stored)


_AWS_LABEL = 'AWS認証'


def _report_unknown_profiles(payload) -> None:
    """選んだのに ``~/.aws/config`` に無いプロファイルを 1 行ずつ知らせる"""
    for name in payload.unknown:
        logger.info("%s: 選んだプロファイル %s が ~/.aws/config にありません", _AWS_LABEL, name)


def _report_profile_conflicts(payload) -> bool:
    """空白だけが違う見出しの節を警告する。あれば真 (書かない)"""
    for name in payload.conflicts:
        logger.warning("%s: [%s] と空白だけが違う見出しの節が ~/.aws にあるため書きません",
                       _AWS_LABEL, name)
    return bool(payload.conflicts)


def _aws_sync_plan(ctx: _SyncContext):
    """AWS の入れ直しの作り方と取り込みの選択 ``(encode_fn, selection)``。書かないなら ``None``。

    - 控えの項目が ``aws_profiles`` なら、控えの ``profiles`` とその連なりだけを切り出す (I7)
    - 控えの項目が ``tar_base64`` (選択を持たない既存の項目を含む) なら丸ごと (I8)
    - 控えに項目が無く参照にキーがあれば、値に入っているプロファイルを選択とみなす。今のファイルの
      プロファイルの集合が値のプロファイルの集合と一致すれば丸ごと。値が読めない、または値にあって
      今のファイルに無いプロファイルがあれば書かない (決定 10)
    """
    source = ctx.sources.get_source('aws')
    if source and source.get('type') == 'aws_profiles':
        return _aws_plan_for_selection(ctx, list(source.get('profiles') or []))
    if source:
        return _aws_whole_plan()
    return _aws_plan_for_unregistered(ctx)


def _aws_whole_plan():
    """``~/.aws`` を丸ごと入れ直す計画 ``(encode_fn, ALL)`` (I8)"""
    from devbase.env.collectors.aws import _encode_aws_config_files
    from devbase.env.host_import import ALL

    return _encode_aws_config_files, ALL


def _aws_plan_for_selection(ctx: _SyncContext, profiles):
    """控えが ``aws_profiles`` のとき、選んだプロファイルとその連なりだけを切り出す計画 (I7)"""
    from devbase.env import aws_profiles

    plan = (lambda: aws_profiles.build_from_home(profiles).encode()), profiles
    key = keys.AWS_CONFIG_BASE64
    targets = ctx.targets
    if targets.holder(key) is None:
        return plan
    payload = aws_profiles.build_from_home(profiles)
    _report_unknown_profiles(payload)
    if _report_profile_conflicts(payload):
        return None
    # 選んだプロファイルが消えていれば控えと比べられず書かない (_sync_source が知らせる)
    if not payload.unknown and not _aws_selection_covers(targets, key, payload):
        dest = targets.target_for(key)
        logger.info("%s: %sの値に選択外のプロファイルがあるため書きません"
                    "（選択はグループの控えのもの。入れ直すなら devbase env init --reset）",
                    _AWS_LABEL, ctx.store.display_label(dest.ref))
        return None
    return plan


def _aws_plan_for_unregistered(ctx: _SyncContext):
    """控えに項目が無いとき、参照の値のプロファイルを選択とみなす計画 (決定 10)"""
    from devbase.env import aws_profiles
    from devbase.env.collectors.aws import _encode_aws_config_files

    key = keys.AWS_CONFIG_BASE64
    targets = ctx.targets
    holder = targets.holder(key)
    if holder is None:
        return _encode_aws_config_files, _KEEP_SELECTION
    in_value = aws_profiles.profiles_in_value(targets.get(key))
    if in_value is None:
        logger.info("%s: ソース未登録（%sにキーがあります）。値を読めないため書きません",
                    _AWS_LABEL, ctx.store.display_label(holder.ref))
        return None
    config_text, credentials_text = aws_profiles.read_home()
    # 丸ごとの判定は credentials にだけあるプロファイルも含める (値の側の名前と同じ数え方)。
    # 値にあって今のファイルに無いプロファイルがあるときに丸ごとにすると、共通の値から消えるため
    # 集合が一致するときだけ丸ごとにする (それ以外は build の unknown で書かずに止まる)
    current = (set(aws_profiles.profile_names(config_text))
               | set(aws_profiles.credential_names(credentials_text)))
    if current == set(in_value):
        return _aws_whole_plan()
    payload = aws_profiles.build(config_text, credentials_text, in_value)
    if payload.unknown:
        _report_unknown_profiles(payload)
        return None
    if _report_profile_conflicts(payload):
        return None
    # 控えに残すのは選んだプロファイルだけで、連なりで入った節は含めない (sync の時点で求め直す)
    return payload.encode, aws_profiles.chosen_in_value(targets.get(key)) or in_value


def _aws_selection_covers(targets, key, payload) -> bool:
    """控えの選択で書き直しても、書く先の値のプロファイルが消えないか。

    選択の控えはグループに 1 つで、どの参照へ書いたときの選択かを持たない。個人共通の値は
    チーム共通の選択とは別に作られ得るため、書く先の値に選択 (と連なり) の外のプロファイルが
    あれば、書き直すとそれが消える (#314 I7)。書く先に値が無ければ消えるものは無い。
    """
    from devbase.env import aws_profiles

    dest = targets.target_for(key)
    in_dest = aws_profiles.profiles_in_value(dest.get(key))
    if in_dest is None:
        return dest.get(key) is None
    in_payload = aws_profiles.profiles_in_value(payload.encode())
    return set(in_dest) <= set(in_payload or [])


def _sync_unregistered(ctx: _SyncContext, key, label, encode_fn, same=None) -> None:
    """控えに項目の無いソースのキーが参照にあるとき (I10・決定 2)。``ctx.counts`` に集計する。

    黙って飛ばさず 1 行を出し、今のファイルの値と比べて違えば書く。比べた後は控えに
    登録する (以後はハッシュで検出する)。
    """
    targets = ctx.targets
    holder = targets.holder(key)
    if holder is None:
        return
    head = f"{label}: ソース未登録（{ctx.store.display_label(holder.ref)}にキーがあります）。"
    encoded = encode_fn()
    if not encoded:
        logger.info("%s元のファイルがありません", head)
        return
    ctx.counts.registered = True
    same = same or (lambda a, b: a == b)
    if same(targets.get(key), encoded):
        logger.info("%s今のファイルと比べて変更なし", head)
        return
    ctx.write(key, encoded, f"{head}今のファイルと比べて")


def _sync_source(ctx: _SyncContext, name, label, encode_fn, *, env_key, same=None) -> None:
    """AWS/Gitなどの単一ソース同期の共通処理。``ctx.counts`` に集計する。"""
    source = ctx.sources.get_source(name)
    if not source:
        _sync_unregistered(ctx, env_key, label, encode_fn, same)
        return
    if ctx.targets.holder(source.get('env_key') or env_key) is None:
        # I5: 控えに項目があっても、参照に無いキーは書かない (取り込むかは init が決める)
        logger.info("%s: %s", label, _NO_KEY_HINT)
        return

    changed = ctx.sources.check_changed(name)
    if changed:
        encoded = encode_fn()
        if encoded:
            ctx.write(source['env_key'], encoded, f"{label}: ")
        else:
            logger.warning("%s: エンコードに失敗", label)
    elif changed is False:
        logger.info("%s: 変更なし", label)
    else:
        logger.info("%s: 控えと比べられません（ハッシュか元のファイルがありません）", label)


def _gcp_credentials(files) -> dict:
    """参照に GCP の認証のキーがあるプロファイル → その認証ファイル (見つからなければ ``None``)。

    キー ``GCP_CREDENTIALS_BASE64_<名前>`` から名前を取り出し、``~/gcp-credentials/`` で引く
    (同期と控えの登録が同じ求め方を使う)。並びは後に渡した参照のキーが先。
    """
    from devbase.env.collectors.google import find_credential_files

    prefix = keys.GCP_CREDENTIALS_BASE64_PREFIX
    resolve = find_credential_files().lookup
    names = dict.fromkeys(key[len(prefix):] for f in reversed(files) for key in f.get_all()
                          if key.startswith(prefix))
    return {name: resolve(name) for name in names}


def _encode_file(path: Optional[Path]) -> Optional[str]:
    """ファイルの中身の base64。``path`` が無ければ ``None``"""
    import base64

    return base64.b64encode(path.read_bytes()).decode('ascii') if path else None


def _registered_gcp_file(profile_info: dict) -> Optional[Path]:
    """控えのプロファイルの項目が指す認証ファイル。項目に無い・ファイルが無ければ ``None``"""
    file_str = profile_info.get('file', '')
    if not file_str:
        return None
    path = Path(file_str).expanduser()
    return path if path.exists() else None


def _sync_gcp(ctx: _SyncContext) -> None:
    """GCPプロファイルの同期処理。``ctx.counts`` に集計する。

    控えへの登録はプロファイル単位で見る。参照にあって控えに無いプロファイルは、
    今のファイルと比べてから控えへ登録する (I10)。
    """
    gcp_source = ctx.sources.get_source('gcp') or {}
    registered = gcp_source.get('profiles', {})
    _sync_unregistered_gcp(ctx, registered)
    if gcp_source:
        _sync_registered_gcp(ctx, registered)


def _sync_unregistered_gcp(ctx: _SyncContext, registered) -> None:
    """参照にあって控えに無いプロファイル (I10)"""
    found = _gcp_credentials(ctx.targets.files)
    for name in sorted(set(found) - set(registered)):
        _sync_unregistered(ctx, keys.gcp_credentials_key(name), f"GCP認証 ({name})",
                           lambda path=found[name]: _encode_file(path))


def _sync_registered_gcp(ctx: _SyncContext, registered) -> None:
    """控えにあるプロファイルを、控えのハッシュと比べて入れ直す"""
    for name, changed in ctx.sources.check_gcp_changed().items():
        label = f"GCP認証 ({name})"
        key = keys.gcp_credentials_key(name)
        if ctx.targets.holder(key) is None:
            # I5: 参照から消したプロファイルの鍵は書き戻さない
            logger.info("%s: %s", label, _NO_KEY_HINT)
            continue
        if not changed:
            logger.info("%s: 変更なし", label)
            continue
        path = _registered_gcp_file(registered.get(name, {}))
        if path is not None:
            ctx.write(key, _encode_file(path), f"{label}: ")


def _print_env_vars(vars_dict, keys_only, reveal):
    """変数一覧の表示（重複排除用共通関数）"""
    if not vars_dict:
        print("  (変数なし)")
        return
    fmt = (lambda k: f"  {k}") if keys_only else (lambda k: f"  {k:<35} {_format_value(k, vars_dict[k], reveal)}")
    print('\n'.join(fmt(k) for k in sorted(vars_dict)))


def cmd_env_list(devbase_root: Path, global_only: bool = False,
                 project_only: bool = False, reveal: bool = False,
                 keys_only: bool = False, user: bool = False,
                 group: Optional[str] = None) -> int:
    """設定済み変数の一覧表示

    適用範囲の軸は ``-g`` / ``-p`` で、持ち主の軸は ``--user`` で絞る。指定の無い軸は
    絞らない。チーム共通の節は変数が 0 件でも出し、それ以外は存在する参照だけ出す
    (個人単位の参照を持たない backend では、出力は従来と同じになる)。

    ``group`` は ``--group`` (PLAN56)。プロジェクトのグループと違う置き場なら、``-p`` は
    1 で止め、``-p`` なしはプロジェクトの節を出さない (その旨を標準エラーへ 1 行出す)。
    """
    store = _secret_store(devbase_root)
    owners = (True,) if user else (False, True)
    try:
        target = _target_group(devbase_root, store, group)
        include_project = not global_only and _include_project_refs(
            devbase_root, store, group, refuse=project_only)
    except GroupOptionError as e:
        logger.error("%s", e)
        return e.exit_code

    if not project_only:
        _list_global_sections(devbase_root, store, owners, target, keys_only, reveal)
    if include_project:
        _list_project_sections(devbase_root, store, owners, target, keys_only, reveal)
    return 0


def _print_env_section(title: str, count_label: str, env_vars, keys_only, reveal) -> None:
    """``env list`` の節の 1 つ分 (見出し → 変数 → 件数の行)"""
    print(f"\n=== {title} ===")
    _print_env_vars(env_vars, keys_only, reveal)
    print(f"\n{count_label}: {len(env_vars)}変数")


def _list_global_sections(devbase_root: Path, store, owners, target, keys_only, reveal) -> None:
    """共通の節を持ち主ごとに出す。チーム共通は 0 件でも出し、個人共通は在るときだけ"""
    for as_user in owners:
        env_file = _global_env(devbase_root, user=as_user, store=store, group=target)
        if as_user and not env_file.file_exists():
            continue
        all_vars = env_file.get_all()
        label = store.display_label(env_file.ref)
        _print_env_section(f"{label} ({env_file.path}{_mode_suffix(env_file)})", label,
                           all_vars, keys_only, reveal)


def _list_project_sections(devbase_root: Path, store, owners, target, keys_only, reveal) -> None:
    """プロジェクトの節を持ち主ごとに、参照が在るときだけ出す"""
    for as_user in owners:
        proj_env = _project_env(devbase_root, user=as_user, store=store, group=target)
        if proj_env is None or not proj_env.file_exists():
            continue
        proj_vars = proj_env.get_all()
        label = '個人のプロジェクト' if as_user else 'プロジェクト'
        suffix = _group_suffix(store, proj_env.ref)
        _print_env_section(
            f"{label}: {proj_env.ref.name}{suffix} ({proj_env.path}{_mode_suffix(proj_env)})",
            f"{label}{suffix}", proj_vars, keys_only, reveal)


def _group_suffix(store, ref) -> str:
    """見出しに付けるグループの表示 (``（グループ umbrella → acme）``)。グループの無い参照では空。

    文言は ``SecretRef.label()`` が持ち、ここでは写さずに差分だけを取り出す。読み替えの
    有無は ``SecretStore.display_label`` が決める (PLAN64 決定 3)。グループを外した参照の
    表示は読み替えに左右されないため、差分はグループの部分だけになる。
    """
    from dataclasses import replace

    return store.display_label(ref)[len(replace(ref, group=None).label()):]


def _include_project_refs(devbase_root: Path, store, group: Optional[str], *,
                          refuse: bool) -> bool:
    """``list`` / ``get`` がプロジェクトの参照を含めるか。

    ``--group`` がプロジェクトのグループと違う置き場なら含めない。``refuse`` (``list -p``) は
    :class:`GroupOptionError` (終了コード 1) で止め、それ以外は標準エラーへ 1 行出す。
    """
    name = _current_project_name(devbase_root)
    if name is None:
        return False
    mismatch = _project_group_mismatch(devbase_root, store, group, name)
    if mismatch is None:
        return True
    if refuse:
        raise GroupOptionError(f"{mismatch}。-p では読めません", exit_code=1)
    logger.warning("%s。プロジェクト %s の参照は含めません", mismatch, name)
    return False


def _mode_suffix(env_file) -> str:
    """一覧表示で保存形式を示す接尾辞。平文のときは何も足さない。

    age は従来どおり ``[暗号化]``、サーバ backend は backend 名を示す。
    """
    from devbase.env.secret_store import MODE_ABSENT, MODE_AGE, MODE_PLAINTEXT

    mode = env_file.mode()
    if mode == MODE_AGE:
        return ' [暗号化]'
    if mode in (MODE_PLAINTEXT, MODE_ABSENT):
        return ''
    return f' [{mode}]'


#: キー名にこれらを含む値は ``--reveal`` が無ければ伏せる
_SENSITIVE_KEY_PARTS = ('KEY', 'SECRET', 'TOKEN', 'PASSWORD', 'CREDENTIALS', 'BASE64')
_MASK = "██████"
#: 伏せた値でも長さを添える文字数の下限 (これを超えたら添える)
_MASK_LENGTH_SHOWN_OVER = 100
#: 平文で出す値の上限の文字数。超えたら先頭を切り出して ``...`` を足す
_VALUE_DISPLAY_MAX = 60
_ELLIPSIS = "..."


def _format_value(key: str, value: str, reveal: bool) -> str:
    """表示用に値をフォーマットする"""
    is_sensitive = any(p in key.upper() for p in _SENSITIVE_KEY_PARTS)

    if is_sensitive and not reveal:
        if len(value) > _MASK_LENGTH_SHOWN_OVER:
            return f"{_MASK} ({len(value)}文字)"
        return _MASK
    if len(value) > _VALUE_DISPLAY_MAX:
        return value[:_VALUE_DISPLAY_MAX - len(_ELLIPSIS)] + _ELLIPSIS
    return value


def cmd_env_set(devbase_root: Path, assignment: str, project: bool = False,
                user: bool = False, group: Optional[str] = None) -> int:
    """変数を設定する

    ``DEVBASE_ACCOUNT_GROUP`` は置き場を開く前に拒否する (PLAN62 決定 7)。置き場の値は
    アカウントグループの決定に使われない (:func:`devbase.env.runtime.resolve` が合成しない)
    ため、書いても使われない値を新たに作らない。:func:`_open_target_env` より前に返すので、
    書き込み・ファイルの作成・書き込みのための読み出し (``fresh``) も、``--group`` の検査も
    起きない。
    """
    if '=' not in assignment:
        logger.error("形式: devbase env set KEY=VALUE")
        return 1

    key, _, value = assignment.partition('=')
    key = key.strip()
    value = value.strip()

    if not key:
        logger.error("キー名が空です")
        return 1

    if key == keys.DEVBASE_ACCOUNT_GROUP:
        logger.error(
            "%s は機密の置き場へは書けません（置き場の値はアカウントグループの決定に"
            "使われません）。projects/<name>/env に書いてください",
            keys.DEVBASE_ACCOUNT_GROUP)
        return 1

    env_file, rc = _open_target_env(devbase_root, project, user=user, group=group)
    if env_file is None:
        return rc

    try:
        env_file.set(key, value)
        env_file.save()
    except DevbaseError as e:
        logger.error("%s", e)
        return 1

    logger.info("%s を設定しました (%s)", key, env_file.path)
    return 0


def _lookup_and_print(make_env_file: Callable[[bool], Any], owners, key: str,
                      must_exist: Callable[[bool], bool]) -> bool:
    """``owners`` の順に env を開いて ``key`` を探し、見つかれば値を出して真を返す。

    ``make_env_file`` が ``None`` を返した単位は飛ばす。``must_exist`` が真の単位は、
    ファイルが無ければ読まずに飛ばす。
    """
    for as_user in owners:
        env_file = make_env_file(as_user)
        if env_file is None or (must_exist(as_user) and not env_file.file_exists()):
            continue
        value = env_file.get(key)
        if value is not None:
            print(value)
            return True
    return False


def cmd_env_get(devbase_root: Path, key: str, user: bool = False,
                group: Optional[str] = None) -> int:
    """変数の値を取得する

    探索順は 個人共通 → チーム共通 → 個人のプロジェクト → チームのプロジェクト。
    適用範囲の順は現行のまま共通が先で、同じ適用範囲では個人単位を先に見る
    (PLAN51 設計 2)。``--user`` を付けると個人単位だけを探す。

    ``group`` は ``--group`` (PLAN56)。プロジェクトのグループと違う置き場なら、共通の参照
    だけを探す (プロジェクトの参照を含めなかった旨を標準エラーへ 1 行出す)。
    """
    store = _secret_store(devbase_root)
    owners = (True,) if user else (True, False)
    try:
        target = _target_group(devbase_root, store, group)
        include_project = _include_project_refs(devbase_root, store, group, refuse=False)
    except GroupOptionError as e:
        logger.error("%s", e)
        return e.exit_code

    # 共通はチーム単位の参照だけ、ファイルの有無を確かめずに読む。
    if _lookup_and_print(
            lambda as_user: _global_env(devbase_root, user=as_user, store=store, group=target),
            owners, key, must_exist=lambda as_user: as_user):
        return 0
    if include_project and _lookup_and_print(
            lambda as_user: _project_env(devbase_root, user=as_user, store=store, group=target),
            owners, key, must_exist=lambda as_user: True):
        return 0

    logger.error("変数 '%s' は設定されていません", key)
    return 1


def cmd_env_delete(devbase_root: Path, key: str, project: bool = False,
                   user: bool = False, group: Optional[str] = None) -> int:
    """変数を削除する

    ``--project`` を受けるのは、暗号化された設定は利用者がエディタで直接開いて
    不要なキーを消せないため。CLI からプロジェクト設定を掃除する手段が要る。
    """
    env_file, rc = _open_target_env(devbase_root, project, user=user, group=group)
    if env_file is None:
        return rc

    try:
        if env_file.delete(key):
            env_file.save()
            logger.info("%s を削除しました (%s)", key, env_file.path)
            return 0
    except DevbaseError as e:
        logger.error("%s", e)
        return 1

    logger.error("変数 '%s' は存在しません", key)
    return 1


def cmd_env_edit(devbase_root: Path, project: bool = False, user: bool = False,
                 group: Optional[str] = None) -> int:
    """エディタで.envを開く

    ``--project`` を受けるのは delete と同じ理由。保存先をファイルとして直接開いて
    よいのは平文の backend だけで (``direct_edit``)、それ以外は
    ``_edit_via_tempfile`` 経由で 読み出し → 編集 → 書き戻し する。判定を
    「暗号化されているか」ではなく「直接編集できるか」にするのは、サーバ backend の
    ``path()`` が ``<mount>/<パス>`` を ``Path`` にしただけの値で、開いても機密は無いため。
    """
    env_file, rc = _open_target_env(devbase_root, project, user=user, group=group)
    if env_file is None:
        return rc

    editor = os.environ.get('EDITOR', 'vi')

    try:
        direct = env_file.direct_edit()
    except DevbaseError as e:
        logger.error("%s", e)
        return 1
    if direct:
        # 直接編集は devbase が書かず save_bytes を通らないので、エディタを開く前に
        # 機密の書き込みの知らせをここで出す (#245)
        from devbase.env.secret_store import warn_unusable_project_name
        warn_unusable_project_name(env_file.ref)
        return subprocess.call([editor, str(env_file.path)])

    return _edit_via_tempfile(env_file, editor)


def _edit_via_tempfile(env_file, editor: str) -> int:
    """直接開けない保存先 (暗号化・サーバ) を、平文を残さずにエディタで編集する。

    エディタは平文のファイルしか開けないため、読み出した内容を一時ファイルへ書いて
    編集させ、保存後に保存先へ書き戻してから消す。一時ファイルは自分専用の
    ``0700`` ディレクトリに ``0600`` で作り、正常終了でも異常終了でも
    ``finally`` で必ず削除する。

    ここだけは平文が一瞬ディスクに載る。エディタの外部プロセスに値を渡す方法が
    他に無いためで、恒久的な平文ファイルを作らないという方針の例外として扱う
    (plan35 §7 の「守れないもの」に対応する)。
    """
    import shutil
    import tempfile

    from devbase.env import io_common as _io_common
    from devbase.errors import DevbaseError

    try:
        # 辞書ではなく原文のバイト列を取り出す。辞書経由だとコメント・空行・
        # ``export`` 表記が落ち、編集しただけで利用者の書いた内容が消えてしまう。
        original = env_file.load_bytes()
    except DevbaseError as e:
        logger.error("%s", e)
        return 1

    workdir = Path(tempfile.mkdtemp(prefix='devbase-env-'))
    tmp_path = workdir / '.env'
    try:
        _io_common.write_secure_bytes(tmp_path, original)
        before = tmp_path.read_bytes()

        rc = subprocess.call([editor, str(tmp_path)])
        if rc != 0:
            logger.error("エディタが異常終了したため保存しません (exit=%d)", rc)
            return rc

        after = tmp_path.read_bytes()
        if after == before:
            logger.info("変更はありません")
            return 0

        try:
            # 保存前の妥当性確認と、件数表示のためだけに解析する。
            # 保存自体は編集後の原文をそのまま書き戻す。
            edited = EnvFile.parse_bytes(after)
        except UnicodeDecodeError as e:
            logger.error("編集結果を UTF-8 として読めませんでした: %s", e)
            return 1

        env_file.save_bytes(after)
        logger.info("保存しました: %s (%d変数)", env_file.path, len(edited))
        return 0
    except DevbaseError as e:
        logger.error("%s", e)
        return 1
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _generated_secret(spec: str) -> str:
    """``generate`` の指定 (``token`` か ``token:<長さ>``) から自動生成の値を作る (既定 64 文字)"""
    import secrets
    length = 64
    if ':' in spec:
        _, length_str = spec.split(':', 1)
        length = int(length_str)
    return secrets.token_hex(length // 2)


def _prompt_env_var(env_file, var: dict) -> bool:
    """1 つの変数の値を入力で求めて書く。必須なのに空なら誤りを出して False を返す。"""
    name = var.get('name', '')
    prompt = var.get('prompt', name)
    default = var.get('default', '')
    required = var.get('required', False)
    suffix = f" (デフォルト: {default})" if default else ""
    suffix += " (必須)" if required else " (空でスキップ)"
    value = safe_input(f"{prompt}{suffix}: ", default)
    if value:
        env_file.set(name, value)
    elif required:
        logger.error("必須変数 '%s' が設定されていません", name)
        return False
    return True


def _collect_from_env_yml(env_file, variables: list) -> bool:
    """env.yml の変数定義に従って設定値を収集する。必須値未入力なら False を返す。"""
    for var in variables:
        name = var.get('name', '')
        generate = var.get('generate', '')

        existing = env_file.get(name)
        if existing:
            print(f"{name}: 設定済み")
            continue

        if generate:
            env_file.set(name, _generated_secret(generate))
            print(f"{name}: (自動生成)")
        elif not _prompt_env_var(env_file, var):
            return False
    return True


def _collect_interactively(env_file) -> None:
    """env.yml 不在時の手入力ループ"""
    print("env.yml が見つかりません。手動で変数を追加してください。")
    print("(Ctrl+Dで終了)")
    try:
        while True:
            line = safe_input("\nKEY=VALUE (空で終了): ")
            if not line:
                break
            if '=' in line:
                key, _, value = line.partition('=')
                env_file.set(key.strip(), value.strip())
            else:
                print("形式: KEY=VALUE")
    except EOFError:
        pass


def cmd_env_project(devbase_root: Path) -> int:
    """プロジェクト固有変数の設定（対話式）。宛先はプロジェクトのグループの参照 (PLAN56)"""
    store = _secret_store(devbase_root)
    name = _current_project_name(devbase_root)
    env_file = None
    if name is not None:
        try:
            group = _target_group(devbase_root, store, None)
        except GroupOptionError as e:
            logger.error("%s", e)
            return e.exit_code
        env_file = _project_env(devbase_root, store=store, group=group)
    if env_file is None:
        logger.error("projects/ 配下で実行してください")
        return 1

    project_name = env_file.ref.name
    env_yml_path = Path(devbase_root) / 'projects' / project_name / 'env.yml'
    env_file.load()

    print(f"\n=== {project_name} プロジェクト環境変数 ===")

    if env_yml_path.exists():
        with open(env_yml_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f) or {}

        variables = config.get('variables', [])
        if not _collect_from_env_yml(env_file, variables):
            return 1
    else:
        _collect_interactively(env_file)

    env_file.save()
    logger.info("保存完了: %s (%d変数)", env_file.path, env_file.count())
    return 0


def _run_for_group(devbase_root: Path, args, opts, run) -> int:
    """export / import の共通部分。``--group`` を対象のグループへ読み替えてから ``run`` を呼ぶ。

    読み替えに失敗したときは ``run`` を呼ばず、エラーを出して終了コードを返す。
    """
    try:
        opts.group = _target_group(devbase_root, _secret_store(devbase_root),
                                   getattr(args, 'group', None))
    except GroupOptionError as e:
        logger.error("%s", e)
        return e.exit_code
    return run(devbase_root, opts)


def cmd_env_export(devbase_root: Path, args) -> int:
    """devbase env export"""
    from devbase.env.io_export import ExportOptions, export

    opts = ExportOptions(
        dest=getattr(args, 'dest', None),
        include_global=not getattr(args, 'no_global', False),
        include_metadata=not getattr(args, 'no_metadata', False),
        include_projects=getattr(args, 'include_projects', None),
        exclude_projects=list(getattr(args, 'exclude_projects', []) or []),
        recipients=list(getattr(args, 'recipients', []) or []),
        passphrase_env=getattr(args, 'passphrase_env', None),
        passphrase_stdin=getattr(args, 'passphrase_stdin', False),
        force_unencrypted=getattr(args, 'force_unencrypted', False),
        unsafe_allow_unencrypted_bucket=getattr(
            args, 'unsafe_allow_unencrypted_bucket', False
        ),
    )
    return _run_for_group(devbase_root, args, opts, export)


def cmd_env_import(devbase_root: Path, args) -> int:
    """devbase env import"""
    from devbase.env.io_import import ImportOptions, import_bundle

    replace_keys_arg = getattr(args, 'replace_keys', '') or ''
    replace_keys = [k.strip() for k in replace_keys_arg.split(',') if k.strip()]

    opts = ImportOptions(
        source=getattr(args, 'source'),
        merge=getattr(args, 'merge', 'keep-existing'),
        replace_keys=replace_keys,
        replace=getattr(args, 'replace', False),
        dry_run=getattr(args, 'dry_run', False),
        identities=list(getattr(args, 'identities', []) or []),
        passphrase_env=getattr(args, 'passphrase_env', None),
        passphrase_stdin=getattr(args, 'passphrase_stdin', False),
        include_projects=getattr(args, 'include_projects', None),
        exclude_projects=list(getattr(args, 'exclude_projects', []) or []),
        include_global=not getattr(args, 'no_global', False),
        include_metadata=not getattr(args, 'no_metadata', False),
        merge_metadata=getattr(args, 'merge_metadata', False),
        backup_dir=getattr(args, 'backup_dir', None),
        keep_last=getattr(args, 'keep_last', 10),
    )
    return _run_for_group(devbase_root, args, opts, import_bundle)


def _has_encrypted_secrets(devbase_root: Path) -> bool:
    """暗号化済みの機密が 1 つでも存在するか"""
    from devbase.env.secret_store import SecretStore, SecretRef

    store = SecretStore(devbase_root)
    if store.age.exists(SecretRef.for_global()):
        return True
    return bool(store.project_names())


def _print_key_backup_notice(path, public: str) -> None:
    print()
    print("=" * 60)
    print("鍵のバックアップを必ず取ってください")
    print("=" * 60)
    print(f"  鍵ファイル: {path}")
    print(f"  公開鍵    : {public}")
    print()
    print("  この鍵を失うと、暗号化した機密は誰にも復号できません。")
    print("  パスワード管理ツールなど、端末とは別の場所へ複製を保管してください。")
    print("=" * 60)


def _show_existing_key(path: Path) -> int:
    """既に在る鍵の公開鍵と作り直し方を出す (``--force`` が無いとき)。読めなければ 1"""
    from devbase.env import agekeys

    try:
        public = agekeys.read_public_key(path)
    except DevbaseError as e:
        logger.error("%s", e)
        return 1
    print(f"鍵は既に存在します: {path}")
    print(f"  公開鍵: {public}")
    print("  作り直す場合: devbase env keygen --force")
    return 0


def _refuse_unreadable_key(path: Path) -> bool:
    """既存の鍵が在るのに読めなければ、上書きを中止する旨を出して真を返す。"""
    # 書き込みの原子性は agekeys.generate_key_file →
    # io_common.write_secure_bytes_atomic (一時ファイル + fsync + os.replace) が
    # 担保しており、生成が途中で失敗しても既存の鍵ファイルは元のまま残る。
    # したがってこの層で「内容をメモリへ退避して書き戻す」手動ロールバックは重ねない。
    # 重ねてもリストア自体が失敗しうるぶん壊れ方の種類が増えるだけで、守れるものが
    # 増えないため。将来ここへロールバックを足したくなったら、まず io 層の原子性が
    # 破れていないかを疑うこと。
    #
    # 一方で「既存鍵が在るのに読めない」ときに中止するガードは、原子性とは別の目的で
    # 残す。読めないだけなら権限を直せば回収できる可能性があるのに、生成が成功すると
    # 旧鍵は上書きで確実に消えるため。判定は確認プロンプトより前に置き、
    # 「同意させてから中止する」空振りを避ける。
    if path.exists() and not os.access(path, os.R_OK):
        logger.error(
            "既存の鍵ファイルを読めないため、上書きを中止しました: %s", path)
        logger.error(
            "権限を確認するか、不要と判断できる場合は手動で退避してから"
            "再実行してください")
        return True
    return False


def _confirm_key_regeneration(devbase_root: Path, path: Path) -> bool:
    """既存の鍵を作り直す同意を求める。``yes`` と入力されなければ中止を出して偽を返す。"""
    # ここへ来るのは「--force で作り直す」場合だけ。既存鍵を捨てる操作なので、常に
    # 明示的な同意を取る。
    #
    # 鍵は ~/.config/devbase/age/keys.txt = 全ワークスペース共通のグローバル資産
    # なのに対し、暗号化された機密はワークスペースごとに散らばっている。同意の要否を
    # カレントの DEVBASE_ROOT に機密があるか (_has_encrypted_secrets) で決めると、
    # まだ機密の無い別プロジェクトで --force した瞬間に無警告で鍵が消え、他プロジェクトの
    # 機密が復旧不能になる。カレントの状況は「文言をどれだけ強くするか」にだけ使う。
    print("鍵ファイルを作り直します。この鍵は全プロジェクト共通です。")
    print(f"  鍵ファイル: {path}")
    if _has_encrypted_secrets(devbase_root):
        print("  このワークスペースには暗号化済みの機密があり、"
              "旧鍵でしか復号できないものは失われます。")
    print("  他のワークスペースで暗号化した機密も、"
          "旧鍵を失うと復号できなくなります。")
    print("  続行前に旧鍵のバックアップがあるか確認してください。")
    answer = safe_input("続行しますか? (yes と入力): ")
    if answer != 'yes':
        print("中止しました")
        return False
    return True


def cmd_env_keygen(devbase_root: Path, force: bool = False,
                   assume_yes: bool = False) -> int:
    """devbase 専用の age 鍵を生成する

    生成先は必ず ``agekeys.key_file_path()`` (= ``DEVBASE_AGE_KEY_FILE`` があれば
    それ、無ければ ``~/.config/devbase/age/keys.txt``) にする。生成先を CLI 引数で
    自由に選べるようにすると、復号側の ``agekeys.resolve_identities()`` はそのパスを
    探索しないため「生成した鍵で保存した機密を復号できない」状態を作れてしまう。
    場所を変えたい場合は ``DEVBASE_AGE_KEY_FILE`` を設定してから実行してもらい、
    生成先と探索先が構造的に一致する契約を保つ。
    """
    from devbase.env import agekeys

    path = agekeys.key_file_path()

    if path.exists() and not force:
        return _show_existing_key(path)

    # keygen はワークスペース固有の受信者リスト (secrets/recipients.txt) を触らない。
    # 鍵はグローバル (~/.config/devbase/age/keys.txt) なのに受信者リストは
    # ワークスペースごとに存在するため、ここで書き込むと別ワークスペースには旧公開鍵が
    # 取り残され、既に失われた秘密鍵に対応する公開鍵で暗号化してしまう。
    # agekeys.resolve_recipients() は recipients.txt が無ければ鍵ファイルの公開鍵へ
    # フォールバックするので、単独利用ではリストを作る必要がない。チーム運用で明示的に
    # 受信者を足す経路 (rekey) だけが recipients.txt を作る。
    if _refuse_unreadable_key(path):
        return 1
    if path.exists() and not assume_yes and not _confirm_key_regeneration(devbase_root, path):
        return 1

    # force はコマンドの --force をそのまま渡す。ここで無条件に force=True に
    # すると、上の path.exists() 判定から実際の書き込みまでの隙間に他プロセスが
    # 鍵を作っていた場合、利用者が上書きを要求していないのにその鍵を消してしまう
    # (TOCTOU)。force=False なら agekeys 側が O_CREAT|O_EXCL で作るため、隙間に
    # 現れた鍵は上書きされずエラーで止まる。
    try:
        path, public = agekeys.generate_key_file(path, force=force)
    except (DevbaseError, OSError) as e:
        # 新規生成は排他作成、--force の差し替えは atomic なので、いずれの失敗でも
        # 既に在る鍵はそのまま残っている。
        logger.error("%s", e)
        return 1

    logger.info("鍵を生成しました: %s", path)
    _print_key_backup_notice(path, public)
    return 0


def _record_aws_source(sources: SourcesManager, aws_selection) -> None:
    """AWS の取り込みの選択に合わせてソースを登録する (#314 決定 6)"""
    from devbase.env import aws_profiles

    selection = aws_selection
    if selection is _KEEP_SELECTION:
        existing = sources.get_source('aws') or {}
        selection = (existing.get('profiles') if existing.get('type') == 'aws_profiles'
                     else None)
    if isinstance(selection, (list, tuple)):
        payload = aws_profiles.build_from_home(selection)
        h = payload.digest() if selection and not payload.unknown else None
        if h:
            sources.set_source('aws', 'aws_profiles', list(aws_profiles.SOURCE_FILES),
                               keys.AWS_CONFIG_BASE64, h, profiles=list(selection))
    else:
        h = dir_hash(Path.home() / '.aws', ['config', 'credentials'])
        if h:
            sources.set_source('aws', 'tar_base64', list(aws_profiles.SOURCE_FILES),
                               keys.AWS_CONFIG_BASE64, h)


def _record_ssh_source(sources: SourcesManager, ssh_selection) -> None:
    """ssh の設定の取り込みの選択を控えに登録する (#552)。選択が無ければ今の項目のハッシュを更新する"""
    from devbase.env.collectors import ssh

    selection = ssh_selection
    if selection is _KEEP_SELECTION:
        selection = sources.get_source('ssh')
        if not selection or selection.get('type') != ssh.SOURCE_TYPE:
            return
    h = ssh.selection_digest(selection)
    if h:
        sources.set_source('ssh', ssh.SOURCE_TYPE, ["~/.ssh/config"], keys.SSH_CONFIG_BASE64, h,
                           hosts=list(selection.get('hosts') or []),
                           scripts=list(selection.get('scripts') or []),
                           aws_env=dict(selection.get('aws_env') or {}))


def _record_git_source(sources: SourcesManager) -> None:
    """``~/.git-credentials`` をソースとして登録する"""
    cred_path = Path.home() / '.git-credentials'
    h = file_hash(cred_path)
    if h:
        sources.set_source('git_credentials', 'file_base64',
                          ["~/.git-credentials"],
                          keys.GIT_CREDENTIALS_BASE64, h)


def _record_gcp_source(sources: SourcesManager, files, get) -> None:
    """GCP の認証情報をプロファイルごとにソースとして登録する"""
    gcp_profiles = {
        name: {'file': str(path), 'hash': file_hash(path)}
        for name, path in _gcp_credentials(files).items()
        if path and path.exists()
    }

    if gcp_profiles:
        active = get(keys.GCP_ACTIVE_PROFILE, "default")
        sources.set_gcp_source(gcp_profiles, active)


def _update_source_metadata(devbase_root: Path, env_file: EnvFile, *more: EnvFile,
                            aws_selection=_KEEP_SELECTION,
                            ssh_selection=_KEEP_SELECTION) -> None:
    """ソースメタデータを更新する (``env_file`` の参照のグループの控え。PLAN56 決定 13)

    ``more`` を渡すと、どれかの参照にキーがあればソースを登録する (#273 前提 5)。先に
    渡したものを先に見る (``sync`` は個人共通 → チーム共通の順に渡す)。

    ``aws_selection`` は AWS の取り込みの選択 (#314 決定 6)。プロファイルの名前の並びなら
    ``aws_profiles`` の項目、``host_import.ALL`` なら丸ごと (``tar_base64``) で書く。
    渡さなければ今の控えの項目の形を保つ (項目が無ければ丸ごと)。``_SKIP_SELECTION`` なら
    AWS の項目に触れない。
    """
    files = [env_file, *more]
    group = getattr(getattr(env_file, 'ref', None), 'group', None)
    storage_group = _secret_store(devbase_root).storage_group(group) if group else None
    sources = SourcesManager(devbase_root, storage_group)
    sources.load()

    def _get(key, default=None):
        for f in files:
            value = f.get(key)
            if value is not None:
                return value
        return default

    # AWS (``_SKIP_SELECTION`` なら書き込みを見送ったので控えにも触れない)
    if aws_selection is not _SKIP_SELECTION and _get(keys.AWS_CONFIG_BASE64):
        _record_aws_source(sources, aws_selection)

    # ssh の設定 (#552)
    if _get(keys.SSH_CONFIG_BASE64):
        _record_ssh_source(sources, ssh_selection)

    # Git
    if _get(keys.GIT_CREDENTIALS_BASE64):
        _record_git_source(sources)

    # GCP (プロファイルごと)
    _record_gcp_source(sources, files, _get)

    sources.save()
