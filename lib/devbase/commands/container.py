"""Container lifecycle commands (up, down, ps, login, logs, scale, build)"""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from devbase.errors import DevbaseError
from devbase.log import get_logger
from devbase.volume.manager import ensure_volumes
from devbase.volume.compose import (
    HOST_GATEWAY_NAME,
    generate_scaled_compose,
    get_dev_service_name,
)
from devbase.utils.docker import (
    ENTRYPOINT_READY_FILE,
    ContainerStartupError,
    compose_env,
    docker_compose,
    docker_compose_down,
    docker_compose_up,
    wait_for_containers_ready,
    ensure_network,
    running_dev_instances,
)
from devbase.utils.config import get_project_name
from devbase.utils import names
from devbase.utils import docker_context
from devbase.utils.dockerfile import devbase_parent_ref, project_dockerfile_path
from devbase.project import runtime as project_runtime
from devbase.project.local_config import load_project_local_config

logger = get_logger(__name__)

_SCALE_COMPOSE_FILE = Path('.docker-compose.scale.yml')


# ---------------------------------------------------------------------------
# 共通ヘルパー
# ---------------------------------------------------------------------------

def _exit_code(ok: bool) -> int:
    """ビルド成否 (bool) をプロセス互換の終了コードへ写す (True=0 / False=1)。"""
    return 0 if ok else 1


def _devbase_root() -> Optional[Path]:
    root = os.environ.get('DEVBASE_ROOT')
    return Path(root) if root else None


def _env_non_negative_int(env_name: str, default: int) -> int:
    """環境変数から非負整数を読み出す。

    未設定・空文字なら default を返す。
    負値または整数に変換できない場合は warning を出力して default にフォールバックする。
    """
    raw = os.environ.get(env_name)
    if not raw:
        return default
    try:
        value = int(raw)
        if value < 0:
            raise ValueError
        return value
    except ValueError:
        logger.warning(
            "Invalid %s=%r, using default %d",
            env_name, raw, default
        )
        return default


def _inject_secrets(*, required: bool):
    """機密を復号して自プロセスの環境変数へ載せ、載せた内容を返す。

    ``docker compose`` は自分を起動したプロセスの環境変数から値を解決するため、
    Compose を呼ぶ前にここを通す。生成する構成には変数名しか書かないので、
    暗号文も平文ファイルも Compose には渡らない (plan35 §4.3)。

    戻り値を変数名の一覧ではなく :class:`~devbase.env.runtime.SecretEnv` に
    しているのは、構成生成側が**由来 (共通 / プロジェクト) ごとの内訳**を必要
    とするため。サービスが元々参照していなかった由来の機密まで渡さないための
    材料になる。

    ``required=False`` の経路 (down / ps / logs など) では、鍵が無い・復号に
    失敗したというだけでコンテナを止められなくなるのは困るため、警告に留めて
    続行する。値が要るのは主に起動時の変数展開であり、停止や状態確認には
    要らない。

    載せ直す前に :func:`~devbase.env.runtime.clear_injected` を通すのは、
    プロジェクト切替の残留対策。``cli._load_secret_env`` は dispatch の**前**に
    「現在地のプロジェクト」の機密を載せるが、TUI や
    ``python -m devbase.cli project up <other>`` の直接起動ではその後
    ``_resolve_project_name`` が対象プロジェクトへ切り替わる。ここは切替・chdir
    の**後**に呼ばれるので、載せ直しで上書きできる。ただし**上書きだけでは
    足りない**: 切替先に同名のキーが無い機密 (切替元プロジェクト固有のもの) は
    上書きされず残り、Compose や子プロセスへ引き継がれてしまうため、先に
    取り除く。非機密設定 (``env``) 側の ``_CALLER_ENV_KEYS`` /
    :func:`_resolve_project_name` と同じ扱いを機密にも与えることになる。
    """
    from devbase.env import runtime as _runtime
    from devbase.errors import DevbaseError

    root = _devbase_root()
    if root is None:
        return _runtime.SecretEnv()
    _runtime.clear_injected()
    try:
        return _runtime.inject(root, _runtime.current_project_name(root))
    except DevbaseError as e:
        if required:
            raise
        logger.warning("機密を読み込めませんでした (続行します): %s", e)
        return _runtime.SecretEnv()
    finally:
        # 機密ストアに DOCKER_CONTEXT / DOCKER_GID / DOCKER_HOST があると、注入が
        # 確定済みの接続先を上書きする。反映は冪等なので注入のたびに当て直す
        # (PLAN52 決定 13)。接続先が無ければ何もしない。
        docker_context.reapply()


def _choose_context(cli_context: Optional[str] = None) -> docker_context.ContextChoice:
    """カレントプロジェクトの ``project.local.yml`` を読み、context を 1 つに決める。

    docker を呼ばない。CLI > env ``DEVBASE_DOCKER_CONTEXT`` > ファイル > 未指定 (PLAN52)。
    """
    settings = load_project_local_config(Path.cwd()).docker
    return docker_context.choose_context(settings, cli_context=cli_context)


def _apply_context(context: Optional[str] = None) -> None:
    """context を 1 つに決めて環境へ反映する。docker を呼ばない (``_choose_context`` + apply)。

    ``up`` / ``scale`` 以外の lifecycle コマンドが共通で通る入口。
    """
    docker_context.apply(_choose_context(context))


def _resolve_docker_target(cli_context: Optional[str] = None) -> docker_context.DockerTarget:
    """``up`` / ``scale`` 用: 接続先を確定し、環境へ反映し、リモート扱いなら gid も決める。

    順序は確定 → 反映 → gid。確定の問い合わせ (``docker context show``) は
    ``DOCKER_CONTEXT`` を外した環境で行うので、反映の後に呼んでも判定は変わらないが、
    設計どおり反映より前に置く。gid の取得はリモートの daemon に届く最初の呼び出しに
    なるため、存在しない context はここで docker のメッセージと共に止まる。
    """
    settings = load_project_local_config(Path.cwd()).docker
    choice = docker_context.choose_context(settings, cli_context=cli_context)
    target = docker_context.resolve_target(choice, settings)
    if target.context is None:
        return target
    logger.info("docker context: %s (%s, %s)", target.context, _SOURCE_LABELS[target.source],
                "リモート扱い" if target.remote else "現在の context と同じ")
    docker_context.apply(target)
    if target.remote:
        root = _devbase_root()
        cache_dir = (root / '.cache') if root else Path('.cache')
        gid = docker_context.ensure_remote_gid(target, cache_dir=cache_dir)
        target = docker_context.DockerTarget(
            target.context, target.source, True, target.home, gid)
        docker_context.apply(target)
    return target


def _remote_generate_kwargs(target: docker_context.DockerTarget) -> dict:
    """リモート扱いのときだけ構成生成へ渡す引数。ローカル扱いでは空 (従来の呼び出しの形)。"""
    if not target.remote:
        return {}
    return {'docker_home': target.home, 'remote': True}


_SOURCE_LABELS = {
    'cli': '--context',
    'env': 'DEVBASE_DOCKER_CONTEXT',
    'file': 'project.local.yml',
    'default': '既定',
}


def _generate_compose_for(scale: int, secrets, dev_environment=None,
                          docker_home: Optional[str] = None,
                          remote: bool = False,
                          host_gateway_environment=None) -> Path:
    """機密の内訳と devbase 由来の環境変数を渡してスケール構成を生成する。

    ``dev_environment`` は ``project.yml`` から作った clone プラン等
    (:func:`devbase.project.runtime.container_env`)。dev サービスへ載せることで、
    entrypoint がコンテナ内で複数リポジトリを clone できる。

    ``docker_home`` / ``remote`` はリモート扱いのときの bind mount の書き換えと警告
    (PLAN52)。ローカル扱いでは両方とも既定値のまま渡す。

    ``host_gateway_environment`` はコンテナからホストの loopback へ届かせるときに
    上書きする環境変数 (#295。:func:`_host_gateway_kwargs`)。
    """
    return generate_scaled_compose(
        scale,
        secret_env_names=secrets.names,
        global_env_names=secrets.global_names,
        project_env_names=secrets.project_names,
        dev_environment=dev_environment,
        docker_home=docker_home,
        remote=remote,
        host_gateway_environment=host_gateway_environment,
    )


def _build_scaled_override(scale: int, config, project_name: str,
                           target: docker_context.DockerTarget) -> Path:
    """スケール構成 (override compose) を生成して返す。

    デプロイ (``_run_deploy_pipeline``) とスケール (``cmd_scale``) が共有する
    「機密の復号 → dev 環境変数 (``BAO_ADDR`` 含む) の合成 → 構成生成」という
    同じ 3 手をまとめる。bao 環境やリモート引数の追加は片方だけを直すと食い違う
    ため、1 箇所へ寄せる。
    """
    secrets = _inject_secrets(required=True)
    bao_environment = _bao_environment()
    dev_environment = {**project_runtime.container_env(config, project_name),
                       **bao_environment}
    return _generate_compose_for(
        scale, secrets, dev_environment=dev_environment,
        **_remote_generate_kwargs(target),
        **_host_gateway_kwargs(bao_environment, target))


@contextmanager
def _previous_scale_compose():
    """生成前の override compose を退避し、``down`` へ渡すパスとして貸し出す。

    起動時の構成生成 (= 機密の復号) は既存コンテナの停止より**前**に済ませたい。
    停止してから復号に失敗すると、起動できないだけでなく稼働中の開発環境まで
    止まったままになるため。一方で
    :func:`~devbase.volume.compose.generate_scaled_compose` は
    ``.docker-compose.scale.yml`` を上書きするので、停止には**旧**構成が要る。
    新構成で停止すると、スケールを縮める起動で新構成に無いインスタンスが
    取り残されるため。

    退避が無い (初回起動) 場合は ``None`` を返し、呼び出し側は素の
    ``docker compose down`` へ委ねる。ブロック内で例外が起きたときは旧構成を
    書き戻す。生成が途中で失敗しても ``down`` / ``ps`` が参照する構成を壊さない
    ため。
    """
    original = _SCALE_COMPOSE_FILE.read_bytes() if _SCALE_COMPOSE_FILE.exists() else None
    if original is None:
        yield None
        return

    backup = Path(f'{_SCALE_COMPOSE_FILE}.prev')
    backup.write_bytes(original)
    try:
        yield backup
    except BaseException:
        _SCALE_COMPOSE_FILE.write_bytes(original)
        raise
    finally:
        backup.unlink(missing_ok=True)


def _prepare_compose(context: Optional[str]) -> None:
    """Compose の接続先を反映してから機密を任意注入する。"""
    _apply_context(context)
    _inject_secrets(required=False)


def _compose_base_args(compose_file: Optional[Path]) -> list[str]:
    """指定された override を付与した Compose のベース引数を返す。"""
    cmd = ['docker', 'compose']
    if compose_file is not None:
        cmd.extend(['-f', str(compose_file)])
    return cmd


def _compose_run(subcommand: str, *extra_args: str,
                 context: Optional[str] = None) -> int:
    """docker compose コマンドを実行する共通関数"""
    _prepare_compose(context)
    compose_file = _SCALE_COMPOSE_FILE if _SCALE_COMPOSE_FILE.exists() else None
    cmd = _compose_base_args(compose_file)
    cmd.append(subcommand)
    cmd.extend(extra_args)
    # 表示するサービスの集合を利用者の COMPOSE_PROFILES に左右させない (PLAN58 決定 7)
    return subprocess.run(cmd, env=compose_env()).returncode


def _compose_lines(compose_file: Path, args: list[str], environ=None) -> list[str]:
    """``docker compose -f <compose_file> <args>`` の標準出力を行の一覧で返す。

    有効なプロファイルは ``args`` の ``--profile`` だけで決まる (PLAN58 決定 7)。
    失敗は :class:`DevbaseError` にする。扱い (止める / 項目を出さない) は呼び出し側が決める。
    """
    cmd = [*_compose_base_args(compose_file), *args]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False,
                            env=compose_env(environ))
    if result.returncode != 0:
        raise DevbaseError(
            f"docker compose {' '.join(args)} failed: {(result.stderr or '').strip()}")
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def default_services(compose_file: Path, environ=None) -> list[str]:
    """``profiles`` を持たない既定のサービス名を返す (PLAN58 決定 1)。

    ``devbase up`` の起動はこの一覧を明示して渡す。プロファイルが何らかの形で有効に
    なっても、一覧に無いサービスは起動しない (決定 7)。
    """
    return _compose_lines(compose_file, ['config', '--services'], environ)


def profile_services(compose_file: Path, environ=None) -> dict[str, list[str]]:
    """プロファイル名 → そのプロファイルに属するサービス名 の対応を返す (PLAN58 決定 1)。

    生成物を自分で読まず Compose に解決させる。``profiles: ["${X:-test}"]`` のような
    変数の式は Compose が展開する。``config --format json`` は有効でないプロファイルの
    サービスを含まないため、プロファイルごとに ``--services`` を問い合わせて既定の
    サービスを差し引く。デーモンへの接続は要らない。
    """
    names = _compose_lines(compose_file, ['config', '--profiles'], environ)
    if not names:
        return {}
    defaults = set(default_services(compose_file, environ))
    return {
        name: [service for service in _compose_lines(
            compose_file, ['--profile', name, 'config', '--services'], environ)
            if service not in defaults]
        for name in names
    }


def _hook_vars(config=None, active_profiles=()) -> dict:
    """フックへ渡す環境変数。``config`` が無くても有効なプロファイルは伝える。"""
    if config is None:
        return project_runtime.active_profiles_env(active_profiles)
    return project_runtime.hook_env(config, active_profiles=active_profiles)


def _run_deploy_script_for_instances(deploy_script: Path, indices,
                                     config=None, active_profiles=()) -> bool:
    """デプロイスクリプトをスケールされた各インスタンスに対して実行する。

    ``config`` (``project.yml``) を渡すと、clone 先やリポジトリ URL をフックへ
    環境変数で伝える (:func:`devbase.project.runtime.hook_env`)。``active_profiles``
    は加工せずに渡す (PLAN58 決定 3)。

    失敗したインスタンスがあっても残りは実行し、全インスタンスで成功したかを返す。
    ``cmd_up`` / ``cmd_scale`` は戻り値を使わず警告だけにとどめ、``profile up`` は
    終了コードへ反映する。
    """
    hook_vars = _hook_vars(config, active_profiles)
    ok = True
    for i in indices:
        logger.info("[Bonus] Running deploy script for instance %d...", i)
        env = {**os.environ, **hook_vars, 'DEVBASE_INSTANCE_INDEX': str(i)}
        try:
            subprocess.run(['bash', str(deploy_script)], check=True, env=env)
            logger.info("Deploy script completed for instance %d", i)
        except subprocess.CalledProcessError as e:
            logger.warning("Deploy script failed for instance %d (exit code %d)", i, e.returncode)
            ok = False
    return ok


def _run_pre_up_hook(config=None) -> bool:
    """`./pre-up` フックがあればコンテナ起動前に実行する。

    ビルドコンテキスト用のリポジトリ clone など、`docker compose up` より前に
    完了しておく必要のある準備処理をプロジェクト側で記述するためのフック。

    ``config`` (``project.yml``) を渡すと、clone 先やリポジトリ URL をフックへ
    環境変数で伝える (:func:`devbase.project.runtime.hook_env`)。フックは以前
    ``source ./env`` で ``GIT_REPO`` / ``WORK_DIR`` を読んでいたが、これらは
    ``project.yml`` へ移ったため devbase 側から明示的に渡す。

    Returns:
        True: フックが存在しなかった、または成功した
        False: フックが失敗した（呼び出し側で `cmd_up` を中断する）
    """
    pre_up_script = Path('./pre-up')
    if not (pre_up_script.exists() and pre_up_script.is_file()):
        return True

    logger.info("Running pre-up hook: %s", pre_up_script)
    hook_vars = _hook_vars(config)
    try:
        subprocess.run(['bash', str(pre_up_script)], check=True,
                       env={**os.environ, **hook_vars})
        return True
    except subprocess.CalledProcessError as e:
        logger.error("pre-up hook failed (exit code %d)", e.returncode)
        return False


# ---------------------------------------------------------------------------
# ディスパッチャ
# ---------------------------------------------------------------------------

def _projects_dir() -> Optional[Path]:
    """$DEVBASE_ROOT/projects を返す。DEVBASE_ROOT 未設定なら None。"""
    root = os.environ.get('DEVBASE_ROOT')
    if not root:
        return None
    return Path(root) / 'projects'


# 候補一覧に表示するプロジェクト数の上限。多数プロジェクト環境で iterdir 全件を
# 出力すると 1 行が極端に長くなるため、先頭 N 件 + 「... 他 M 件」で truncate する。
_MAX_PROJECT_CANDIDATES = 20


def _report_unknown_project(name: str, projects_dir: Path) -> None:
    """存在しない project name に対するエラーと候補一覧を出力する。

    候補が多数の場合は先頭 ``_MAX_PROJECT_CANDIDATES`` 件のみ表示し、残りは
    「... 他 M 件」と省略する。
    """
    logger.error("プロジェクト '%s' が見つかりません (%s 配下に存在しません)。",
                 name, projects_dir)
    try:
        candidates = sorted(
            p.name for p in projects_dir.iterdir()
            if names.counts_as_project(p.name)
            and (p.is_dir() or p.is_symlink())
        )
    except OSError:
        candidates = []
    if candidates:
        total = len(candidates)
        shown = candidates[:_MAX_PROJECT_CANDIDATES]
        listing = ', '.join(shown)
        if total > _MAX_PROJECT_CANDIDATES:
            listing += f', ... 他 {total - _MAX_PROJECT_CANDIDATES} 件'
        logger.error("利用可能なプロジェクト: %s", listing)


def _parse_env_assignment(raw_line: str) -> Optional[tuple[str, str]]:
    """env ファイルの 1 行を ``(key, raw_value)`` にパースする。

    パース規則 (wrapper の env_var_keys とも揃える): 行頭空白除去 → 先頭 ``#`` は
    コメント → ``export`` 接頭辞除去 → ``=`` の左辺をキーとして採用。
    コメント / 空行 / 代入でない行 / キーが空の行は None。
    """
    line = raw_line.strip()
    if not line or line.startswith('#'):
        return None
    if line.startswith('export '):
        line = line[len('export '):].lstrip()
    if '=' not in line:
        return None
    key, value = line.split('=', 1)
    key = key.strip()
    return (key, value) if key else None


def _env_var_keys(env_file: Path) -> set:
    """env ファイルが定義する変数キー名の集合を返す (値は読まない)。

    project 切替時に「呼び出し元プロジェクト固有の env キー」を unset するために
    使う。パース前提は :func:`_load_project_env` と同一 (:func:`_parse_env_assignment`
    を共有)。
    """
    if not env_file.is_file():
        return set()
    try:
        lines = env_file.read_text().splitlines()
    except OSError:
        return set()
    return {
        assignment[0]
        for assignment in map(_parse_env_assignment, lines)
        if assignment
    }


# env 値中の変数参照を shell `source ./env` 相当に展開する。
# - `$VAR` / `${VAR}` を environ から展開 (未定義は空文字 = shell source 準拠)
# - `\$` はリテラル `$` にデエスケープ (shell の `\$` と同じ。EnvFile が `$` を
#   保護するため書く `\$` 付き値を壊さない)
# - `$(...)` 等 変数名にならない `$` は素通し (コマンド置換は非対応のまま)
_ENV_VAR_REF = re.compile(r'\\\$|\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)')


def _expand_env_vars(value: str, environ) -> str:
    def _repl(m):
        if m.group(0) == '\\$':
            return '$'
        name = m.group(1) or m.group(2)
        return environ.get(name, '')
    return _ENV_VAR_REF.sub(_repl, value)


def _load_project_env(env_file: Path) -> None:
    """プロジェクトの ``env`` ファイルを os.environ へ反映する (wrapper 同等)。

    wrapper (bin/devbase) は cd 後に ``source ./env`` で env を読み込むため、
    Python フォールバック経路でも同じ KEY=VALUE を ``os.environ`` に載せて
    変数欠落 (例: project 固有の ``ENABLE_SSH``) を防ぐ。

    env は環境変数定義のみを想定したファイル (bin/devbase 冒頭コメント参照) の
    ため、ここでは ``export`` 接頭辞付き / 無しの単純な ``KEY=VALUE`` 行のみを
    解釈する。``#`` コメント・空行は無視し、値の前後のクォートは除去する。

    変数参照 (``$VAR`` / ``${VAR}``) は shell ``source ./env`` (wrapper 経路) と
    同様に展開する。``FOO=$BAR/baz`` のように同一ファイル内で先に定義した変数を
    参照する書き方を wrapper 経路と揃えるため (行は file 順に ``os.environ`` へ
    載せるので、参照時には先行行の値が解決済み)。単一引用符 ``'...'`` の値は
    shell 同様リテラル扱いで展開しない。

    .. note:: shell ``source`` との仕様乖離について

       本パーサは完全な POSIX shell パーサではなく、変数展開はサポートするが
       以下のケースでは shell ``source ./env`` と挙動が乖離する。env は単純な
       ``KEY=VALUE`` 定義に限定する運用前提のため、これらは意図的な制約として
       受容する (仕様統一ではなく制約の明示)::

         FOO=$(cmd)      # shell: コマンド置換 → 本実装: リテラル "$(cmd)"
                         #        (_expand_env_vars は $(...) を変数とみなさず素通し)
         FOO=a"b"c       # shell: クォート除去で "abc" → 本実装: 行頭/行末以外の
                         #        クォートは除去せず "a\"b\"c"
         FOO=bar # x     # shell: インラインコメント有効 (値は "bar") →
                         #        本実装: 行頭 # のみコメント扱いのため値は "bar # x"

       いずれも wrapper を経ない直接起動 (例:
       ``python -m devbase.cli project up <name>`` / TUI ``list``) 経路で用いる。
       通常の wrapper 経路では shell が env を解釈する。
    """
    if not env_file.is_file():
        return
    try:
        lines = env_file.read_text().splitlines()
    except OSError as e:
        logger.warning("env ファイルを読み込めませんでした (%s): %s", env_file, e)
        return
    for assignment in map(_parse_env_assignment, lines):
        if not assignment:
            continue
        key, value = assignment
        value = value.strip()
        single_quoted = False
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            single_quoted = value[0] == "'"
            value = value[1:-1]
        # shell `source ./env` 相当の変数展開 ($VAR / ${VAR}) を行う。同一ファイル内で
        # 先に定義した変数を参照する書き方 (`FOO=$BAR/baz`) を wrapper 経路と揃える
        # ため (行順に os.environ へ載せるため参照時には解決済み)。
        # 単一引用符はリテラル ($BAR を展開しない) という shell 規則に合わせ、
        # `'...'` の場合のみ展開しない。展開は _expand_env_vars に委ね、`$VAR` /
        # `${VAR}` のみ展開し (未定義は空文字 = shell source 準拠)、`\$` はリテラル
        # `$` にデエスケープする (shell の `\$` と同じ。EnvFile が `$` を保護する
        # ため書く `\$` 付き値を壊さない)。`$(...)` 等 変数名にならない `$` は素通し
        # するため、コマンド置換は従来どおりリテラルのまま残る。
        if not single_quoted:
            value = _expand_env_vars(value, os.environ)
        os.environ[key] = value


def _unset_caller_only_env_keys(caller_keys: set, target_dir: Path) -> None:
    """呼び出し元 env にしか無いキーを os.environ から unset する。

    別プロジェクトから `project up other` を直接起動した場合、呼び出し元 env に
    しか無いキー (例: DEV_SERVICE_NAME) が os.environ に残留し対象へ誤って
    引き継がれる。対象 (``target_dir`` = 現 CWD) の env を読み、呼び出し元にしか
    無いキーを unset してクリーンにする
    (codex 指摘 / wrapper の _CALLER_ENV_KEYS と同等のフォールバック)。

    Args:
        caller_keys: chdir 前に記録した呼び出し元 env のキー集合。
        target_dir:  切替先プロジェクトのディレクトリ (既に chdir 済みの CWD)。
    """
    target_env_keys = _env_var_keys(target_dir / 'env')
    for key in caller_keys - target_env_keys:
        os.environ.pop(key, None)


def _resolve_project_name(project_name: str) -> bool:
    """project name を $DEVBASE_ROOT/projects/<name> へ解決し chdir する。

    通常は wrapper (bin/devbase) が起動前に cd 済みのため、ここは

      - `python -m devbase.cli project up <name>` の直接起動
      - wrapper を経ない経路 (`_ensure_env_files` 等)

    に対する防御的フォールバックとして働く。wrapper が既に対象ディレクトリへ
    cd 済みなら chdir は no-op になる (同一パス判定)。

    chdir 後は wrapper の ``source ./env`` と同等に project の ``env`` を
    ``os.environ`` へ反映し、wrapper を経ない直接起動でも環境変数が欠落しない
    ようにする (gemini round2 minor 指摘対応)。

    Returns:
        True:  解決成功 (または既に対象ディレクトリにいる)
        False: DEVBASE_ROOT 未設定 / 名前の形に合わない / 対象が存在しない
               (呼び出し側で return 1)
    """
    # `project_name` は projects/ へそのまま連結する。`..` や `/` を通すと projects/ の
    # 外のディレクトリへ chdir してそこの env を読むため、連結の前に名前の形で弾く
    # (PLAN61 / #146)。wrapper (bin/devbase の maybe_cd_project) も同じ規則で弾く。
    if not names.is_single_segment_name(project_name):
        logger.error(
            "プロジェクト名に使えない形です: '%s'（%s）",
            project_name, names.NAME_FORM_HINT)
        return False

    projects_dir = _projects_dir()
    if projects_dir is None:
        logger.error("DEVBASE_ROOT が未設定のため project name '%s' を解決できません。",
                     project_name)
        return False

    target = projects_dir / project_name
    if not target.is_dir():
        _report_unknown_project(project_name, projects_dir)
        return False

    try:
        already_there = target.resolve() == Path.cwd().resolve()
    except OSError:
        already_there = False

    # chdir 前に呼び出し元 (現 CWD) の env が定義するキーを記録しておく。
    # 別プロジェクトから `project up other` を直接起動した場合、呼び出し元 env に
    # しか無いキーを chdir 後に unset するために使う (詳細は
    # :func:`_unset_caller_only_env_keys`)。
    # already_there (= 既に対象ディレクトリ。通常 wrapper 経由) の場合は呼び出し元
    # ＝対象であり、wrapper 側で既にクリーン化済みのため何もしない。
    if not already_there:
        caller_env_keys = _env_var_keys(Path('env'))
        os.chdir(target)
        # ``PWD`` も併せて切り替える。機密の解決 (
        # :func:`devbase.env.runtime.current_project_name`) は wrapper の cd を前提に
        # ``os.environ['PWD']`` を先に見るため、os.chdir だけだと切替前の PWD が残り、
        # 切替先ではなく呼び出し元プロジェクトの機密を読んでしまう
        # (TUI の ``env_delegate.run_in_project`` が PWD を差し替えているのと同じ理由)。
        os.environ['PWD'] = str(target)
        _unset_caller_only_env_keys(caller_env_keys, target)

    # wrapper の `source ./env` と同等に project env を os.environ へ反映する。
    # wrapper 経由なら既に同じ値が載っているため冪等。
    _load_project_env(Path('env'))

    # COMPOSE_PROJECT_NAME を name で上書き (wrapper が設定済みでも冪等)。
    # env 由来の COMPOSE_PROJECT_NAME より name 指定を優先するため env 反映後に行う。
    os.environ['COMPOSE_PROJECT_NAME'] = project_name
    return True


def _enter_project(project_name: str) -> bool:
    """対象プロジェクトへ切り替え、その env と機密を載せる。解決できなければ False。

    CWD と ``os.environ`` を書き換える。元へ戻すのは呼び出し側の責務 (CLI はプロセスの
    終了で、TUI は ``tui.dispatch._preserve_cwd_env`` で戻す)。
    """
    # cli.main() は dispatch の前に**現在地**の機密を注入している。切替先の
    # env を読む**前**に切替元の機密を落とす (PLAN52)。後に落とすと、
    # clear_injected が「注入前の値」へ戻す動きで、切替先の env が載せた
    # 同名キー (DEVBASE_DOCKER_CONTEXT など) まで消してしまう。
    from devbase.env import runtime as _runtime
    _runtime.clear_injected()
    if not _resolve_project_name(project_name):
        return False
    # 切替先の機密で作り直してから context を解決する。
    _inject_secrets(required=False)
    return True


def project_profile_names(project_name: str) -> list[str]:
    """プロジェクトのプロファイル名。生成物が無い・解決に失敗したときは空 (PLAN58 決定 8)。

    別ディレクトリから開いた一覧 (TUI) から呼ばれるため、CLI と同じく対象プロジェクトへ
    切り替えて env と機密を載せてから Compose に解決させる。生成物が対象の env にだけある
    変数を参照していても解決できるようにするため。CWD と ``os.environ`` は戻さないので、
    呼び出し側が復元の範囲を張る。失敗を「持たない」とするのは、操作メニューを出すこと
    自体を止めないため。
    """
    from devbase.env import runtime as _runtime

    docker_context.reset()
    try:
        if not _enter_project(project_name) or not _SCALE_COMPOSE_FILE.is_file():
            return []
        return list(profile_services(_SCALE_COMPOSE_FILE))
    except (DevbaseError, OSError) as e:
        logger.debug("プロファイルを解決できません (%s): %s", project_name, e)
        return []
    finally:
        docker_context.reset()
        _runtime.release_store()


def project_open_candidates(project_name: str):
    """TUI の「エディタを開く」が選ばせる候補。動いている dev コンテナと既定の番号。

    戻り値: ``(running, default_index)``。``running`` は :func:`running_dev_instances` の
    ``(番号, コンテナ名)`` の列、``default_index`` は切り替え先の env で読んだ
    ``DEVBASE_OPEN_INDEX`` (無ければ 1)。名前を解決できない・状態を取得できないときは
    ``None`` で、呼び出し側は選ばせずに ``cmd_open`` へ任せる (エラーの出し方は ``cmd_open``
    が持つ)。

    :func:`project_profile_names` と同じく対象プロジェクトへ切り替えて env と機密を載せ、
    ``cmd_open`` と同じ接続先 (``project.local.yml`` / ``DEVBASE_DOCKER_CONTEXT``) へ問い合わせる。
    CWD と ``os.environ`` は戻さないので、呼び出し側が復元の範囲を張る。
    """
    from devbase.env import runtime as _runtime

    docker_context.reset()
    try:
        if not _enter_project(project_name):
            return None
        docker_context.apply(_choose_context(None))
        running = running_dev_instances(project_name, get_dev_service_name())
        if running is None:
            return None
        return running, _open_index_from_env()
    except (DevbaseError, OSError) as e:
        logger.debug("開く先の候補を解決できません (%s): %s", project_name, e)
        return None
    finally:
        docker_context.reset()
        _runtime.release_store()


def _dispatch_lifecycle(args) -> int:
    """`project` / `container` 共有のサブコマンドディスパッチャ。

    `project <sub> [name]` の `name` を解決して project_name へ畳み込む。
    `container` 経路には `name` 属性が無いため従来通り None になる。

    name 指定時は handler 呼び出し前に一括で `$DEVBASE_ROOT/projects/<name>` へ
    chdir する (PLAN06 方針 A の Python 側フォールバック)。chdir を各 handler に
    散らさずここで実施するのは、`cmd_down()` / `cmd_login()` / `cmd_logs()` 等が
    project_name 引数を取らず、per-handler 実装では down/login/logs で名前解決が
    効かなくなるため。build は name positional を持たないため、この Python
    フォールバックの対象外である。compose ビルドは wrapper の shell 実装で CWD
    実行され、`<image>` 指定の単体ビルドは CWD に依存しない (PLAN49)。
    """
    subcmd = getattr(args, 'subcommand', None)
    project_name = getattr(args, 'name', None) or getattr(args, 'project_name', None)
    context = getattr(args, 'context', None)

    # 接続先の控えは lifecycle 操作の単位で生きる (PLAN52 決定 13)。TUI は 1 プロセスで
    # 操作を続けるため、開始時にも捨てて前の操作の接続先を持ち越さない。
    docker_context.reset()
    try:
        # name 指定時はディレクトリを解決して chdir する。解決失敗 (DEVBASE_ROOT 未設定
        # / 存在しない name) は候補提示の上でエラー終了する。
        if project_name and not _enter_project(project_name):
            return 1

        # `--context` は指定されたときだけ渡す。各 handler の既定は None なので結果は
        # 同じで、指定が無い経路は従来と同じ呼び出しの形を保つ。
        ctx = {'context': context} if context is not None else {}
        handlers = {
            'up':    lambda: cmd_up(project_name=project_name,
                                    scale=getattr(args, 'scale', None),
                                    open_editor=getattr(args, 'open_editor', None),
                                    open_index=getattr(args, 'open_index', None),
                                    **ctx),
            'down':  lambda: cmd_down(**ctx),
            'login': lambda: cmd_login(index=getattr(args, 'index', '1'), **ctx),
            'ps':    lambda: cmd_ps(all_containers=getattr(args, 'all', False), **ctx),
            'logs':  lambda: cmd_logs(follow=getattr(args, 'follow', False),
                                      tail=getattr(args, 'tail', None), **ctx),
            'scale': lambda: cmd_scale(new_scale=getattr(args, 'new_scale', None),
                                       project_name=project_name, **ctx),
            'build': lambda: cmd_build(image=getattr(args, 'image', None),
                                       no_cache=getattr(args, 'no_cache', False),
                                       expires=getattr(args, 'expires', None), **ctx),
            'rebuild': lambda: cmd_rebuild(**ctx),
            'profile': lambda: _dispatch_profile(args, ctx),
            'open':  lambda: cmd_open(project_name=project_name,
                                      open_index=getattr(args, 'open_index', None),
                                      **ctx),
            'post-start': lambda: cmd_post_start(project_name=project_name, **ctx),
        }

        handler = handlers.get(subcmd)
        if handler:
            return handler()

        logger.error("サブコマンドを指定してください: %s", ', '.join(handlers))
        return 1
    finally:
        docker_context.reset()
        # 持ち回った SecretStore の寿命はライフサイクル操作 1 回 (PLAN55 決定 2)。
        # 入口ではなく出口で捨てるのは、CLI では dispatch 前の注入 (cli._load_secret_env)
        # が作ったものをこの操作の中で使い回すため。
        from devbase.env import runtime as _runtime
        _runtime.release_store()


def _dispatch_profile(args, ctx: dict) -> int:
    """`profile {up,down,list}` を振り分ける (PLAN58 決定 6)。"""
    operation = getattr(args, 'profile_subcommand', None)
    if operation == 'up':
        return cmd_profile_up(args.profile, **ctx)
    if operation == 'down':
        return cmd_profile_down(args.profile, **ctx)
    if operation == 'list':
        return cmd_profile_list(**ctx)
    logger.error("profile の操作を指定してください: up, down, list")
    return 1


def cmd_project(args) -> int:
    """`devbase project <sub> [name]` ディスパッチャ (推奨エントリ)。"""
    return _dispatch_lifecycle(args)


def cmd_container(args) -> int:
    """`devbase container <sub>` ディスパッチャ。

    非推奨: `devbase project` に移行してください (移行期間後に削除予定)。
    挙動は `cmd_project` と同一で、警告のみ追加する。
    """
    logger.warning(
        "`devbase container` は非推奨です。`devbase project` を使用してください "
        "(将来のリリースで削除されます)。"
    )
    return _dispatch_lifecycle(args)


# ---------------------------------------------------------------------------
# cmd_up  (deploy.py の cmd_deploy を移植)
# ---------------------------------------------------------------------------

_SNAPSHOT_MIN_INTERVAL_MINUTES_DEFAULT = 60


def _snapshot_min_interval_minutes() -> int:
    """自動スナップショットをスキップする最小間隔 (分)。

    直近のスナップショット取得からこの分数未満なら ``_auto_snapshot`` はスキップする。
    DEVBASE_SNAPSHOT_MIN_INTERVAL_MINUTES で上書き可能 (0 で無効化＝毎回取得)。
    値が不正な場合は既定値にフォールバックする。
    """
    return _env_non_negative_int(
        'DEVBASE_SNAPSHOT_MIN_INTERVAL_MINUTES',
        _SNAPSHOT_MIN_INTERVAL_MINUTES_DEFAULT,
    )


def _should_skip_by_interval(
    label: str, min_interval: int, last: Optional[datetime],
) -> bool:
    """系列の直近の取得から最小間隔内なら、理由を記録してスキップする。"""
    from datetime import datetime, timedelta, timezone

    if min_interval > 0 and last is not None:
        # 経過時間が負 (last が未来) の場合はスキップしない。システム時計の
        # ズレや他環境からのリストアで last が未来になると delta が負になり、
        # 常に閾値未満と判定されて無期限にスキップされてしまうため、
        # timedelta(0) <= delta の下限ガードを設ける。
        delta = datetime.now(timezone.utc) - last
        if timedelta(0) <= delta < timedelta(minutes=min_interval):
            logger.info(
                "[0/6] %s の直近のスナップショット (%s) から%d分以内のためスキップします",
                label, last.astimezone().strftime('%Y-%m-%d %H:%M:%S'), min_interval,
            )
            return True
    return False


def _auto_snapshot(remote: bool = False) -> None:
    """デプロイ前の自動スナップショット (系列ごとの差分世代数ベース世代管理。PLAN68)。

    失敗してもデプロイは続行する (warning のみ)。DEVBASE_ROOT 未設定なら no-op。
    リモート扱い (PLAN52 決定 12) では作らない。控えたいボリュームがリモートにあり、
    手元のディレクトリを bind mount する仕組みではリモートの空ディレクトリへ書いて
    しまうため。
    """
    if remote:
        logger.warning(
            "[0/6] リモートの docker context ではスナップショットを扱えないため、"
            "自動スナップショットを飛ばします")
        return
    devbase_root = os.environ.get('DEVBASE_ROOT')
    if not devbase_root:
        return
    try:
        from devbase.snapshot.manager import SnapshotManager
        mgr = SnapshotManager(Path(devbase_root))
        # 最小間隔・積み先はどちらも系列 (起動するグループのボリュームの組) の
        # 単位で判定する (PLAN68 決定 2・4)
        label = mgr.series_label(mgr.volumes)
        min_interval = _snapshot_min_interval_minutes()
        last = mgr.last_snapshot_time(mgr.volumes)
        if _should_skip_by_interval(label, min_interval, last):
            return
        target = mgr.auto_snapshot_target()
        if target is None:
            logger.info("[0/6] 新しいスナップショット世代を作成中 (%s)...", label)
            mgr.create()
        else:
            logger.info("[0/6] スナップショットを差分更新中: %s (%s)", target, label)
            mgr.create(name=target, full=False)
        mgr.rotate()
    except Exception as e:
        logger.warning("スナップショットの自動作成に失敗しましたがデプロイは続行します: %s", e)


def _open_index_from_env() -> int:
    """env ``DEVBASE_OPEN_INDEX`` が指す番号。未設定・空・数でなければ既定の 1。

    ``up`` の [6/6] と ``devbase open`` が CLI 引数を省いたときに共有する。範囲の検査は
    持たない (呼び出し側で扱いが違うため)。
    """
    raw = os.environ.get('DEVBASE_OPEN_INDEX')
    try:
        return int(raw) if raw else 1
    except ValueError:
        return 1


def _resolve_open_index(open_index: Optional[int], scale: int) -> int:
    """開く dev インスタンス番号を解決する (CLI 引数 → env ``DEVBASE_OPEN_INDEX`` → 既定 1)。

    ``1..scale`` の範囲外 (0・負数・``scale`` 超過) は存在しないコンテナを指し原因不明な
    起動失敗を招くため、警告を出して 1 へフォールバックする。:func:`_maybe_open_editor`
    で env フォールバック・範囲チェックを共有する。
    """
    if open_index is None:
        open_index = _open_index_from_env()
    if not (1 <= open_index <= scale):
        logger.warning(
            "open index %d is out of range (1..%d); falling back to 1",
            open_index, scale,
        )
        open_index = 1
    return open_index


def _openbao_store():
    """backend が ``openbao`` なら注入と同じ ``SecretStore`` を、そうでなければ ``None`` を返す。

    ``runtime.store_for`` は ``up`` の注入が作ったものを返す (PLAN55)。ここで読み直すと
    サーバへの往復が増えるため、同じインスタンスを使う。設定を読めないときは ``None``
    (注入の側が既にその誤りで止めている)。
    """
    from devbase.env import runtime as _runtime
    from devbase.env.secret_store import SecretStoreError

    root = _devbase_root()
    if root is None:
        return None
    store = _runtime.store_for(root)
    try:
        return store if store.backend_name == 'openbao' else None
    except SecretStoreError:
        return None


def _bao_environment() -> dict:
    """dev サービスへ足す ``BAO_ADDR`` (PLAN54)。backend が ``openbao`` でなければ空。

    接続先は機密ではないので compose の ``environment`` にリテラルで書く。token は
    ここに載せない (``docker inspect`` に残る)。``~/.vault-token`` は起動後に
    :func:`_push_bao_token` が書く。
    """
    store = _openbao_store()
    if store is None:
        return {}
    return {'BAO_ADDR': store.config.openbao.url}


def container_bao_address(url: Optional[str], *, remote: bool) -> Optional[str]:
    """コンテナから見た接続先 (#295)。置き換えないときは ``None``。

    ``openbao.url`` が ``http`` でホストが loopback、かつ docker の接続先がローカル扱いの
    ときだけ、ホストを :data:`~devbase.volume.compose.HOST_GATEWAY_NAME` に置き換える。コンテナの中の
    ``127.0.0.1`` はコンテナ自身を指し、ホストのサーバへ届かないため。スキームと
    ポートは保つ。

    置き換えないもの:

    - リモート扱い: loopback はホストの端末を指し、コンテナのある端末からは届かない
    - ``https``: 証明書の名前が置き換えた名前と合わず、TLS の検証で落ちる
    """
    from urllib.parse import urlsplit, urlunsplit

    from devbase.env.backend_config import _LOOPBACK_HOSTS

    if not url or remote:
        return None
    parts = urlsplit(url)
    if parts.scheme != 'http' or parts.hostname not in _LOOPBACK_HOSTS:
        return None
    netloc = HOST_GATEWAY_NAME
    if parts.port is not None:
        netloc = f'{netloc}:{parts.port}'
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def _host_gateway_kwargs(bao_environment: dict,
                         target: docker_context.DockerTarget) -> dict:
    """コンテナから見た接続先を置き換えるときだけ構成生成へ渡す引数 (#295)。

    置き換えないときは空 (従来の呼び出しの形)。``BAO_ADDR`` を ``dev_environment``
    で直に書き換えず別に渡すのは、dev サービスが ``network_mode: host`` のとき
    (loopback がそのまま届き、``extra_hosts`` も使えない) に生成の側が元の値を残せる
    ようにするため。
    """
    address = container_bao_address(bao_environment.get('BAO_ADDR'), remote=target.remote)
    if address is None:
        return {}
    return {'host_gateway_environment': {'BAO_ADDR': address}}


def _target_indices(indices, scale: int, start: int = 1) -> list[int]:
    """個々の処理が対象にする番号。``indices`` が無ければ ``start`` から ``scale`` まで。"""
    return list(indices) if indices is not None else list(range(start, scale + 1))


def _push_bao_token(project_name: str, scale: int, dev_service_name: str,
                    compose_file=None, start: int = 1, *, indices=None) -> None:
    """各 dev コンテナの ``~/.vault-token`` へ token を書く (PLAN54)。

    ``indices`` を渡すとその番号のコンテナにだけ書く (起動の後の処理の対象。#224・#371)。
    渡さなければ ``start`` から ``scale`` まで。

    backend が ``openbao`` でなければ何もしない。token が取れない・書けないときは
    警告にとどめる (起動は済んでおり、``devbase env token`` でやり直せる)。
    """
    from devbase.editor import opener
    from devbase.env import container_token
    from devbase.env.secret_store import SecretRef

    store = _openbao_store()
    if store is None:
        return
    try:
        token = store.backend_for(SecretRef.for_global()).issue_token()
        names = [opener.resolve_container_name(dev_service_name, project_name, index,
                                               compose_file=compose_file)
                 for index in _target_indices(indices, scale, start)]
        written = container_token.push(names, token)
    except Exception as e:  # noqa: BLE001 - 付随処理で up を倒さない
        logger.warning("コンテナへ bao の token を書けませんでした (devbase env token で"
                       "やり直せます): %s", e)
        return
    if len(written) < len(names):
        logger.warning("bao の token を書けなかったコンテナがあります "
                       "(devbase env token でやり直せます)")
    elif written:
        logger.info("bao の token を書きました: %s", ', '.join(written))


def _for_each_dev_container(project_name: str, scale: int, dev_service_name: str,
                            compose_file, indices, action, what: str) -> None:
    """対象の番号の dev コンテナごとに名前を引き、``action(コンテナ名)`` を呼ぶ。

    起動の後の付随処理の共通の回し方。1 台の失敗は ``what`` を添えて debug に
    記録して飛ばし、残りの番号と起動の後の処理を倒さない。
    """
    from devbase.editor import opener

    for index in _target_indices(indices, scale):
        try:
            container_name = opener.resolve_container_name(
                dev_service_name, project_name, index, compose_file=compose_file)
            action(container_name)
        except Exception as e:  # noqa: BLE001 - 付随処理で起動の後の処理を倒さない
            logger.debug("%s をスキップしました (index=%d): %s", what, index, e)


def _apply_window_titles(project_name: str, scale: int, dev_service_name: str,
                         compose_file=None, *, indices=None) -> None:
    """各 dev コンテナの VS Code ウィンドウタイトルをコンテナ名始まりにする。

    既定のタイトルは編集中ファイル名が先頭に来るため、複数プロジェクトの窓を
    並べるとどれがどれか分からなくなる。コンテナ内の Remote settings へ
    ``window.title`` を書いて、``myapp-dev-1 - ファイル名`` の形に固定する
    (詳細と方式の選定理由は :mod:`devbase.editor.window_title`)。

    エディタ自動オープンの有無 (``open_editor``) とは独立に行う。手で
    「コンテナにアタッチ」した窓にも同じタイトルが要るため。

    失敗しても ``up`` は倒さない (タイトルは付随的な体験改善のため)。

    ``indices`` を渡すとその番号にだけ行う (起動の後の処理の対象)。渡さなければ 1 から ``scale``。
    """
    from devbase.editor import window_title

    template = window_title.resolve_template()
    if template is None:
        return
    _for_each_dev_container(
        project_name, scale, dev_service_name, compose_file, indices,
        lambda name: window_title.apply_to_container(name, template=template),
        "window.title の設定")


def _prepare_vscode_server_bin(project_name: str, scale: int, dev_service_name: str,
                               compose_file=None, *, indices=None) -> None:
    """各 dev コンテナの ``~/.vscode-server/bin`` を開発ユーザーが書ける形にする (#463)。

    ``bin`` には全コンテナ共通のボリュームが付き、空のボリュームは root の所有で付く。
    #463 より前の entrypoint を持つイメージ (建て直す前の base と派生イメージ) では
    ``bin`` が root のままで attach が失敗するため、窓を開く前にここで揃える
    (詳細は :mod:`devbase.editor.vscode_server`)。

    続けて、Dev Containers の共有の置き場 (``/vscode``) の拡張のキャッシュと、
    ``bin`` のリンク切れを片付ける (#507)。

    失敗しても起動の後の処理は倒さない (debug の記録にとどめる)。
    ``indices`` を渡すとその番号にだけ行う。渡さなければ 1 から ``scale``。
    """
    from devbase.editor import vscode_server

    def prepare(container_name: str) -> None:
        vscode_server.prepare_bin_dir(container_name)
        vscode_server.prune_shared_cache(container_name)

    _for_each_dev_container(
        project_name, scale, dev_service_name, compose_file, indices,
        prepare, "VS Code Server の bin の用意")


def _prepare_state_dir(project_name: str, scale: int, dev_service_name: str,
                       compose_file=None, *, indices=None) -> None:
    """各 dev コンテナの ``/persistent/state`` を開発ユーザーが書ける形にする (#574)。

    インスタンスごとの状態のボリュームは空のとき root の所有で付き、NDF が
    ``$NDF_STATE_HOME`` を作れない (詳細は :mod:`devbase.volume.state`)。
    ``indices`` を渡すとその番号にだけ行う。渡さなければ 1 から ``scale``。
    """
    from devbase.volume import state

    _for_each_dev_container(
        project_name, scale, dev_service_name, compose_file, indices,
        state.prepare_state_dir, "状態の置き場の用意")


def _report_legacy_vscode_volumes() -> None:
    """旧形式の VS Code Server ボリュームが残っていれば、名前と消し方を案内する (#463)。

    名前の一覧を読むだけで、消す・付ける・中身を読むことはしない (C4)。消すのは
    利用者である。旧形式が無い・一覧が取れないときは何も出さない。
    """
    from devbase.volume.manager import find_legacy_vscode_volumes

    legacy = find_legacy_vscode_volumes()
    if not legacy:
        return
    lines = [
        f"使わなくなった VS Code Server のボリュームが {len(legacy)} 本あります"
        "（VS Code Server の本体は共通のボリュームへ移りました）:",
        *(f"  {name}" for name in legacy),
        "これらは以前の ~/.vscode-server 全体を持っています。消すと VS Code Server の本体と"
        "拡張機能に加え、リモートの設定・ローカル履歴・拡張機能の保存した状態も戻せなくなります。"
        "要るものは消す前に退避してください（docs/user/container-operations.md）",
        "不要なら次で消せます:",
        f"  docker volume rm {' '.join(legacy)}",
        "コンテナが付けているボリュームは docker volume rm が断ります。"
        "そのプロジェクトで devbase up を打った後に消せます",
    ]
    logger.warning("\n".join(lines))


def _maybe_open_editor(project_name: str, open_flag: Optional[bool],
                       open_index: Optional[int], scale: int,
                       config, compose_file=None,
                       docker_context_name: Optional[str] = None, *,
                       started=None) -> None:
    """`up` 完了後に dev コンテナへ接続したエディタを開く ([6/6])。

    有効判定は ``open_flag`` (CLI ``--open``/``--no-open``) が優先、None なら
    ``project.yml`` の ``open_editor``、それも無ければ env ``DEVBASE_OPEN_EDITOR``。
    エディタ起動の成否は ``up`` の戻り値に影響させない。

    開く対象は ``config`` (``project.yml``) から決める。repo が 1 件なら primary の
    フォルダ、2 件以上なら entrypoint が書き出した ``*.code-workspace``。

    ``open_index`` は起動済みインスタンス範囲 ``1..scale`` 内である必要がある。
    0・負数・``scale`` 超過は存在しないコンテナ URI になり原因不明な起動失敗を招くため、
    警告を出して既定 (1) へフォールバックする。

    ``compose_file`` は実コンテナ名問い合わせ用の override compose。``up`` 起動時と
    同じファイルを渡さないと ``{dev}-{index}`` サービスが見えず実名取得に失敗する。
    未指定なら ``.docker-compose.scale.yml`` が存在すればそれ、無ければ None。

    ``started`` (起動できた番号) を渡すと、開く番号がそこに無いときは開かずに警告する。
    ほかの番号へは替えない。利用者が指定した番号と違うインスタンスで作業を始めさせないため
    (#371 決定 5)。
    """
    from devbase.editor import opener

    enabled = (open_flag if open_flag is not None
               else opener.is_open_enabled(config=config))
    if not enabled:
        return

    open_index = _resolve_open_index(open_index, scale)
    if started is not None and open_index not in started:
        logger.warning("%s-%d は起動できなかったため、エディタを開きません "
                       "(起こし直した後に devbase open %d で開けます)",
                       get_dev_service_name(), open_index, open_index)
        return

    logger.info("[6/6] Opening editor attached to the dev container...")
    try:
        _open_editor_at(project_name, open_index, config, compose_file=compose_file,
                        docker_context_name=docker_context_name)
    except Exception as e:  # noqa: BLE001 - エディタ起動で up を倒さない
        logger.warning("エディタの自動オープンに失敗しましたがデプロイは成功しています: %s", e)


def _open_editor_at(project_name: str, index: int, config, compose_file=None,
                    docker_context_name: Optional[str] = None) -> str:
    """dev インスタンス ``index`` へ接続したエディタを開き、``opener`` の action を返す。

    開く対象は ``config`` (``project.yml``) から決める。repo が 1 件なら primary の
    フォルダ、2 件以上なら entrypoint が書き出した ``*.code-workspace``。有効判定と
    index の解決は持たない。``up`` の [6/6] (:func:`_maybe_open_editor`) と
    ``devbase open`` (:func:`cmd_open`) がそれぞれ済ませてから呼ぶ (PLAN59 決定 3)。
    """
    from devbase.editor import opener

    # 実コンテナ名問い合わせ用の compose file: 明示指定がなければ override が
    # 存在すればそれを使う (起動時と同じ file を docker compose ps へ渡す)。
    if compose_file is None and _SCALE_COMPOSE_FILE.exists():
        compose_file = _SCALE_COMPOSE_FILE

    # repo が 2 件以上なら multi-root workspace を開く (entrypoint が同じパスへ
    # ファイルを書き出している)。1 件なら従来どおりフォルダを開く。
    workspace = (project_runtime.workspace_path(project_name)
                 if len(config.repos) > 1 else None)
    return opener.open_editor(
        project_name=project_name,
        dev_service_name=get_dev_service_name(),
        workdir=config.resolved_work_dir(),
        workspace=workspace,
        index=index,
        compose_file=compose_file,
        docker_context=docker_context_name,
    )


def _explicit_open_index(open_index: Optional[int]) -> int:
    """``devbase open`` が開く番号 (CLI 引数 → env ``DEVBASE_OPEN_INDEX`` → 既定 1)。

    ``up`` の :func:`_resolve_open_index` と違い、範囲の検査は呼び出し側が動いている
    インスタンスに対して行う。env の読み方は ``up`` と共有する (:func:`_open_index_from_env`)。
    """
    return open_index if open_index is not None else _open_index_from_env()


def cmd_open(project_name: Optional[str] = None, open_index: Optional[int] = None,
             context: Optional[str] = None) -> int:
    """dev コンテナへ接続したエディタを、コンテナに触らずに開く (PLAN59)。

    dev のインスタンスが 1 つも動いていなければ ``up --open`` へ委譲し、起動から
    開くところまで通す。明示の操作なので ``DEVBASE_OPEN_EDITOR`` と ``project.yml`` の
    ``open_editor`` は見ない (決定 3)。

    戻り値: 開いた (``launch``) かコマンドを提示した (``print_command``) なら 0。
    index が 0 以下・動いていない index・状態を取得できない・開けなかった (``skip``)
    ときは 1。停止中は ``cmd_up`` の戻り値。
    """
    if project_name is None:
        project_name = get_project_name()

    index = _explicit_open_index(open_index)
    if index < 1:
        logger.error("open index %d は 1 以上を指定してください", index)
        return 1

    config = project_runtime.current_project_config()

    # 接続先の反映は docker を呼ばない。エディタへ渡す context は up の [6/6] と同じく
    # devbase が決めた値 (未指定なら None)。機密は opener が実コンテナ名を問い合わせる
    # docker compose ps の補間のために載せる (login と同じ扱い)。
    choice = _choose_context(context)
    docker_context.apply(choice)
    _inject_secrets(required=False)

    dev_service_name = get_dev_service_name()
    running = running_dev_instances(project_name, dev_service_name)
    if running is None:
        # 取得できないことは停止中を意味しない。up へ進むと動いている環境を
        # 作り直しうるため、ここで止まる (決定 2)。
        logger.error("dev コンテナの状態を取得できないため、エディタを開けません")
        return 1

    if not running:
        logger.info("dev コンテナが起動していないため up を実行します (起動後にエディタを開きます)")
        return cmd_up(project_name=project_name, open_editor=True,
                      open_index=open_index, context=context)

    running_indices = [i for i, _name in running]
    if index not in running_indices:
        logger.error("%s-%d は起動していません。起動中: %s", dev_service_name, index,
                     ', '.join(str(i) for i in running_indices))
        return 1

    logger.info("エディタを開きます: %s-%d", dev_service_name, index)
    action = _open_editor_at(project_name, index, config,
                             docker_context_name=choice.context)
    return 1 if action == 'skip' else 0


def _report_missing_repos(config, scale: int, dev_service_name: str,
                          project_name: str,
                          compose_file: Optional[Path] = None, *, indices=None) -> None:
    """``project.yml`` に書いたのに ``/work`` へ無いリポジトリを警告する (PLAN37)。

    clone の失敗は entrypoint 側で warning に留めてコンテナ起動を続ける
    (``containers/base/entrypoint.sh`` の ``devbase_clone_repos``)。その warning は
    ``docker logs`` にしか出ないため、``up`` の画面だけを見ていると「成功した」と
    読めてしまう。ここで ``/work`` の実体を見て不足を伝える。

    ログを grep せず実体を見るのは、ログがコンテナ再起動をまたいで積み上がり
    「いつの失敗か」を判別できないため。「今 ``/work`` に有るか」の方が真実に近い。

    問い合わせ自体の失敗 (コンテナが既に落ちている等) では何も言わない。``up`` は
    ここまでで成功しており、付随情報のために倒す価値はない。

    ``indices`` を渡すとその番号にだけ行う (起動の後の処理の対象)。渡さなければ 1 から ``scale``。
    """
    for index in _target_indices(indices, scale):
        service = f"{dev_service_name}-{index}"
        try:
            result = docker_compose(
                ['exec', '-T', service, 'ls', '-A1', '/work'],
                compose_file=compose_file, check=True,
                capture_output=True, silent_error=True)
        except (subprocess.CalledProcessError, OSError):
            continue

        # dir には空白・制御文字が入らない (project.yml のローダが弾く) ので
        # ls の 1 行 = 1 エントリ名として扱える。
        present = set(result.stdout.split())
        missing = [repo for repo in config.repos if repo.dir not in present]
        if not missing:
            continue

        logger.warning("Repositories missing in /work of %s (clone may have failed):",
                       service)
        for repo in missing:
            logger.warning("  - %s (%s)", repo.dir, repo.url)
        logger.warning("  Details: devbase project logs %s | grep Warning",
                       project_name)


def _require_group_declaration(project: Optional[str] = None) -> bool:
    """プロジェクトのグループの宣言を読み、起動のグループを決める (#315 I1・I2・I4)。

    グループを決める出所は ``projects/<name>/env`` の空でない宣言だけで、backend を問わず
    検査する。宣言が無い・空・使えない名前・``$DEVBASE_ROOT/env`` に宣言がある・
    プロジェクトの外、のどれでも止める。

    ボリュームはプロセスの環境変数 ``DEVBASE_ACCOUNT_GROUP``、機密は ``env`` ファイルの宣言
    から決まる経路が 2 つある (PLAN56 決定 7)。環境変数が未設定なら宣言の値を置き (下位
    ディレクトリから打っても 2 つが揃う)、値があって宣言と違えば止める (#315 決定 5)。

    途中で止めると ``.env``・``pre-up`` の副作用・ボリューム・書き換えた ``scale`` が残るため、
    ``up`` と ``scale`` は副作用のある処理より前にここを呼ぶ。

    Args:
        project: 宣言を読むプロジェクト名。省略時は実行時のディレクトリから決める。

    Returns:
        True: 宣言が読め、環境変数と揃った。False: 止めた (理由はログへ出した)
    """
    from devbase.env import groups as _groups
    from devbase.env import runtime as _runtime
    from devbase.volume.manager import resolve_account_group

    root = _devbase_root()
    if root is None:
        logger.error("DEVBASE_ROOT が未設定のため、アカウントグループを決められません")
        return False
    if project is None:
        project = _runtime.current_project_name(root)
    try:
        declared = _groups.declare(root, project)
    except DevbaseError as e:
        logger.error("アカウントグループを決められないため起動しません: %s", e)
        return False
    env_value = (os.environ.get('DEVBASE_ACCOUNT_GROUP') or '').strip()
    if not env_value:
        os.environ['DEVBASE_ACCOUNT_GROUP'] = declared.name
        return True
    try:
        volume_group = resolve_account_group(env_value)
    except DevbaseError as e:
        logger.error("プロセスの環境変数 DEVBASE_ACCOUNT_GROUP が使えないため起動しません: %s", e)
        return False
    if volume_group == declared.name:
        return True
    logger.error(
        "プロセスの環境変数と宣言のアカウントグループが食い違うため起動しません\n"
        "  環境変数: %s (プロセスの環境変数 DEVBASE_ACCOUNT_GROUP)\n"
        "  宣言:     %s (%s)\n"
        "  グループを変えるならプロジェクトの env の DEVBASE_ACCOUNT_GROUP を直し、"
        "環境変数は外してください",
        volume_group, declared.name, _groups.describe_source(root, declared))
    return False


def _run_pre_up_checks(config) -> bool:
    """`up` の起動前チェックを順に実行する。

    順序と早期 return はそのまま: (0) グループの宣言の検査 (#315)、
    (1) ``.env`` の存在確認、(2) ``./pre-up`` フック、(3) コンテナイメージの存在確認。
    どれかが失敗したら False を返し、``cmd_up`` は起動へ進まない。すべて満たせば True。
    (0) を先頭に置くのは、(1) が子プロセスの ``env init`` で置き場へ書くため。
    """
    # Pre-check 0: グループの宣言がある (backend を問わない。#315)
    if not _require_group_declaration():
        return False

    # Pre-check 1: Ensure .env file exists with content
    if not _ensure_env_files():
        logger.error("Failed to create .env file. Please run 'devbase env init' manually.")
        return False

    # Pre-step: Run ./pre-up hook (e.g. clone source repos used as build contexts)
    if not _run_pre_up_hook(config):
        return False

    # Pre-check 2: Ensure container images exist
    if not _ensure_images():
        logger.error(
            "Failed to ensure container images. "
            "Run 'devbase container build' for build-based services, "
            "or 'docker pull <image>' for image-only services."
        )
        return False

    return True


@dataclass(frozen=True)
class _ComposeDeployment:
    """起動した構成。``up`` / ``scale`` / ``project post-start`` が起動の後の処理の段へ渡す組。

    ``compose_file`` は ``-f`` で渡すファイル (スケールのファイルが無ければ ``None``)。
    """

    project_name: str
    scale: int
    dev_service_name: str
    compose_file: Optional[Path]


def _run_post_start(deployment: _ComposeDeployment, indices, config,
                    run_deploy: bool = True) -> None:
    """起動の後の処理の段。後処理の対象の番号へ、インスタンスごとの処理を決まった順に行う。

    順は、不足リポジトリの報告 → ``./deploy`` → token の配布 → VS Code Server の ``bin`` の
    所有者の直し → 窓のタイトルの設定で、
    ``up`` / ``scale`` / ``project post-start`` が共有する (#224・#371)。対象は呼び出し元が
    決め、この段は番号を足しも引きもしない。対象が空なら何も行わない (token も発行しない)。
    ``run_deploy`` が偽なら ``./deploy`` を走らせない (``project post-start``)。

    個々の処理の失敗は、それぞれの今の扱い (警告か無言) にとどめ、ここから投げない。
    """
    indices = list(indices)
    if not indices:
        return

    # clone できなかった repo があれば伝える (揃っていれば何も出さない)。
    _report_missing_repos(config, deployment.scale, deployment.dev_service_name,
                          deployment.project_name,
                          compose_file=deployment.compose_file, indices=indices)

    deploy_script = Path('./deploy')
    if run_deploy and deploy_script.exists() and deploy_script.is_file():
        _run_deploy_script_for_instances(deploy_script, indices, config)

    # 起動中のコンテナの bao が使う token を書く (PLAN54)。backend が openbao の
    # ときだけ。書けなくても起動は済んでいるので倒さない。
    _push_bao_token(deployment.project_name, deployment.scale, deployment.dev_service_name,
                    compose_file=deployment.compose_file, indices=indices)

    # 共通の VS Code Server ボリュームの bin を開発ユーザーが書ける形にする (#463)。
    # 建て直す前のイメージの entrypoint は bin を直さないため、窓を開く前に揃える。
    _prepare_vscode_server_bin(deployment.project_name, deployment.scale,
                               deployment.dev_service_name,
                               compose_file=deployment.compose_file, indices=indices)

    # インスタンスごとの状態のボリュームを開発ユーザーが書ける形にする (#574)。
    _prepare_state_dir(deployment.project_name, deployment.scale,
                       deployment.dev_service_name,
                       compose_file=deployment.compose_file, indices=indices)

    # VS Code のウィンドウタイトルをコンテナ名始まりに固定する
    # (自動オープンの有無に関わらず、手動アタッチにも効かせるため)。
    _apply_window_titles(deployment.project_name, deployment.scale,
                         deployment.dev_service_name,
                         compose_file=deployment.compose_file, indices=indices)


def _warn_partial_start(error: ContainerStartupError, targets, dev_service_name: str) -> None:
    """起動の待ちの直後に、起動できなかった名前と、後処理を続けるかを 1 行で出す。

    処理先に出すのは後処理の対象だけである (``scale`` の既存のインスタンスは出さない)。
    """
    failed = ', '.join(f.service for f in error.failures)
    if targets:
        names = ', '.join(f"{dev_service_name}-{i}" for i in targets)
        logger.warning("起動できなかったインスタンスがあります: %s。%s へ起動の後の処理を続けます",
                       failed, names)
    else:
        logger.warning("起動できなかったインスタンスがあります: %s。起動の後の処理を行う"
                       "インスタンスが無いため、起動の後の処理は行いません", failed)


def _report_startup_failure(label: str, error: ContainerStartupError,
                            project_name: str) -> None:
    """起動できなかったインスタンスの名前・理由と、補う手順を出力の最後に出す (#371)。"""
    logger.error("%s failed: %s", label, error)
    logger.error("起動できなかったインスタンスには、起動の後の処理を行っていません。補う手順:")
    logger.error("  落ちたコンテナを起こし直し、その起動が終わった後に、次のコマンドで"
                 "起動の後の処理をやり直します（./deploy は走りません）")
    logger.error("  devbase project post-start %s", project_name)
    logger.error("  docker start で起こし直しただけでは、起動の後の処理"
                 "（token の配布・窓のタイトルの設定など）は行われません")
    logger.error("  ./deploy を含めて最初からやり直すには devbase up %s を打ちます"
                 "（全インスタンスを作り直します）", project_name)


def _start_or_partial(run_pipeline, scale: int):
    """起動のパイプラインを呼び、``(override_file, started, startup_error)`` を返す (#371)。

    すべて起動できれば ``(生成した構成, [1..scale], None)``。起動できなかったインスタンスが
    あれば ``(_SCALE_COMPOSE_FILE, 起動できた番号, ContainerStartupError)`` を返す。
    """
    try:
        override_file = run_pipeline()
    except ContainerStartupError as e:
        return _SCALE_COMPOSE_FILE, list(e.ready), e
    return override_file, list(range(1, scale + 1)), None


def _finish_partial(label: str, error: Optional[ContainerStartupError],
                    project_name: str) -> bool:
    """起動できなかったインスタンスがあれば出力の最後に報告し、``True`` を返す。"""
    if error is None:
        return False
    _report_startup_failure(label, error, project_name)
    return True


def _run_deploy_pipeline(project_name: str, scale: int, config,
                         target: docker_context.DockerTarget,
                         dev_service_name: str) -> Path:
    """[1/6]〜[5/6] のデプロイ本体 (volume/network/compose 生成・down・up・wait)。

    復号と構成生成は既存コンテナを止める**前**に済ませる。鍵の紛失・権限不備・
    暗号文の破損でここが失敗しても、稼働中の開発環境を落としたままにしないため。
    :func:`_previous_scale_compose` が退避した旧構成で停止し、生成した新構成で
    起動して ready を待つ。生成した override compose のパスを返す (後処理の
    :func:`_run_post_start` と ``_maybe_open_editor`` が同じファイルを ``-f`` で使う)。
    起動できなかったインスタンスがあれば、起動の待ちの ``ContainerStartupError`` をそのまま通す。
    """
    logger.info("[1/6] Ensuring volumes exist...")
    ensure_volumes(scale)

    logger.info("[1.5/6] Ensuring network exists...")
    ensure_network('devbase_net')

    # 復号と構成生成は既存コンテナを止める**前**に済ませる。鍵の紛失・権限
    # 不備・暗号文の破損でここが失敗しても、稼働中の開発環境を落としたまま
    # にしないため。
    with _previous_scale_compose() as down_compose_file:
        logger.info("[2/6] Generating scaled compose file...")
        override_file = _build_scaled_override(scale, config, project_name, target)
        logger.info("Generated: %s", override_file)
        # 起動の対象は既定のサービスに限る。端末や .env の COMPOSE_PROFILES でプロファイルが
        # 有効になっても、プロファイルのサービスは起動しない (PLAN58 決定 7)。
        # 構成の解決 (docker compose config) も停止より前に済ませる。補間エラーなどで
        # 失敗しても、稼働中の環境を落としたままにせず旧構成を書き戻して止まる
        services = default_services(override_file)

        logger.info("[3/6] Stopping existing containers...")
        docker_compose_down(compose_file=down_compose_file)

    logger.info("[4/6] Starting containers...")
    docker_compose_up(compose_file=override_file, detach=True, services=services)

    logger.info("[5/6] Waiting for containers to be ready...")
    wait_for_containers_ready(
        container_prefix=dev_service_name,
        scale=scale,
        compose_file=override_file,
        timeout=60
    )
    return override_file


def cmd_up(project_name: str = None, scale: int = None,
           open_editor: Optional[bool] = None,
           open_index: Optional[int] = None,
           context: Optional[str] = None) -> int:
    """Deploy containers with specified scale"""
    if project_name is None:
        project_name = get_project_name()

    # project.yml が唯一の正 (PLAN32)。読めなければ移行手順を案内して止まる。
    config = project_runtime.current_project_config()

    # 接続先 (docker context) を確定して環境へ反映する (PLAN52)。以降の docker /
    # docker compose / フックはすべて環境変数 DOCKER_CONTEXT を継承する。
    try:
        target = _resolve_docker_target(context)
    except DevbaseError as e:
        logger.error("Deploy failed: %s", e)
        return 1

    if scale is None:
        scale = config.scale if config.scale is not None else project_runtime.DEFAULT_SCALE

    dev_service_name = get_dev_service_name()

    logger.info("Deploying project '%s' with scale=%d (dev service: %s)",
                project_name, scale, dev_service_name)

    if not _run_pre_up_checks(config):
        return 1

    # Pre-step: Auto snapshot（差分世代数ベース世代管理）。リモート扱いでは飛ばす
    if target.remote:
        _auto_snapshot(remote=True)
    else:
        _auto_snapshot()

    try:
        # 起動できたインスタンスへは後処理を行ってから失敗として終える (#371)
        override_file, started, startup_error = _start_or_partial(
            lambda: _run_deploy_pipeline(
                project_name, scale, config, target, dev_service_name),
            scale)
        if startup_error is not None:
            _warn_partial_start(startup_error, started, dev_service_name)

        _run_post_start(
            _ComposeDeployment(project_name, scale, dev_service_name, override_file),
            started, config)

        _maybe_open_editor(project_name, open_editor, open_index, scale,
                           config, compose_file=override_file,
                           docker_context_name=target.context, started=started)

        # 移った後の後片付けを忘れないよう、旧形式が残る限り毎回最後に案内する (#463)
        _report_legacy_vscode_volumes()

        if _finish_partial('Deploy', startup_error, project_name):
            return 1
        logger.info("=== Deploy completed successfully ===")
        return 0

    except DevbaseError as e:
        logger.error("Deploy failed: %s", e)
        return 1
    except subprocess.CalledProcessError as e:
        logger.error("Deploy failed: %s", e)
        return 1


# ---------------------------------------------------------------------------
# cmd_down
# ---------------------------------------------------------------------------

def cmd_down(context: Optional[str] = None) -> int:
    """Stop and remove containers"""
    _apply_context(context)
    _inject_secrets(required=False)
    compose_file = _SCALE_COMPOSE_FILE if _SCALE_COMPOSE_FILE.exists() else None
    docker_compose_down(compose_file=compose_file)

    devbase_root = os.environ.get('DEVBASE_ROOT')
    if devbase_root:
        try:
            from devbase.snapshot.manager import SnapshotManager
            mgr = SnapshotManager(Path(devbase_root))
            mgr.rotate()
        except Exception as e:
            logger.warning("スナップショットのローテーションに失敗: %s", e)

    return 0


# ---------------------------------------------------------------------------
# cmd_login
# ---------------------------------------------------------------------------

def cmd_login(index: str = '1', context: Optional[str] = None) -> int:
    """Login to container"""
    _prepare_compose(context)
    dev_service = get_dev_service_name()
    compose_file = _SCALE_COMPOSE_FILE if _SCALE_COMPOSE_FILE.exists() else None
    cmd = _compose_base_args(compose_file)
    if compose_file is not None:
        cmd.extend(['exec', f'{dev_service}-{index}', 'bash'])
    else:
        cmd.extend(['exec', f'--index={index}', dev_service, 'bash'])

    # 経路の表の 1 つとして子プロセスの COMPOSE_PROFILES を打ち消す (PLAN65 決定 2)
    return subprocess.run(cmd, env=compose_env()).returncode


# ---------------------------------------------------------------------------
# cmd_post_start
# ---------------------------------------------------------------------------

def _entrypoint_ready(container_name: str) -> bool:
    """動いているコンテナの entrypoint の完了の印を 1 回だけ確かめる (待たない)。

    確認の呼び出しそのものが失敗したときも、確かめられないものとして ``False`` を返す。
    """
    try:
        result = subprocess.run(
            ['docker', 'exec', container_name, 'test', '-f', ENTRYPOINT_READY_FILE],
            capture_output=True, text=True, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def cmd_post_start(project_name: Optional[str] = None, context: Optional[str] = None) -> int:
    """動いているインスタンスへ、起動の後の処理をコンテナに触らずにやり直す (#371)。

    対象は、動いていて entrypoint の完了の印を確かめられたインスタンスである。不足リポジトリの
    報告 → token の配布 → 窓のタイトルの設定を行い、``./deploy`` は走らせず、エディタも
    開かない。コンテナを起動・停止・削除しない。

    戻り値: 対象が 1 つ以上あれば 0 (処理しなかった番号は警告で出す)。1 つも動いていない・
    完了の印を確かめられたものが無い・状態を取得できないときは 1。
    """
    if project_name is None:
        project_name = get_project_name()

    config = project_runtime.current_project_config()
    # 接続先の反映と機密の任意注入は login と同じ。ボリュームも構成も作らないため、
    # グループの宣言の検査と project.yml の書き換えは行わない
    _prepare_compose(context)

    dev_service_name = get_dev_service_name()
    running = running_dev_instances(project_name, dev_service_name)
    if running is None:
        logger.error("dev コンテナの状態を取得できないため、起動の後の処理を行えません")
        return 1
    if not running:
        logger.error("動いている %s のインスタンスがありません。起動には devbase up を使います",
                     dev_service_name)
        return 1

    scale = config.scale if config.scale is not None else project_runtime.DEFAULT_SCALE
    targets = _select_post_start_targets(running, scale, dev_service_name)
    if not targets:
        logger.error("起動の後の処理を行えるインスタンスがありません")
        return 1

    compose_file = _SCALE_COMPOSE_FILE if _SCALE_COMPOSE_FILE.exists() else None
    _run_post_start(_ComposeDeployment(project_name, scale, dev_service_name, compose_file),
                    targets, config, run_deploy=False)
    logger.info("=== Post-start completed ===")
    return 0


def _select_post_start_targets(running, scale: int, dev_service_name: str) -> List[int]:
    """動いているインスタンスから、完了の印を確かめられた番号を返す。

    動いていない番号と完了の印を確かめられない番号は警告で出す。
    """
    targets = []
    not_ready = []
    for index, name in running:
        (targets if _entrypoint_ready(name) else not_ready).append(index)

    running_indices = {index for index, _name in running}
    stopped = [i for i in range(1, scale + 1) if i not in running_indices]
    if stopped:
        logger.warning("動いていないため処理しません: %s",
                       ', '.join(f"{dev_service_name}-{i}" for i in stopped))
    if not_ready:
        logger.warning("entrypoint の完了を確かめられないため処理しません: %s "
                       "(起動が終わってから、もう一度打ちます)",
                       ', '.join(f"{dev_service_name}-{i}" for i in not_ready))
    return targets


# ---------------------------------------------------------------------------
# cmd_ps
# ---------------------------------------------------------------------------

def cmd_ps(all_containers: bool = False, context: Optional[str] = None) -> int:
    """Show container status via docker compose ps"""
    extra = ['--all'] if all_containers else []
    return _compose_run('ps', *extra, context=context)


# ---------------------------------------------------------------------------
# cmd_logs
# ---------------------------------------------------------------------------

def cmd_logs(follow: bool = False, tail: Optional[int] = None,
             context: Optional[str] = None) -> int:
    """Show container logs via docker compose logs"""
    extra = []
    if follow:
        extra.append('--follow')
    if tail is not None:
        extra.extend(['--tail', str(tail)])
    return _compose_run('logs', *extra, context=context)


# ---------------------------------------------------------------------------
# cmd_profile_up / cmd_profile_down / cmd_profile_list  (PLAN58)
# ---------------------------------------------------------------------------

def _profile_targets(profile: Optional[str], context: Optional[str]):
    """プロファイルの操作の共通の前段。

    接続先の反映と機密の注入を済ませ、生成物からプロファイルとサービスの対応を得る。
    ``profile`` を渡すとその名前を検査する。止まるべきときは ``None`` を返す
    (理由はログへ出す)。
    """
    _prepare_compose(context)
    if not _SCALE_COMPOSE_FILE.exists():
        logger.error("%s がありません。先に `devbase up` を実行してください。",
                     _SCALE_COMPOSE_FILE)
        return None
    try:
        profiles = profile_services(_SCALE_COMPOSE_FILE)
    except DevbaseError as e:
        logger.error("プロファイルを解決できません: %s", e)
        return None
    if profile is not None and profile not in profiles:
        logger.error("プロファイル '%s' はありません。使えるプロファイル: %s",
                     profile, ', '.join(profiles) or '(なし)')
        return None
    return profiles


def _dev_instance_indices(compose_file: Path) -> list[int]:
    """生成物が持つ開発コンテナ ``<開発サービス名>-<N>`` の番号を昇順で返す。

    ``project.yml`` の ``scale`` は使わない。``up`` の後に書き換えられると稼働中の
    インスタンスと食い違うため、``up`` が作った生成物から数える (PLAN58 設計「構造」)。
    """
    import yaml
    with open(compose_file, encoding='utf-8') as f:
        services = (yaml.safe_load(f) or {}).get('services') or {}
    pattern = re.compile(rf'{re.escape(get_dev_service_name())}-(\d+)')
    return sorted(int(m.group(1)) for name in services
                  if (m := pattern.fullmatch(name)))


def cmd_profile_up(profile: str, context: Optional[str] = None) -> int:
    """プロファイルのサービスを起動し、``./deploy`` を呼び直す (PLAN58 F1)。

    サービス名をすべて明示し ``--no-deps`` を付ける。依存先の dev-1..N を操作の対象に
    入れず、再作成も再起動もしないため (決定 2)。``./pre-up`` は呼ばない (決定 3)。
    """
    profiles = _profile_targets(profile, context)
    if profiles is None:
        return 1
    services = profiles[profile]
    deploy_script = Path('./deploy')
    config = None
    if deploy_script.is_file():
        try:
            config = project_runtime.current_project_config()
        except DevbaseError as e:
            logger.error("Profile up failed: %s", e)
            return 1

    logger.info("Starting profile '%s': %s", profile, ', '.join(services))
    result = docker_compose(['--profile', profile, 'up', '-d', '--no-deps', *services],
                            compose_file=_SCALE_COMPOSE_FILE, check=False)
    if result.returncode != 0:
        logger.error("Failed to start profile '%s' (exit code %d)", profile, result.returncode)
        return result.returncode

    if deploy_script.is_file():
        ok = _run_deploy_script_for_instances(
            deploy_script, _dev_instance_indices(_SCALE_COMPOSE_FILE), config,
            active_profiles=(profile,))
        if not ok:
            return 1
    return 0


def cmd_profile_down(profile: str, context: Optional[str] = None) -> int:
    """プロファイルのサービスを停止してコンテナを削除する (PLAN58 F2)。

    ``down <サービス>`` は依存元 (dev) も対象に含めるため使わず、``stop`` と ``rm -f``
    の 2 段で行う (決定 5)。猶予は既定、ボリュームは残す。フックは呼ばない。
    """
    profiles = _profile_targets(profile, context)
    if profiles is None:
        return 1
    services = profiles[profile]

    logger.info("Stopping profile '%s': %s", profile, ', '.join(services))
    for step in (['stop'], ['rm', '-f']):
        result = docker_compose(['--profile', profile, *step, *services],
                                compose_file=_SCALE_COMPOSE_FILE, check=False)
        if result.returncode != 0:
            logger.error("Failed to %s profile '%s' (exit code %d)",
                         step[0], profile, result.returncode)
            return result.returncode
    return 0


def _running_services(compose_file: Path) -> Optional[set]:
    """``ps --format json`` で ``State`` が ``running`` のサービス名を返す。失敗なら ``None``。

    出力は版により 1 行 1 JSON (新しめ) か JSON 配列 (古め) になる。
    ``--profile '*'`` は、非アクティブなプロファイルのサービスを ps に出さない版への備え。
    """
    try:
        result = docker_compose(['--profile', '*', 'ps', '--format', 'json'], compose_file=compose_file,
                                check=False, capture_output=True, silent_error=True)
    except OSError:
        return None
    if result.returncode != 0:
        return None
    text = (result.stdout or '').strip()
    try:
        parsed = json.loads(text) if text.startswith('[') else [
            json.loads(line) for line in text.splitlines() if line.strip()]
    except ValueError:
        return None
    return {item.get('Service') for item in parsed
            if isinstance(item, dict) and item.get('State') == 'running'}


def _running_label(services: list[str], running: Optional[set]) -> str:
    if running is None:
        return '不明'
    count = sum(1 for service in services if service in running)
    state = ('running' if count == len(services)
             else 'partial' if count else 'stopped')
    return f'{count}/{len(services)} {state}'


def cmd_profile_list(context: Optional[str] = None) -> int:
    """プロファイルの名前・サービス・稼働状況を表で出す (PLAN58 F3)。

    名前と対応の解決にデーモンは要らない。接続できないときは稼働状況を ``不明`` にして
    0 で終わる (決定 1)。
    """
    profiles = _profile_targets(None, context)
    if profiles is None:
        return 1
    running = _running_services(_SCALE_COMPOSE_FILE) if profiles else set()
    rows = [('PROFILE', 'SERVICES', 'RUNNING')] + [
        (name, ','.join(services), _running_label(services, running))
        for name, services in profiles.items()
    ]
    widths = [max(len(row[i]) for row in rows) for i in range(2)]
    for name, services, label in rows:
        print(f'{name:<{widths[0]}}  {services:<{widths[1]}}  {label}')
    return 0


# ---------------------------------------------------------------------------
# cmd_scale
# ---------------------------------------------------------------------------

def _check_scale_request(new_scale: int, current_scale: int) -> bool:
    """``new_scale`` を受け付けるかを判定し、受け付けないときは案内を出す。

    ``cmd_scale`` の前提の検査のうち、``_require_group_declaration`` の後に行う 2 つ
    (1 未満・現在以下)。受け付けないときは ``project.yml`` を書き換える前に止まる。
    """
    if new_scale < 1:
        logger.error("Scale must be at least 1")
        return False

    if new_scale <= current_scale:
        logger.warning("New scale (%d) is not greater than current scale (%d)", new_scale, current_scale)
        logger.info("To scale down, use 'devbase container down' first, then 'devbase container up' with desired scale")
        return False

    return True


def _run_scale_pipeline(project_name: str, new_scale: int, current_scale: int,
                        config, target: docker_context.DockerTarget,
                        dev_service_name: str) -> Optional[Path]:
    """``[1/5]``〜``[5/5]`` の本体。生成した override compose のパスを返す。

    ``cmd_up`` の :func:`_run_deploy_pipeline` と対称の段 (PLAN65 決定 8)。``scale`` は
    既存のコンテナを止めず、退避も取らない。起動が 0 以外で終わったときだけ
    ``Failed to start new containers`` を出して ``None`` を返す。それ以外の失敗は
    ``DevbaseError`` / ``DockerError`` のまま伝播する (起動できなかったインスタンスがあれば
    ``ContainerStartupError``)。起動の後の処理は ``cmd_scale`` の本体が行う。
    """
    logger.info("[1/5] Updating %s: scale=%d -> %d...",
                project_runtime.PROJECT_CONFIG_FILENAME, current_scale, new_scale)
    project_runtime.write_scale(Path.cwd(), new_scale)

    logger.info("[2/5] Ensuring volumes exist for scale=%d...", new_scale)
    ensure_volumes(new_scale)

    logger.info("[2.5/5] Ensuring network exists...")
    ensure_network('devbase_net')

    logger.info("[3/5] Generating scaled compose file...")
    override_file = _build_scaled_override(new_scale, config, project_name, target)
    logger.info("Generated: %s", override_file)
    # up と同じく起動の対象を生成物の既定のサービスで明示する (PLAN65 決定 4)
    services = default_services(override_file)

    logger.info("[4/5] Starting new containers (%d..%d)...", current_scale + 1, new_scale)
    logger.info("Using --no-recreate to avoid restarting existing containers...")

    # 共通経路を通し、子プロセスの COMPOSE_PROFILES を打ち消す (PLAN65 決定 1)。
    # docker_compose_up は check=True 固定で CalledProcessError が except DevbaseError を
    # 素通りするため、check=False で終了コードを見る (決定 3)
    result = docker_compose(['up', '-d', '--no-recreate', *services],
                            compose_file=override_file, check=False)

    if result.returncode != 0:
        logger.error("Failed to start new containers")
        return None

    logger.info("[5/5] Waiting for new containers to be ready...")
    wait_for_containers_ready(
        container_prefix=dev_service_name,
        scale=new_scale,
        compose_file=override_file,
        timeout=60
    )
    return override_file


def cmd_scale(new_scale: int, project_name: str = None,
              context: Optional[str] = None) -> int:
    """Scale containers online without restarting existing ones"""
    # scale は _run_deploy_pipeline を通らずにコンテナを足す。project.yml の scale を
    # 書き換える前に、up と同じ宣言の検査を行う (#315 I4)
    if not _require_group_declaration():
        return 1

    if project_name is None:
        project_name = get_project_name()

    config = project_runtime.current_project_config()
    try:
        target = _resolve_docker_target(context)
    except DevbaseError as e:
        logger.error("Scale failed: %s", e)
        return 1
    dev_service_name = get_dev_service_name()
    current_scale = (config.scale if config.scale is not None
                     else project_runtime.DEFAULT_SCALE)

    logger.info("Scaling project '%s' from %d to %d containers (dev service: %s)",
                project_name, current_scale, new_scale, dev_service_name)

    if not _check_scale_request(new_scale, current_scale):
        return 1

    try:
        override_file, started, startup_error = _start_or_partial(
            lambda: _run_scale_pipeline(project_name, new_scale, current_scale,
                                        config, target, dev_service_name),
            new_scale)
        if override_file is None:
            return 1

        # 後処理の対象は増やしたインスタンスのうち起動できたもの。既存のものは up か
        # 前の scale で済んでいる (#224)
        targets = [i for i in started if i > current_scale]
        if startup_error is not None:
            _warn_partial_start(startup_error, targets, dev_service_name)

        _run_post_start(
            _ComposeDeployment(project_name, new_scale, dev_service_name, override_file),
            targets, config)

        if _finish_partial('Scale', startup_error, project_name):
            return 1

        logger.info("=== Scale completed successfully ===")
        logger.info("Container scale: %d -> %d", current_scale, new_scale)
        logger.info("You can now login to the new containers:")
        for i in range(current_scale + 1, new_scale + 1):
            logger.info("  devbase login %d", i)

        return 0

    except DevbaseError as e:
        logger.error("Scale failed: %s", e)
        return 1


# ---------------------------------------------------------------------------
# cmd_build
# ---------------------------------------------------------------------------

def _build_single_image(image: str, no_cache: bool = False) -> int:
    """``$DEVBASE_ROOT/containers/<image>`` を単体ビルドする (PLAN49 / #139)。

    ``devbase build <image>`` (bin/devbase の dispatch が振り分け) と
    ``devbase project build <image>`` / ``devbase container build <image>`` の
    共通の実装。compose ビルドは巻き込まない。

    Returns:
        ``docker`` の終了コード。事前条件を満たさない場合は 1。
    """
    devbase_root = os.environ.get('DEVBASE_ROOT', '')
    if not devbase_root:
        logger.error("DEVBASE_ROOT not set")
        return 1

    # `image` はパスの一部として連結し、そのままタグにもなる。`/` `\` `..` などを
    # 通すと $DEVBASE_ROOT の外を指せてしまい、Docker タグとして不正な名前も作れるため、
    # ディレクトリ名 1 つとして妥当な文字だけを許可し、それ以外はここで弾く。規則は
    # プロジェクト名と同じ (devbase.utils.names / PLAN61 決定 2)。
    if not names.is_single_segment_name(image):
        logger.error(
            "Invalid image name: %r (must be a single directory name under "
            "containers/: alphanumeric start, then letters, digits, '.', '-', '_')",
            image)
        return 1

    image_dir = Path(devbase_root) / 'containers' / image
    if not image_dir.is_dir():
        logger.error("Image directory not found: %s", image_dir)
        return 1

    dockerfile = image_dir / 'Dockerfile'
    if not dockerfile.exists():
        logger.error("Dockerfile not found: %s", dockerfile)
        return 1

    # タグは `devbase-` + ディレクトリ名。`containers/` 配下のイメージはすべてこの規約で
    # 参照されており (compose.yml の image: / 他 Dockerfile の `FROM devbase-base:latest` /
    # snapshot の SNAPSHOT_IMAGE)、接頭辞なしでは `FROM devbase-*` から解決できない。
    # 接頭辞は剥がさない。剥がすと `containers/xxx` と `containers/devbase-xxx` が同じ
    # タグを取り合い、ディレクトリが別なのに互いのイメージを上書きしてしまう。
    # `devbase build devbase-base` のように接頭辞込みで渡した場合は、上の存在確認で
    # `containers/devbase-base` を探して見つからず、探したパスを示して終了する。
    tag = f"devbase-{image}:latest"

    # `docker build` ではなく `docker buildx build --load` を使う。shell 側の
    # build_base_image が同じイメージを buildx で作っており、ビルダが分かれると
    # 同じイメージを 2 通りの方法で作ることになる。`--load` が無いと buildx の
    # 既定ビルダでは生成物がローカルのイメージ一覧へ現れない。
    logger.info("Building image '%s' from %s ...", tag, image_dir)
    cmd = ['docker', 'buildx', 'build', '--load', '-t', tag, str(image_dir)]
    if no_cache:
        cmd.append('--no-cache')
    result = subprocess.run(cmd, check=False)
    return result.returncode


def cmd_build(image: Optional[str] = None, no_cache: bool = False,
              expires: Optional[int] = None,
              context: Optional[str] = None) -> int:
    """Build container images.

    引数の意味 (i07 の 3 モード):
      - ``image`` 指定: ``$DEVBASE_ROOT/containers/<image>`` を
        ``docker buildx build --load -t devbase-<image>:latest`` で作る単体ビルド
        (``--no-cache`` のみ反映、``--expires`` は対象外)。
      - ``image`` なし + フラグなし: 通常のキャッシュビルド。
      - ``image`` なし + ``--no-cache``: base / project とも無条件 no-cache。
      - ``image`` なし + ``--expires=N``: project の作成日で期限判定し、N 日以上なら
        no-cache (base は独立判定)、N 日未満なら再ビルドしない (既存イメージを使用)。

    フラグなしの compose ビルドも、devbase-base の 2 段ビルドを行う shell
    ``cmd_build`` (``bin/devbase``) 経由 (:func:`_build_resolved` → :func:`_run_build`)
    に統一する。``image`` 指定の単体ビルドはここが唯一の実装で、shell 側の dispatch
    (``devbase build <image>``) もここへ振り分けられる (PLAN49)。
    """
    # 接続先を環境へ反映する (PLAN52)。単体ビルドも compose ビルドも、shell 経由の
    # 自動ビルドも、以降の docker 呼び出しは DOCKER_CONTEXT を継承する。
    _apply_context(context)

    if image is not None:
        # 単体ビルド (image 指定) では期限判定を行わないため --expires は無視される。
        # 誤併用に気付けるよう警告を出す。
        if expires is not None:
            logger.warning(
                "--expires is ignored when building a single image ('%s')", image)
        return _build_single_image(image, no_cache=no_cache)

    # `--expires` 単独 (値なし) は sentinel -1。既定日数へ解決する。
    if expires is not None and expires < 0:
        expires = _image_max_age_days()
    return _build_resolved(expires=expires, no_cache=no_cache)


# ---------------------------------------------------------------------------
# cmd_rebuild
# ---------------------------------------------------------------------------

def _resolve_dev_service() -> Optional[dict]:
    """compose config から dev サービス定義を取得する。失敗時は None。"""
    try:
        returncode, services = _compose_config_services()
    except json.JSONDecodeError:
        return None
    if returncode != 0:
        return None
    return services.get(get_dev_service_name(), {})


def _build_resolved(expires: Optional[int], no_cache: bool) -> int:
    """``devbase build [--expires N | --no-cache]`` / ``rebuild`` の共通エントリ。

    - ``no_cache=True``          : 無条件で base / project とも no-cache 再ビルド
    - ``expires`` 指定           : project の作成日で期限判定し、:func:`_build_with_expires`
                                   に委譲 (base は独立判定)
    - どちらも無し               : 通常のキャッシュビルド

    プロセス互換の終了コードを返す (0=成功)。
    """
    if not Path('compose.yml').exists():
        logger.error("compose.yml not found in current directory")
        return 1

    if no_cache:
        return _exit_code(_run_build(no_cache=True))
    if expires is None:
        return _exit_code(_run_build())

    # expires 指定: project イメージの作成日と dev サービス定義 (base 判定用) が必要。
    dev_service = _resolve_dev_service()
    if not dev_service:
        logger.info("Unable to read compose config; building with cache")
        return _exit_code(_run_build())
    image_name = dev_service.get('image', '')
    if not image_name:
        return _exit_code(_run_build())
    inspect = subprocess.run(
        ['docker', 'image', 'inspect', image_name],
        capture_output=True, text=True, check=False
    )
    if inspect.returncode != 0:
        # イメージ未存在 → キャッシュビルドで作成する。
        logger.info("Container image '%s' not found; building...", image_name)
        return _exit_code(_run_build())
    return _exit_code(_build_with_expires(expires, image_name, inspect.stdout, dev_service))


def cmd_rebuild(expires: int = None, context: Optional[str] = None) -> int:
    """Rebuild project images honoring an expiry window (``build --expires=N`` synonym).

    ``devbase rebuild`` は ``devbase build --expires=7`` のシノニム (既定 7 日)。
    shell ラッパー (``bin/devbase`` の ``cmd_build``) を経由して devbase-base の
    2 段ビルドと期限判定を行う:

      - project が期限内 → 再ビルドしない (既存イメージを使用)
      - project が期限超過 + base 新しい → project のみ no-cache (base はキャッシュ)
      - project が期限超過 + base 古い/判定不能 → base も含めて no-cache

    ``devbase rebuild`` / ``devbase project rebuild [name]`` のエントリ。
    """
    if expires is None:
        expires = _image_max_age_days()
    _apply_context(context)
    logger.info("Rebuilding images (expires=%d days) from compose.yml ...", expires)
    return _build_resolved(expires=expires, no_cache=False)


# ---------------------------------------------------------------------------
# 内部関数
# ---------------------------------------------------------------------------

def _ensure_env_files() -> bool:
    """Check if .env files exist. If not, run env init command."""
    project_env = Path('.env')
    devbase_root = Path(os.environ.get('DEVBASE_ROOT', ''))
    if not devbase_root.is_dir():
        logger.error("DEVBASE_ROOT not set")
        return False
    devbase_root_env = devbase_root / '.env'

    # 機密が暗号化されていれば平文の .env は存在しない。ファイルの有無ではなく
    # 秘密ストアに設定があるかで判定しないと、移行済みの環境で毎回 env init が
    # 走ってしまう。
    #
    # SecretStore は注入と同じものを持ち回る (PLAN55)。作り直すとサーバ backend では
    # 認証と参照ごとの取得がもう 1 巡走る。同じインスタンスなら注入で取得済みの控えから
    # 返るので、ここはサーバへ行かない。
    #
    # グループ別の置き場 (layout: group) では、存在判定の参照にプロジェクトのグループを
    # 持たせる (PLAN56)。それ以外では group は None で、参照は今と同じになる。
    from devbase.env import runtime as _runtime
    from devbase.env.secret_store import SecretRef

    store = _runtime.store_for(devbase_root)
    project_name = _runtime.current_project_name(devbase_root)
    group = store.ref_group(project_name)
    has_global = store.exists(SecretRef.for_global(group=group))

    has_project = project_env.exists()
    if not has_project and project_name:
        has_project = store.exists(SecretRef.for_project(project_name, group=group))

    if has_project and has_global:
        return True

    missing_files = []
    if not has_project:
        missing_files.append("project .env")
    if not has_global:
        missing_files.append(f"devbase root .env ({devbase_root_env})")

    logger.info("Missing: %s", ', '.join(missing_files))
    logger.info("Running 'devbase env init' to create them...")

    # 片方が失敗しても、もう片方の作成は試みる
    success = True
    if not has_global:
        success = _initialize_global_env(devbase_root, group) and success
    if not has_project:
        success = _create_project_env(project_env) and success
    return success


def _initialize_global_env(devbase_root: Path, group: Optional[str]) -> bool:
    """子プロセスで `devbase env init` を走らせ、共通の env を作る。成否を返す。"""
    from devbase.env import runtime as _runtime

    logger.info("Creating devbase root .env...")
    child_env = {**os.environ, 'PYTHONPATH': str(devbase_root / 'lib')}
    # 子プロセスは cwd=$DEVBASE_ROOT で起動し、実行時のプロジェクトを持たない。グループを
    # 渡さないと $DEVBASE_ROOT/env のグループの共通の参照へ書き、親が読み直す参照と
    # 揃わない (PLAN56 決定 10)。layout: group でないときは渡さない
    init_argv = [sys.executable, '-m', 'devbase.cli', 'env', 'init']
    if group is not None:
        init_argv += ['--group', group]

    try:
        result = subprocess.run(
            init_argv,
            env=child_env,
            cwd=str(devbase_root),
            check=False
        )
        if result.returncode != 0:
            logger.error("Failed to create devbase root .env")
            return False
        return True
    except Exception as e:
        logger.error("Running env init for devbase root: %s", e)
        return False
    finally:
        # 書いたのは子プロセスで、持ち回っている SecretStore の控えは更新されない。
        # サーバ backend では最初の 404 が空として残り、そのまま起動すると env init が
        # 書いた共通機密が渡らない。終了コードによらず捨て、以後は現物を読み直す
        # (PLAN55 決定 5)。
        _runtime.release_store()


def _create_project_env(project_env: Path) -> bool:
    """空の project .env を作る。成否を返す。"""
    logger.info("Creating project .env...")
    try:
        project_env.touch()
        logger.info("Created empty project .env: %s", project_env)
        return True
    except Exception as e:
        logger.error("Failed to create project .env: %s", e)
        return False


_IMAGE_MAX_AGE_DAYS_DEFAULT = 7


def _image_max_age_days() -> int:
    """Threshold for triggering an image rebuild/pull.

    Override via the DEVBASE_IMAGE_MAX_AGE_DAYS environment variable.
    Falls back to the default on missing or malformed values.
    """
    return _env_non_negative_int(
        'DEVBASE_IMAGE_MAX_AGE_DAYS',
        _IMAGE_MAX_AGE_DAYS_DEFAULT,
    )


def _is_unknown_no_env_resolution(stderr: str | None) -> bool:
    """compose が ``--no-env-resolution`` を未知のオプションとして退けたかを返す。"""
    text = (stderr or '').lower()
    return 'unknown flag' in text and 'no-env-resolution' in text


def _compose_config_services(*, show_errors: bool = False,
                             resolve_env_files: bool = True) -> tuple[int, dict]:
    """``docker compose config --format json`` の (終了コード, services) を返す。

    ``config --format json`` を起動する唯一の関数 (PLAN65 決定 9)。非 0 なら services は空。
    JSON として読めなければ :class:`json.JSONDecodeError` を伝播する。
    ``show_errors=True`` なら、非 0 のとき compose の標準エラーをそのまま自分の標準エラーへ書く
    (構成を読めない理由を利用者へ届ける。#415)。既定では書かない。
    ``resolve_env_files=False`` なら ``--no-env-resolution`` を付け、サービスの ``env_file`` を
    読まない。``docker compose build`` と同じく、実行時用の ``.env`` がまだ無くても構成を読める
    (ビルドの前に Dockerfile の場所だけを得る入口が使う。#432)。
    このオプションは Docker Compose v2.35 からで、それより古い compose が未知のオプションとして
    退けたときは、オプションを外して 1 回だけ読み直す (#432)。
    """
    args = ['config', '--format', 'json']
    if not resolve_env_files:
        args.insert(1, '--no-env-resolution')
    result = docker_compose(args, check=False, capture_output=True)
    if (not resolve_env_files and result.returncode != 0
            and _is_unknown_no_env_resolution(result.stderr)):
        result = docker_compose(['config', '--format', 'json'],
                                check=False, capture_output=True)
    if result.returncode != 0:
        if show_errors and result.stderr:
            sys.stderr.write(result.stderr)
            if not result.stderr.endswith('\n'):
                sys.stderr.write('\n')
            sys.stderr.flush()
        return result.returncode, {}
    config = json.loads(result.stdout)
    return result.returncode, config.get('services', {})


def _dev_image_spec(services: dict, dev_service_name: str) -> tuple[dict, str, bool]:
    """dev サービスと、そのイメージ名・ビルド定義の有無を取り出す。"""
    dev_service = services.get(dev_service_name, {})
    image_name = dev_service.get('image', '')
    has_build = bool(dev_service.get('build'))
    return dev_service, image_name, has_build


def _ensure_images() -> bool:
    """Check that required container images exist and are fresh.

    Behavior (threshold = DEVBASE_IMAGE_MAX_AGE_DAYS or 7):
      - Image missing + has build: → run `devbase build`
      - Image missing + image-only (no build:) → run `docker pull`
      - Image present + has build: → run the shared expiry resolver
        (`devbase up` = `devbase rebuild` 相当, i07). Rebuild is gated by the
        project image 'Created' age:
          * younger than threshold → no rebuild (existing image kept)
          * >= threshold, base fresh → project no-cache, base cached
          * >= threshold, base stale/unknown → both no-cache
        Base image (`FROM devbase-*`) freshness is judged independently.
      - Image present + image-only + last-pull >= threshold days old
        → run `docker pull` (uses local touch-file mtime, since image
        'Created' reflects upstream build time and is not a meaningful
        local-freshness signal)
      - Otherwise: nothing to do

    Returns True on success or no-op, False on failure.
    """
    compose_file = Path('compose.yml')
    if not compose_file.exists():
        logger.warning("compose.yml not found, skipping image check")
        return True

    dev_service_name = get_dev_service_name()

    try:
        returncode, services = _compose_config_services()
        if returncode != 0:
            logger.info("Unable to check image status")
            logger.info("Running 'devbase container build' to ensure images exist...")
            return _run_build()

        dev_service, image_name, has_build = _dev_image_spec(services, dev_service_name)

        if not image_name:
            logger.warning("No image specified for %s service", dev_service_name)
            return True

        inspect = subprocess.run(
            ['docker', 'image', 'inspect', image_name],
            capture_output=True,
            text=True,
            check=False
        )

        if inspect.returncode != 0:
            return _fetch_missing_image(image_name, has_build)
        if not has_build:
            return _repull_if_stale(image_name)
        # build 定義あり + イメージ存在 → rebuild と同じ期限リゾルバへ委譲する
        # (devbase up = devbase rebuild 相当。i07 仕様統一)。
        return _build_with_expires(
            _image_max_age_days(), image_name, inspect.stdout, dev_service
        )

    except Exception as e:
        logger.warning("Error checking image: %s", e)
        logger.info("Attempting to build anyway...")
        return _run_build()


def _fetch_missing_image(image_name: str, has_build: bool) -> bool:
    """存在しないイメージを取得する: build 定義があればビルド、なければ pull。"""
    if has_build:
        logger.info("Container image '%s' not found", image_name)
        logger.info("Running 'devbase container build' to create it...")
        return _run_build()
    logger.info("Container image '%s' not found, pulling...", image_name)
    return _pull_and_mark(image_name)


def _repull_if_stale(image_name: str) -> bool:
    """image-only サービスの鮮度チェック: pull マーカーが閾値超過なら再 pull。

    Image-only services: use local touch-file mtime, since image 'Created'
    reflects upstream build time, not local pull time.
    """
    pull_age = _pull_age_days(image_name)
    if pull_age is None:
        # Pre-existing image with no marker (e.g., upgrade from a devbase
        # version without touch-file tracking). Bootstrap a marker now so
        # future runs can apply the threshold. We do not auto-pull here to
        # avoid surprising network calls on the first `up` after upgrade.
        logger.info(
            "First time tracking image '%s'; recording marker (no pull this run)",
            image_name
        )
        _mark_pulled(image_name)
        return True
    max_age = _image_max_age_days()
    if pull_age < max_age:
        return True
    logger.info(
        "Image '%s' last pulled %d days ago (>= %d days threshold), re-pulling...",
        image_name, pull_age, max_age
    )
    return _pull_and_mark(image_name)


def _build_with_expires(expires: int, image_name: str, inspect_json: str,
                        dev_service: dict) -> bool:
    """期限ウィンドウに従って build 定義のあるサービスを再ビルドする共通リゾルバ。

    ``devbase build --expires=N`` / ``devbase rebuild`` (= ``build --expires=7``) /
    ``devbase up`` の自動準備経路が共有する。project イメージの作成日で再ビルドの
    要否とキャッシュの扱いを切り替える:

      - project が ``expires`` 日未満 (または判定不能) → 再ビルドしない (既存
        イメージをそのまま使う)
      - project が ``expires`` 日以上 + base が閾値内 (新しい) → project のみ
        no-cache、base はキャッシュ利用 (``--project-no-cache``)
      - project が ``expires`` 日以上 + base が古い/判定不能 → base も含めて
        no-cache (``--no-cache``)

    base イメージ (``FROM devbase-*``) の作成日は project とは独立して判定する。
    """
    age_days = _get_image_age_days(inspect_json)
    if age_days is None or age_days < expires:
        if age_days is not None:
            logger.info(
                "Container image '%s' is %d days old (< %d days threshold); "
                "skipping rebuild (existing image is fresh)",
                image_name, age_days, expires
            )
        return True
    logger.info(
        "Container image '%s' is %d days old (>= %d days threshold)",
        image_name, age_days, expires
    )
    if _base_image_is_fresh(dev_service, expires):
        logger.info("Rebuilding project without cache (base is fresh)...")
        return _run_build(project_no_cache=True)
    logger.info("Rebuilding base and project without cache...")
    return _run_build(no_cache=True)


def _base_image_is_fresh(dev_service: dict, max_age: int) -> bool:
    """ベースイメージ (``FROM devbase-*``) が閾値内に作成されたものか判定する。

    True なら base は新しいため project だけ no-cache で再ビルドする。判定不能
    (ベース未検出 / inspect 失敗 / 日付解析失敗) の場合は False を返し、base も
    含めて no-cache で再ビルドする。
    """
    base_ref = _get_base_image_ref(dev_service)
    if not base_ref:
        return False
    age_days = _inspect_image_age(base_ref)
    if age_days is None:
        return False
    if age_days < max_age:
        logger.info(
            "Base image '%s' is %d days old (< %d days threshold)",
            base_ref, age_days, max_age
        )
        return True
    logger.info(
        "Base image '%s' is %d days old (>= %d days threshold)",
        base_ref, age_days, max_age
    )
    return False


def _get_base_image_ref(dev_service: dict) -> Optional[str]:
    """dev サービスの Dockerfile の ``FROM devbase-*`` から直の親イメージの参照を得る。

    例: ``FROM devbase-base:latest`` -> ``devbase-base:latest``
        ``FROM devbase-base``        -> ``devbase-base:latest`` (tag 補完)
    見つからない / 読めない場合は None。
    """
    # 場所は通常のビルドと同じ決め方に任せる (#415)
    df_path = project_dockerfile_path(dev_service)
    if df_path is None:
        return None
    try:
        text = df_path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None
    # 本文の読み (小文字の `from`・`--platform=...` を含む) は通常のビルドと同じ規則に任せる (#404)。
    return devbase_parent_ref(text)


def _pull_and_mark(image_name: str) -> bool:
    """docker pull を実行し、成功時は pull マーカーを更新する。"""
    ok = _run_pull(image_name)
    if ok:
        _mark_pulled(image_name)
    return ok


def _inspect_image_age(ref: str) -> Optional[int]:
    """Inspect an image and return its age in days, or None on failure."""
    inspect = subprocess.run(
        ['docker', 'image', 'inspect', ref],
        capture_output=True,
        text=True,
        check=False
    )
    if inspect.returncode != 0:
        return None
    return _get_image_age_days(inspect.stdout)


def _get_image_age_days(inspect_json: str) -> Optional[int]:
    """Return age of the inspected image in days, or None on failure."""
    try:
        data = json.loads(inspect_json)
        if not data:
            return None
        created = data[0].get('Created', '')
        if not created:
            return None
        # Docker's 'Created' is RFC3339 with nanoseconds, e.g.
        # '2024-01-15T10:30:00.123456789Z'. Python 3.10's fromisoformat does
        # not accept nanoseconds, so trim fractional seconds to 6 digits and
        # normalize 'Z' to '+00:00'.
        ts = re.sub(r'(\.\d{6})\d+', r'\1', created.replace('Z', '+00:00'))
        delta = datetime.now(timezone.utc) - datetime.fromisoformat(ts)
        return delta.days
    except Exception as e:
        logger.warning("Could not parse image creation date: %s", e)
        return None


def _run_build(no_cache: bool = False, project_no_cache: bool = False) -> bool:
    """Run the build command.

    no_cache=True rebuilds base and project without cache.
    project_no_cache=True rebuilds only the project image without cache.
    """
    devbase_root = Path(os.environ.get('DEVBASE_ROOT', ''))
    if not devbase_root.exists():
        logger.error("DEVBASE_ROOT not set")
        return False

    devbase_bin = devbase_root / 'bin' / 'devbase'
    if not devbase_bin.exists():
        logger.error("devbase command not found at %s", devbase_bin)
        return False

    cmd = ['bash', str(devbase_bin), 'build']
    # 確定済みの context は引数で渡す (PLAN52 決定 10)。bin/devbase は起動時に env を
    # 読み直し、Python 側は .env の機密を注入するため、環境変数で渡した値は同名キーに
    # 負ける。引数なら build) 分岐が最優先で解決する。
    active = docker_context.active_target()
    if active is not None and active.context:
        cmd.extend(['--context', active.context])
    if project_no_cache:
        cmd.append('--project-no-cache')
    elif no_cache:
        cmd.append('--no-cache')

    try:
        result = subprocess.run(cmd, check=False)
        return result.returncode == 0
    except Exception as e:
        logger.error("Running build: %s", e)
        return False


def _run_pull(image_name: str) -> bool:
    """docker pull the specified public image."""
    try:
        result = subprocess.run(
            ['docker', 'pull', image_name],
            check=False
        )
        return result.returncode == 0
    except Exception as e:
        logger.error("Pulling image '%s': %s", image_name, e)
        return False


def _pull_marker_path(image_name: str) -> Optional[Path]:
    """Path of the touch-file recording the last pull time of `image_name`.

    Filename format: ``<sanitized>--<sha12>`` to keep the human-readable part
    while preventing collisions between distinct image references that
    sanitize to the same string (e.g., ``a/b:c`` vs ``a_b/c``).

    Returns None when DEVBASE_ROOT is not set so callers can no-op safely.
    """
    devbase_root = os.environ.get('DEVBASE_ROOT')
    if not devbase_root:
        return None
    sanitized = re.sub(r'[^A-Za-z0-9._-]', '_', image_name)[:60]
    digest = hashlib.sha256(image_name.encode('utf-8')).hexdigest()[:12]
    return Path(devbase_root) / '.cache' / 'pulls' / f'{sanitized}--{digest}'


def _pull_age_days(image_name: str) -> Optional[int]:
    """Days since the last successful pull of `image_name`. None if never.

    Negative ages (clock skew or future-dated marker) are clamped to 0 with
    a warning so they do not silently suppress refresh forever.
    """
    marker = _pull_marker_path(image_name)
    if marker is None or not marker.exists():
        return None
    delta = time.time() - marker.stat().st_mtime
    if delta < 0:
        logger.warning(
            "Pull marker for '%s' has a future mtime (clock skew?); treating as 0 days",
            image_name
        )
        return 0
    return int(delta / 86400)


def _mark_pulled(image_name: str) -> None:
    """Touch the marker file to record a successful pull."""
    marker = _pull_marker_path(image_name)
    if marker is None:
        return
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
    except OSError as e:
        logger.warning("Could not write pull marker for '%s': %s", image_name, e)
