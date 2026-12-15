"""Docker Compose file generation for scaled deployments"""

import copy
import hashlib
import os
import re
import subprocess
import yaml
from dataclasses import dataclass
from pathlib import Path
from typing import (
    Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Set, Tuple,
)

from devbase.env import compose_migrate, gcp_auth, keys
from devbase.errors import DockerError
from devbase.log import get_logger
from devbase.utils.config import get_project_name

from . import bind_mounts
from .manager import (
    CONTAINER_HOME,
    STATE_TARGET,
    VSCODE_BIN_TARGET,
    VSCODE_CACHE_TARGET,
    VSCODE_CACHE_VOLUME,
    VSCODE_SERVER_TARGET,
    VSCODE_SERVER_VOLUME,
    get_ai_volume_for_index,
    get_group_volume,
    get_state_volume_for_index,
    get_work_volume_for_index,
    resolve_account_group,
)

logger = get_logger(__name__)

# 旧 /home/ubuntu マウントは非推奨のため scale 生成時に除去する
_DEPRECATED_TARGET = CONTAINER_HOME

#: NDF の状態の置き場 (#574)。状態のボリュームはプロジェクトとインスタンスごとなので、
#: その中にプロジェクト名で分けたディレクトリは要らない
NDF_STATE_HOME = 'NDF_STATE_HOME'
NDF_STATE_HOME_DIR = f'{STATE_TARGET}/ndf'

# ホスト名を持たないネットワークの形 (#574)。ホストか別のコンテナの名前空間を使い、
# hostname を書くと Docker が退ける
_SHARED_UTS_NETWORK_MODES = ('host', 'container:', 'service:')
#: ホスト名の長さの上限 (DNS のラベルの上限。#574)
HOSTNAME_MAX_LENGTH = 63
#: 長いホスト名を短くするときに、元のプロジェクト名から足す要約の桁数
_HOSTNAME_DIGEST_LENGTH = 8
#: ホスト名に足す docker のホストの要約の桁数 (#574)
_HOST_ID_DIGEST_LENGTH = 8
#: docker info の待ち時間上限 (秒)
_DOCKER_INFO_TIMEOUT = 10

# VS Code Server の置き場 (PLAN36 / #463)。本体 (bin/) だけを全コンテナ共通の
# named volume に置く。コンテナの書き込みレイヤに置くと devbase up のたびに
# 215MB の再ダウンロードが走る。extensions/・data/ などは書き込みレイヤに残す。
# パス (VSCODE_SERVER_TARGET・VSCODE_BIN_TARGET) は manager に置く。
#
# Dev Containers の共有の置き場 (#507) は名前 "vscode" のボリュームを /vscode に付ける。
# 付いていると Dev Containers は拡張のキャッシュを手元の端末でなくその中に持ち、
# 別の CPU 向けの拡張が手元を介して送られなくなる。


def get_dev_service_name() -> str:
    """開発サービス名を返す。``DEV_SERVICE_NAME`` が未設定か空なら ``dev``

    ``bin/devbase`` の ``${DEV_SERVICE_NAME:-dev}`` と同じ読み方にする。空白だけの値は
    空として扱わず、そのまま返す。
    """
    return os.environ.get('DEV_SERVICE_NAME') or 'dev'


def _rewrite_depends_on(
    service_config: Dict[str, Any],
    dev_service_name: str,
    scale: int,
) -> None:
    """Rewrite `depends_on: <dev>` references to scaled instances (dev-1, ..., dev-N).

    Supports both list form (`depends_on: [dev, mysql]`) and map form
    (`depends_on: {dev: {condition: service_healthy}}`). For scale > 1 a
    single `dev` reference is expanded to every dev-i instance so that the
    dependent service waits for all of them.
    """
    deps = service_config.get('depends_on')
    if not deps:
        return

    instance_names = [f"{dev_service_name}-{i}" for i in range(1, scale + 1)]

    if isinstance(deps, list):
        service_config['depends_on'] = [
            name
            for dep in deps
            for name in (instance_names if dep == dev_service_name else [dep])
        ]
    elif isinstance(deps, dict) and dev_service_name in deps:
        condition = deps.pop(dev_service_name)
        for name in instance_names:
            deps[name] = copy.deepcopy(condition)


def _volume_target(vol: Any) -> Optional[str]:
    """Return the mount target of a volume entry (string / dict form), or None."""
    if isinstance(vol, str):
        parts = vol.split(':')
        return parts[1] if len(parts) >= 2 else None
    if isinstance(vol, dict):
        return vol.get('target')
    return None


def _declares_target(service: Mapping[str, Any], target: str) -> bool:
    """サービスが ``target`` へのマウントを自分で書いているか。"""
    return any(
        _volume_target(vol) == target
        for vol in (service.get('volumes') or [])
    )


def _replace_volume_source(vol: Any, source: str, target: str) -> Any:
    """1 つのマウントの source を ``source`` へ差し替えた項目を返す。

    文字列の形はオプションを残して作り直し、dict の形はその場で書き換えて同じものを返す。
    """
    if isinstance(vol, str):
        # String format: "source:target" or "source:target:options"
        parts = vol.split(':')
        options = f":{parts[2]}" if len(parts) >= 3 else ""
        return f"{source}:{target}{options}"
    # Dict format: {type, source, target}
    vol['source'] = source
    vol['type'] = 'volume'
    return vol


def _replace_volumes_for_instance(
    volumes: list, ai_volume: str, work_volume: str, group_volume: str,
    vscode_volume: Optional[str] = None,
    vscode_cache_volume: Optional[str] = None,
    state_volume: Optional[str] = None,
) -> list:
    """Replace volume mounts in a service's volumes list for a specific instance.

    /home/ubuntu mounts are skipped (deprecated).
    /persistent/ai is mapped to ai_volume (shared by every container).
    /persistent/group is mapped to group_volume (shared within the account group).
    /work is mapped to work_volume.
    /persistent/state is mapped to state_volume (per instance, #574) when given.

    ``vscode_volume`` は ``~/.vscode-server/bin`` へ足すボリューム (#463)。
    上の 3 つと違って**差し替えではなく追加**で、プロジェクトが同じマウント先を
    書いている場合は呼び出し側が ``None`` を渡して手を出さない。
    ``vscode_cache_volume`` は ``/vscode`` へ足す Dev Containers の共有の置き場
    (#507) で、扱いは ``vscode_volume`` と同じ。
    """
    replacements = {
        '/persistent/ai': ai_volume,
        '/persistent/group': group_volume,
        '/work': work_volume,
    }
    if state_volume:
        replacements[STATE_TARGET] = state_volume
    replaced_targets = set()
    new_volumes = []

    for vol in volumes:
        target = _volume_target(vol)
        if target == _DEPRECATED_TARGET:
            continue
        source = replacements.get(target)
        if source is None:
            new_volumes.append(vol)
            continue
        replaced_targets.add(target)
        new_volumes.append(_replace_volume_source(vol, source, target))

    # Add missing mounts
    new_volumes.extend(
        f"{source}:{target}"
        for target, source in replacements.items()
        if target not in replaced_targets
    )
    if vscode_volume:
        new_volumes.append(f"{vscode_volume}:{VSCODE_BIN_TARGET}")
    if vscode_cache_volume:
        new_volumes.append(f"{vscode_cache_volume}:{VSCODE_CACHE_TARGET}")
    return new_volumes


def _build_volumes_section(
    config: dict, scale: int, group_volume: str,
    vscode_volume: Optional[str] = None,
    vscode_cache_volume: Optional[str] = None,
    *, project_name: str,
) -> dict:
    """Build the volumes section for a scaled compose file."""
    # Copy original volumes (mysql, valkey, etc.) from config
    volumes: Dict[str, Any] = {
        vol_name: copy.deepcopy(vol_config) if vol_config else {}
        for vol_name, vol_config in config.get('volumes', {}).items()
    }

    # Add shared home volume (devbase_home_ubuntu) once for all instances
    volumes[get_ai_volume_for_index(1)] = {'external': True}

    # Add the account group volume (devbase_home_<group>), shared by every
    # container of the group (PLAN39)
    volumes[group_volume] = {'external': True}

    # Add work volumes for each dev instance (external)
    for i in range(1, scale + 1):
        volumes[get_work_volume_for_index(i)] = {'external': True}
        volumes[get_state_volume_for_index(i, project_name)] = {'external': True}

    # Add the VS Code Server binary volume (#463). 実際にマウントするときだけ
    # 宣言する。external は実体の存在を要求するため、使わない名前を書くと起動が落ちる。
    if vscode_volume:
        volumes[vscode_volume] = {'external': True}

    # Add the Dev Containers cache volume (#507). 宣言の扱いは上と同じ。
    if vscode_cache_volume:
        volumes[vscode_cache_volume] = {'external': True}

    return volumes


def _build_networks_section(config: dict) -> dict:
    """Build the networks section for a scaled compose file."""
    if 'networks' in config:
        return config['networks']
    return {'net': {'driver': 'bridge'}}


def _load_compose_config(compose_file: Path) -> dict:
    """Read and parse the base compose file.

    docker compose config を使わず直接読むのは、環境変数 (secrets を含み得る) の
    展開を避けるため。
    """
    if not compose_file.exists():
        raise FileNotFoundError(f"Compose file not found: {compose_file}")
    try:
        with open(compose_file, 'r') as f:
            return yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise DockerError(f"Failed to parse compose file: {e}")


def _env_shape(existing: Any) -> str:
    """environment の表現形式 ('none' / 'dict' / 'list' / 'other') を判定する。"""
    if existing is None:
        return 'none'
    if isinstance(existing, dict):
        return 'dict'
    if isinstance(existing, list):
        return 'list'
    return 'other'


def _env_item_name(item: Any) -> Optional[str]:
    """list 形式の environment 項目からキー名を取り出す (非文字列なら None)。"""
    if isinstance(item, str):
        return item.split('=', 1)[0].strip()
    return None


def _iter_env_names(existing: Any) -> Iterator[str]:
    """environment (dict または list 形式) に定義されているキー名を列挙する。"""
    shape = _env_shape(existing)
    if shape == 'dict':
        for name in existing:
            yield str(name)
    elif shape == 'list':
        for item in existing:
            name = _env_item_name(item)
            if name is not None:
                yield name


def _without_env_names(existing: Any, names: Set[str]) -> Any:
    """dict / list 形式の environment から ``names`` のキーを除いた写しを返す。

    元の形を保つ。list 形式でキー名を取り出せない項目 (非文字列) は残す。
    """
    if _env_shape(existing) == 'dict':
        return {k: v for k, v in existing.items() if k not in names}
    return [item for item in existing if _env_item_name(item) not in names]


def _mask_env_none(existing: Any, secrets: List[str], secret_set: Set[str]) -> Optional[list]:
    """元から environment が無ければ、機密が無い限り作らない (``None`` = 作らない)。"""
    return list(secrets) if secrets else None


def _mask_env_dict(existing: dict, secrets: List[str], secret_set: Set[str]) -> dict:
    """map 形式: 機密キーの値を ``None`` にし、無い機密キーを足す。"""
    masked = {
        key: (None if key in secret_set else value)
        for key, value in existing.items()
    }
    for name in secrets:
        masked.setdefault(name, None)
    return masked


def _mask_env_list(existing: list, secrets: List[str], secret_set: Set[str]) -> list:
    """list 形式: 機密キーを裸のキー名にし、無い機密キーを末尾へ足す。"""
    masked_list = []
    listed = set()
    for item in existing:
        name = _env_item_name(item)
        if name is None:
            masked_list.append(item)
            continue
        listed.add(name)
        # 機密キーは `KEY=value` でも `KEY` でも、値なし参照に揃える
        masked_list.append(name if name in secret_set else item)
    masked_list.extend(name for name in secrets if name not in listed)
    return masked_list


def _mask_env_other(existing: Any, secrets: List[str], secret_set: Set[str]) -> list:
    """map / list 以外は Compose が受け付けない書き方。

    手掛かりを残しつつ、機密が渡らない事故を避けるため名前の列挙で置き換える。
    """
    logger.warning(
        "environment の形式 (%s) を解釈できないため、機密の変数名の列挙で"
        "置き換えます", type(existing).__name__)
    return list(secrets)


#: ``_env_shape`` の形 → 伏せた environment を返す関数
_ENV_MASKERS = {
    'none': _mask_env_none,
    'dict': _mask_env_dict,
    'list': _mask_env_list,
    'other': _mask_env_other,
}


def _mask_secret_environment(
    service: dict, secret_env_names: Sequence[str],
) -> None:
    """機密キーだけを「値なしの参照」へ置き換える (それ以外の値は残す)。

    以前は ``environment`` を丸ごと落としていたが、それでは元の ``compose.yml``
    が持つ**非機密の固定値や機能フラグ**まで消え、スケールした途端に生成コンテナ
    の挙動が変わってしまう。生成ファイルに残してはいけないのは機密の値だけなので、
    ``secret_env_names`` に挙がったキーに限って値を落とし、devbase 自身の環境変数
    から解決させる書き方へ置き換える (plan35 §4.3)。

    元の記法は尊重する。map 形式なら値を ``None`` にした map (Compose は ``KEY:``
    を「実行プロセスの環境変数から解決」と解釈する)、list 形式なら裸のキー名を
    並べた list として出力する。形ごとの処理は ``_ENV_MASKERS`` にある。
    """
    # 重複を除きつつ、指定された順序は保つ
    secrets = list(dict.fromkeys(secret_env_names))
    existing = service.get('environment')
    masked = _ENV_MASKERS[_env_shape(existing)](existing, secrets, set(secrets))
    if masked is not None:
        service['environment'] = masked


def _service_env_names(service: dict) -> List[str]:
    """service の ``environment`` に書かれているキー名を読む。

    map 記法 (``KEY: VALUE``) と list 記法 (``KEY=VALUE`` / 名前参照のみ) の
    両方を扱う。除外集合を組み立てるとき、``compose.yml`` の直書きも候補に
    含めるために要る。env や機密の列挙だけを見ていると、直書きされた別
    プロファイルの鍵を外し損ねる (issue #134)。
    """
    return list(_iter_env_names(service.get('environment')))


def _drop_env_names(service: dict, names: Iterable[str]) -> None:
    """service の ``environment`` から指定キーを**丸ごと**取り除く。

    値を落として名前だけ残す :func:`_mask_secret_environment` と違い、名前ごと
    消す。ADC 用 (PLAN39): ``GOOGLE_APPLICATION_CREDENTIALS`` が実在しない
    ファイルを指していると、ADC はユーザー認証へフォールバックせず
    ``DefaultCredentialsError`` で落ちるため、「値が空」でも「値なし参照」でも
    足りず、**渡さない**しかない。

    機密の列挙 (:func:`gcp_auth.dev_excluded_env_names`) を絞るだけでは、元の
    ``compose.yml`` の ``environment`` に直書き・名前参照されたキーが生成物に
    残り、鍵の実体もそこから漏れる (issue #134)。map / list の両記法を扱い、
    空になった ``environment`` は消す。
    """
    drop = set(names)
    if not drop:
        return
    existing = service.get('environment')
    if _env_shape(existing) not in ('dict', 'list'):
        # None や解釈できない形式には触らない (警告は mask 側で出している)
        return
    kept = _without_env_names(existing, drop)

    if kept:
        service['environment'] = kept
    else:
        service.pop('environment', None)


class _SecretNames:
    """機密の変数名を**由来別**に保持し、参照種別に応じた部分集合を切り出す。

    共通機密 (``$DEVBASE_ROOT/.env``) 由来とプロジェクト機密
    (``projects/<name>/.env``) 由来を分けて持つのは、サービスごとに「元々
    ``env_file`` で参照していた由来のキーだけ」を列挙するため。全件をまとめて
    渡すと、共通設定だけを読んでいた ``db`` のようなサービスにプロジェクト固有
    のトークンまで届き、元の構成より機密の範囲が広がってしまう。

    由来の内訳が分からない場合 (``global_names`` / ``project_names`` が
    ``None``) は、全キーが両方の由来を持つものとして扱う。従来どおりの動作へ
    落ちるだけで、渡し先が狭まって起動できなくなる事故は起こさない。

    既知の限界: 同じキーが共通機密とプロジェクト機密の**両方**にある場合、
    Compose は値を devbase 自身の環境変数から解決するため、実際に渡る値は
    合成後の 1 つ (プロジェクト側が優先) に決まる。したがって共通側だけを参照
    していたサービスにもプロジェクト側の値が渡る。サービスごとに違う値を渡す
    には生成ファイルへ値を書き込むしかなく、それは「生成物に機密の値を残さない」
    という本方式の前提と矛盾するため受け入れる (plan35 §7)。
    """

    def __init__(
        self,
        all_names: Sequence[str] = (),
        global_names: Optional[Sequence[str]] = None,
        project_names: Optional[Sequence[str]] = None,
        dev_excluded: Iterable[str] = (),
    ) -> None:
        self._dev_excluded = set(dev_excluded)
        split_known = global_names is not None or project_names is not None
        globals_ = list(global_names or ())
        projects = list(project_names or ())
        # 重複を除きつつ、呼び出し側が渡した順序は保つ
        self.all: List[str] = list(dict.fromkeys(
            [*all_names, *globals_, *projects]))
        if split_known:
            self._by_target = {
                compose_migrate.TARGET_GLOBAL: set(globals_),
                compose_migrate.TARGET_PROJECT: set(projects),
            }
        else:
            everything = set(self.all)
            self._by_target = {
                compose_migrate.TARGET_GLOBAL: everything,
                compose_migrate.TARGET_PROJECT: everything,
            }

    @property
    def for_dev(self) -> List[str]:
        """dev インスタンスへ渡す列挙 (``dev_excluded`` を除いたもの)。

        除外を dev だけに効かせる。非 dev サービスは :meth:`for_targets` 経由で、
        元々 ``env_file`` で参照していた由来のキーを受け取り続ける。
        """
        return [name for name in self.all if name not in self._dev_excluded]

    def for_targets(self, targets: Iterable[str]) -> List[str]:
        """指定の参照種別に由来するキーだけを、全体と同じ順序で返す"""
        allowed: Set[str] = set()
        for target in targets:
            allowed |= self._by_target.get(target, set())
        return [name for name in self.all if name in allowed]


def _apply_dev_environment(service: dict, extra: Mapping[str, str]) -> None:
    """dev サービスへ devbase 由来の環境変数を載せる (PLAN32: clone プラン等)。

    ``environment`` は辞書形と ``KEY=VALUE`` のリスト形の両方が使われるため、
    元の形を保ったまま追記する。同名キーは devbase 側の値で上書きする
    (clone プランはプロジェクト設定から毎回生成される正のため)。
    """
    if not extra:
        return

    existing = service.get('environment')
    shape = _env_shape(existing)

    if shape == 'dict':
        existing.update(extra)
        return
    if shape == 'list':
        kept = _without_env_names(existing, set(extra))
        service['environment'] = kept + [f"{k}={v}" for k, v in extra.items()]
        return
    if shape == 'none':
        service['environment'] = dict(extra)
        return

    logger.warning(
        "environment の形式 (%s) を解釈できないため、devbase の環境変数を "
        "追記できませんでした", type(existing).__name__)


#: コンテナからホストを指す名前と、Linux の Docker でそれを引けるようにする行 (#295)
HOST_GATEWAY_NAME = 'host.docker.internal'
HOST_GATEWAY_ENTRY = f'{HOST_GATEWAY_NAME}:host-gateway'


def _extra_host_names(existing: Any) -> Set[str]:
    """``extra_hosts`` (リスト形 ``name:ip`` / ``name=ip`` と辞書形) に書かれた名前。"""
    if isinstance(existing, dict):
        return {str(name) for name in existing}
    names: Set[str] = set()
    if isinstance(existing, list):
        for item in existing:
            if isinstance(item, str):
                names.add(re.split(r'[:=]', item, maxsplit=1)[0].strip())
    return names


def _add_host_gateway(service: dict) -> None:
    """dev のインスタンスへ ``host.docker.internal:host-gateway`` を、元の形を保って足す。

    元の ``extra_hosts`` が既に ``host.docker.internal`` を持てば足さない (利用者の指定を
    尊重する)。解釈できない形なら触らない。
    """
    existing = service.get('extra_hosts')
    if HOST_GATEWAY_NAME in _extra_host_names(existing):
        return
    if existing is None:
        service['extra_hosts'] = [HOST_GATEWAY_ENTRY]
    elif isinstance(existing, list):
        existing.append(HOST_GATEWAY_ENTRY)
    elif isinstance(existing, dict):
        existing[HOST_GATEWAY_NAME] = 'host-gateway'
    else:
        logger.warning(
            "extra_hosts の形式 (%s) を解釈できないため、%s を足せませんでした",
            type(existing).__name__, HOST_GATEWAY_ENTRY)


#: dev のインスタンスで user namespace を作れるようにする security_opt (#534)。
#: Docker の既定の seccomp と AppArmor は user namespace の作成と、その中の mount を止める。
#: プロジェクトが同じ種類を compose.yml に書いていれば、その種類は足さない。devbase の追加を
#: 断るプロジェクトは ``seccomp=builtin`` と ``apparmor=docker-default`` (Docker の既定) を書く。
USERNS_SECURITY_OPT = ('seccomp=unconfined', 'apparmor=unconfined')


def _security_opt_kind(item: str) -> str:
    """``security_opt`` の 1 項目の種類。

    種類は Docker CLI・Compose と同じく、最初の ``=`` より前、``=`` が無ければ最初の ``:``
    より前、どちらも無ければ項目そのものである。
    """
    separator = '=' if '=' in item else ':'
    return item.split(separator, 1)[0].strip()


def _security_opt_kinds(existing: list) -> Set[str]:
    """``security_opt`` のリストに書かれた種類。文字列でない項目は飛ばす。"""
    return {_security_opt_kind(item) for item in existing if isinstance(item, str)}


def _add_userns_security_opt(service: dict) -> None:
    """dev サービスへ、書かれていない種類の ``USERNS_SECURITY_OPT`` を後ろへ足す (#534)。

    複製する前の dev サービスに 1 回だけ当て、結果を各 dev のインスタンスへ写す。

    元の項目の順と値は変えない。リストでない形は触らずに警告を 1 行出す。

    足す種類があるのに ``extends`` を持つサービスにも足さず、警告を 1 行出す。生成物には
    ``extends`` が残り、Compose は継承元の項目の後ろへ dev の項目を並べる。同じ種類は後の値が
    効くため、足すと継承元の制限が外れる。継承元に何が書かれているかはここでは分からない。
    """
    existing = service.get('security_opt')
    if existing is not None and not isinstance(existing, list):
        logger.warning(
            "security_opt の形式 (%s) を解釈できないため、%s を足せませんでした",
            type(existing).__name__, ' と '.join(USERNS_SECURITY_OPT))
        return
    kinds = _security_opt_kinds(existing or [])
    missing = [item for item in USERNS_SECURITY_OPT if _security_opt_kind(item) not in kinds]
    if not missing:
        return
    if 'extends' in service:
        logger.warning(
            "dev サービスに extends があり、継承元の security_opt を確かめられないため、"
            "%s を足していません。必要な値は dev サービスの security_opt に直接書いてください",
            ' と '.join(missing))
        return
    service['security_opt'] = [*(existing or []), *missing]


def _apply_host_gateway(service: dict, environment: Mapping[str, str]) -> None:
    """コンテナからホストの loopback へ届かせる設定を dev のインスタンスへ当てる (#295)。

    ``network_mode: host`` の dev サービスは loopback がそのまま届き、``extra_hosts`` も
    使えないため、何もしない (``dev_environment`` の元の値が残る)。
    """
    if not environment:
        return
    if service.get('network_mode') == 'host':
        return
    _apply_dev_environment(service, environment)
    _add_host_gateway(service)


@dataclass(frozen=True)
class _DevInstanceSpec:
    """dev の各インスタンスへ同じ形で当てる設定の組。

    ``group_volume`` はグループのホームのボリューム名。``project_name`` は状態のボリューム名と
    固定するホスト名に入れるプロジェクト名、``host_id`` は固定するホスト名に要約を入れる docker の
    daemon の ID (#574)。``dev_environment`` は
    devbase 由来の環境変数、``vscode_volume`` は VS Code Server のボリューム名
    (#463)、``vscode_cache_volume`` は Dev Containers の共有の置き場 (#507)、``host_gateway_environment`` はホストの loopback へ届かせるための
    上書き (#295)。
    """

    group_volume: str
    project_name: str
    host_id: Optional[str] = None
    dev_environment: Optional[Mapping[str, str]] = None
    vscode_volume: Optional[str] = None
    vscode_cache_volume: Optional[str] = None
    host_gateway_environment: Optional[Mapping[str, str]] = None


def _build_dev_instance(
    dev_service: dict, dev_service_name: str, index: int,
    spec: _DevInstanceSpec,
    secret_env_names: Sequence[str] = (),
) -> dict:
    """Build the service definition for one scaled dev instance (dev-<index>)."""
    service = copy.deepcopy(dev_service)
    service['container_name'] = f"${{COMPOSE_PROJECT_NAME}}-{dev_service_name}-{index}"
    hostname = fixed_hostname(spec.project_name, dev_service_name, index, spec.host_id)
    if spec.host_id and hostname is None:
        logger.warning(
            "開発サービス名が長く、ホスト名を %d 文字に収められないため固定しません"
            " (作り直すとホスト名が変わります)", HOSTNAME_MAX_LENGTH)
    _set_fixed_hostname(service, hostname)

    # Insert tini as PID 1 so orphaned children are reaped (no zombies).
    # setdefault keeps an explicit `init: false` if the project set one.
    service.setdefault('init', True)

    _mask_secret_environment(service, secret_env_names)
    # 機密の伏せ字化のあとに載せる。devbase 由来の値 (clone プラン等) は機密では
    # なく、そのままコンテナへ渡す必要があるため。
    _apply_dev_environment(service, spec.dev_environment or {})
    _apply_host_gateway(service, spec.host_gateway_environment or {})

    # Update volume mounts for /persistent/ai and /work
    ai_volume = get_ai_volume_for_index(index)
    work_volume = get_work_volume_for_index(index)
    service['volumes'] = _replace_volumes_for_instance(
        service.get('volumes', []), ai_volume, work_volume, spec.group_volume,
        spec.vscode_volume, spec.vscode_cache_volume,
        get_state_volume_for_index(index, spec.project_name),
    )

    return service


def docker_host_id() -> Optional[str]:
    """今の docker の接続先 (daemon) の ID (#574)。読めなければ ``None``。

    ``docker info`` の ``ID`` は daemon ごとに違い、コンテナを作り直しても変わらない。
    devbase は compose を生成する前に docker の接続先 (context) を環境へ反映するので、
    リモートの docker でも、コンテナを動かす側の daemon の ID を読む。
    """
    try:
        result = subprocess.run(
            ['docker', 'info', '--format', '{{.ID}}'],
            capture_output=True, text=True, timeout=_DOCKER_INFO_TIMEOUT, check=False,
        )
    except (OSError, subprocess.SubprocessError) as e:
        logger.debug("docker info を読めませんでした: %s", e)
        return None
    host_id = (result.stdout or '').strip()
    if result.returncode != 0 or not host_id or host_id == '<no value>':
        return None
    return host_id


def fixed_hostname(project_name: str, dev_service_name: str, index: int,
                   host_id: Optional[str]) -> Optional[str]:
    """dev のインスタンスに固定するホスト名 (#574)。

    ``<プロジェクト名>-<ホストの要約>-<開発サービス名>-<index>``。ホストの要約は docker の
    daemon の ID (``host_id``) の sha256 の先頭 8 桁で、同じリポジトリを別の端末や別の docker
    の接続先で立ち上げた dev とホスト名が重ならない (NDF はマシンをホスト名で見分けるため、
    重なると別のマシンのロックを自分のものと見る)。``host_id`` が無ければ ``None``
    (ホスト名を書かず、コンテナ ID のまま)。

    63 文字を超えるときはプロジェクト名を前から切り詰め、元のプロジェクト名の sha256 の
    先頭 8 桁を挟んで 63 文字に収める (``<切り詰めた名前>-<8 桁>-<ホストの要約>-<開発サービス名>-<index>``)。
    切り詰めても同じ入力から同じ名前になり、前だけが同じ別のプロジェクトとは要約で分かれる。
    プロジェクト名を 1 文字も残せないほど開発サービス名が長いときは ``None``。
    """
    if not host_id:
        return None
    host_digest = hashlib.sha256(host_id.encode()).hexdigest()[:_HOST_ID_DIGEST_LENGTH]
    suffix = f"-{host_digest}-{dev_service_name}-{index}"
    hostname = f"{project_name}{suffix}"
    if len(hostname) <= HOSTNAME_MAX_LENGTH:
        return hostname
    digest = hashlib.sha256(project_name.encode()).hexdigest()[:_HOSTNAME_DIGEST_LENGTH]
    head_length = HOSTNAME_MAX_LENGTH - len(suffix) - len(digest) - 1
    head = project_name[:max(head_length, 0)].rstrip('-_.')
    if not head:
        return None
    return f"{head}-{digest}{suffix}"


def _set_fixed_hostname(service: dict, hostname: Optional[str]) -> None:
    """ホスト名を :func:`fixed_hostname` の名前に固定する (#574)。

    書かないとコンテナ ID になり、作り直すと変わる。NDF はマシンをホスト名で見分けるため、
    変わると前のコンテナが掛けたロックを別のマシンのものとして期限まで待つ。
    ホストか別のコンテナのネットワークを使う dev には書かない (Docker が退ける)。
    ``hostname`` が ``None`` (docker のホストの ID を読めない・63 文字に収められない) なら
    書かない (警告は呼ぶ側が出す)。
    """
    network_mode = str(service.get('network_mode') or '')
    if network_mode.startswith(_SHARED_UTS_NETWORK_MODES):
        return
    if hostname is None:
        return
    service['hostname'] = hostname


def _build_scaled_services(
    services: dict, dev_service: dict, dev_service_name: str, scale: int,
    spec: _DevInstanceSpec,
    secret_names: Optional[_SecretNames] = None,
    secret_services: Optional[Mapping[str, Set[str]]] = None,
) -> dict:
    """Build the services section: non-dev services + dev-1..dev-N instances.

    ``secret_services`` は「サービス名 → 元々参照していた機密の種別
    (``TARGET_GLOBAL`` / ``TARGET_PROJECT``)」の対応。
    """
    scaled_services = {}
    secret_names = secret_names if secret_names is not None else _SecretNames()
    receivers = dict(secret_services or {})

    # Copy non-dev services (mysql, valkey, etc.) — rewriting any
    # `depends_on: <dev>` reference to the scaled instances (dev-1..N) so
    # service_healthy chains keep working after dev is renamed.
    for service_name, service_config in services.items():
        if service_name == dev_service_name:
            continue
        copied = copy.deepcopy(service_config)
        _rewrite_depends_on(copied, dev_service_name, scale)
        # Insert tini as PID 1 so orphaned children are reaped (no zombies).
        # setdefault keeps an explicit `init: false` if the project set one.
        copied.setdefault('init', True)
        # 元々機密ファイルを env_file で参照していたサービスにだけ機密を渡す。
        # 参照が外れたあと dev だけに渡すと、DB パスワードを読んでいた db の
        # ような非 dev サービスが値を受け取れず起動に失敗する。逆に参照を
        # 持たないサービスへ注入すると、元の構成に無い変数を勝手に増やす。
        #
        # さらに、渡すのは**そのサービスが参照していた由来のキーだけ**に絞る。
        # 共通設定 (${DEVBASE_ROOT}/.env) だけを読んでいたサービスへプロジェクト
        # 固有のトークンまで列挙するのは、元の構成に無かった機密を渡すことに
        # なり、範囲の拡大にあたる。
        targets = receivers.get(service_name)
        if targets:
            _mask_secret_environment(copied, secret_names.for_targets(targets))
        scaled_services[service_name] = copied

    # codex のサンドボックスなど user namespace を作る道具を動かす (#534)。dev 以外のサービスには
    # 足さない。どのインスタンスにも同じ結果になるので、複製の前に 1 回だけ当て、警告も 1 行にする。
    dev_service = copy.deepcopy(dev_service)
    _add_userns_security_opt(dev_service)

    # dev サービスは従来どおり全件 (共通 + プロジェクト) を対象にする。
    # devbase 自身が機密を注入する前提のサービスであり、env_file を書いていない
    # 構成でも両方の機密を必要とする。
    for i in range(1, scale + 1):
        scaled_services[f'{dev_service_name}-{i}'] = _build_dev_instance(
            dev_service, dev_service_name, i, spec,
            secret_names.for_dev,
        )
    return scaled_services


def _env_file_ref(entry: Any) -> Optional[str]:
    """``env_file`` の 1 エントリから参照先の文字列を取り出す (短縮形 / dict 形)"""
    if isinstance(entry, dict):
        entry = entry.get('path')
    return entry if isinstance(entry, str) else None


def _resolve_env_file_path(entry: Any, base_dir: Path) -> Optional[Path]:
    """``env_file`` の 1 エントリを実パスへ解決する (解釈できなければ None)"""
    entry = _env_file_ref(entry)
    if entry is None:
        return None
    expanded = os.path.expandvars(entry)
    if '$' in expanded:
        # 未定義の変数が残っている = ここでは存在判定できない。触らずに残す。
        return None
    path = Path(expanded)
    return path if path.is_absolute() else base_dir / path


def _drop_missing_env_files(service: dict, base_dir: Path, service_name: str) -> None:
    """暗号化移行で消える機密ファイルへの ``env_file`` 参照のうち、実在しないものを落とす。

    機密を暗号化すると、それまで参照していた平文ファイルは無くなる。参照を
    残したままだと Docker Compose が起動時に落ちるため、生成する構成からは
    外す。値は環境変数として別途注入されるので失われない。

    落とす対象を :func:`compose_migrate.is_secret_entry` が真を返す既知の参照に
    **限る**のが要点。実在しない参照を無条件に落とすと、利用者のタイプミスや
    未配置の必須設定まで黙って成功扱いになり、本来 Compose が起動時に知らせて
    くれる構成の不備を隠してしまう。機密以外の欠落はそのまま残し、Compose に
    エラーを出させる。

    移行コマンドが ``compose.yml`` を書き換え済みなら、ここに来る時点で該当
    エントリは無い。手で書いた構成や書き換え前の状態に対する保険として働く。
    """
    entries = service.get('env_file')
    if entries is None:
        return
    if not isinstance(entries, list):
        entries = [entries]

    kept = []
    for entry in entries:
        ref = _env_file_ref(entry)
        resolved = _resolve_env_file_path(entry, base_dir)
        if (resolved is not None and not resolved.exists()
                and ref is not None and compose_migrate.is_secret_entry(ref)):
            logger.info(
                "%s: 実在しない機密の env_file 参照を除きました (%s)。"
                "機密は環境変数として渡されます", service_name, resolved)
            continue
        kept.append(entry)

    if kept:
        service['env_file'] = kept
    else:
        service.pop('env_file', None)


def _services_receiving_secrets(
    compose_file: Path, dev_service_name: str,
) -> Dict[str, Set[str]]:
    """機密を渡すべきサービスと、その**参照種別**を決める。

    判定は :func:`compose_migrate.services_with_secret_env_file` に任せ、
    **パース済みの YAML ではなく生テキスト**を渡す。移行後の ``compose.yml``
    では機密の ``env_file`` 参照がコメントアウトされ、YAML からは消えている
    ため、パース結果だけでは「元々その参照から機密を受け取っていたサービス」
    を復元できない。生テキストなら有効な参照とコメントアウトされた参照の
    両方を拾える。

    返すのがサービス名の集合ではなく種別つきの対応なのは、共通設定だけを
    参照していたサービスへプロジェクト固有の機密まで渡さないため。

    dev サービスは常に両方の種別を持つものとして含める。devbase 自身が機密を
    注入する前提のサービスで、``env_file`` を書いていない構成でも機密は渡す
    必要があるため。

    生テキストを読めない場合は dev サービスだけ (全件) にフォールバックする。
    判定に失敗したことを理由に全サービスへ機密を撒くと、必要のないコンテナに
    まで認証情報を渡すことになる。
    """
    both = {compose_migrate.TARGET_GLOBAL, compose_migrate.TARGET_PROJECT}
    receivers: Dict[str, Set[str]] = {dev_service_name: set(both)}
    try:
        text = compose_file.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as e:
        logger.warning(
            "%s を読めなかったため、機密は %s サービスにのみ渡します: %s",
            compose_file, dev_service_name, e)
        return receivers
    for name, targets in compose_migrate.services_with_secret_env_file(text).items():
        receivers.setdefault(name, set()).update(targets)
    return receivers


def _prepare_remote_mounts(
    scaled_services: dict, docker_home: Optional[str], remote: bool,
) -> None:
    """リモート扱いでの bind mount の ~ 展開と警告を行う (PLAN52 決定 7・8)。

    ``docker_home`` があれば全サービスの bind mount の ~ をリモート側の HOME で
    展開する。生成物だけが -f で渡るので、ここで絶対パスにしておけば compose の
    手元 HOME への展開は起きない。展開できない mount (~user / 相対パス) は一覧で
    警告する。``docker_home`` が無くリモート扱いのときは、手元のパスを指す mount
    を警告する (docker.home の指定を促す)。``scaled_services`` を破壊的に更新する。
    """
    if docker_home:
        unresolved = bind_mounts.expand_home(scaled_services, docker_home)
        if unresolved:
            logger.warning(
                "次の bind mount はリモートには無いパスを指すため書き換えていません "
                "(docker.home では代替できない ~user / 相対パス):\n  %s",
                "\n  ".join(unresolved))
    elif remote:
        unresolved = bind_mounts.collect_remote_warnings(scaled_services)
        if unresolved:
            logger.warning(
                "リモートの docker context で起動しますが、次の bind mount は手元のパスを"
                "指しています (リモートでは空ディレクトリになります)。~ を展開するには "
                "project.local.yml に docker.home を書いてください:\n  %s",
                "\n  ".join(unresolved))


def _drop_missing_env_files_for_all(services: dict, base_dir: Path) -> None:
    """すべてのサービスの ``env_file`` から、実在しないファイルを取り除く。"""
    for service_name, service_config in services.items():
        if isinstance(service_config, dict):
            _drop_missing_env_files(service_config, base_dir, service_name)


def _resolve_group_environment(
    dev_environment: Optional[Mapping[str, str]],
) -> Tuple[str, Dict[str, str]]:
    """アカウントグループを解決し、``(group_volume, dev_environment)`` を返す。

    アカウントグループはここで 1 度だけ解決し、マウント・ボリューム宣言・
    環境変数の 3 か所へ同じ値を配る。コンテナ側で解決し直させると、マウント
    されているボリュームと entrypoint が見ているグループ名がずれうる。
    不正な名前はここで DevbaseError になり、構成生成の時点で起動が止まる。
    """
    account_group = resolve_account_group()
    group_volume = get_group_volume(account_group)
    return group_volume, {
        **(dev_environment or {}),
        keys.DEVBASE_ACCOUNT_GROUP: account_group,
        # gcloud / gws の設定ディレクトリと解決済みの認証モード (PLAN39)
        **gcp_auth.container_env(os.environ),
        # NDF の状態をインスタンスごとの状態のボリュームへ向ける (#574)
        NDF_STATE_HOME: NDF_STATE_HOME_DIR,
    }


def _compute_dev_excluded(
    dev_service: dict, dev_environment: Mapping[str, str],
    secret_env_names: Sequence[str],
    global_env_names: Optional[Sequence[str]],
    project_env_names: Optional[Sequence[str]],
) -> Sequence[str]:
    """dev の列挙と生成物から外す GCP の変数名を返す。

    コンテナ内で使われない GCP の変数を **dev の列挙から外す**。名前が載ら
    なければ Compose はその変数をコンテナへ渡さないので、docker exec のシェル
    から見ても未設定になる。値を空にするだけでは entrypoint の外に効かない。

    外すのは 2 種類ある。ADC モードでの鍵ファイルのパス 2 変数
    (DefaultCredentialsError を避けるため) と、アクティブプロファイル以外の
    GCP_CREDENTIALS_BASE64__* および使われない後方互換キー (鍵の実体が他社の
    コンテナへ渡るのを防ぐため / issue #134)。判定は gcp_auth に集約する。

    除外は dev だけに効かせる。元々これらを env_file から受け取っていた
    非 dev サービス (独自に鍵を持つ batch 等) から値を奪うと、直書きを消すのと
    同じようにそのサービスを壊す。
    """
    auth_mode = dev_environment[keys.GCP_AUTH_MODE]
    # 候補は 3 か所から集める。機密の列挙・ホストの環境変数・元 compose.yml の
    # dev への直書きである。どれか 1 つでも欠けると、そこに書かれた別プロファイル
    # の鍵を外し損ねる。
    enumerated = [*secret_env_names,
                  *(global_env_names or ()),
                  *(project_env_names or ()),
                  *_service_env_names(dev_service)]
    return gcp_auth.dev_excluded_env_names(
        os.environ, auth_mode, enumerated)


def generate_scaled_compose(
    scale: int,
    compose_file: Path = None,
    dev_service_name: str = None,
    secret_env_names: Sequence[str] = (),
    global_env_names: Optional[Sequence[str]] = None,
    project_env_names: Optional[Sequence[str]] = None,
    dev_environment: Optional[Mapping[str, str]] = None,
    docker_home: Optional[str] = None,
    remote: bool = False,
    host_gateway_environment: Optional[Mapping[str, str]] = None,
) -> Path:
    """
    Generate scaled docker-compose file with per-instance volumes

    Args:
        scale: Number of container instances
        compose_file: Source compose file path (default: compose.yml)
        dev_service_name: Name of the development service to scale (default: from DEV_SERVICE_NAME env or 'dev')
        secret_env_names: コンテナへ列挙する機密の変数名 (全件)
        global_env_names: そのうち共通機密 (``$DEVBASE_ROOT/.env``) 由来のキー
        project_env_names: そのうちプロジェクト機密由来のキー
        dev_environment: dev サービスへ載せる devbase 由来の環境変数
            (PLAN32 の clone プラン ``DEVBASE_REPOS`` 等。機密ではない)
        docker_home: リモート側の HOME (PLAN52)。与えると全サービスの bind mount の
            ``~`` をこの値で展開する。ローカル扱いでは ``None`` のまま (compose の
            展開に委ねる)
        remote: リモート扱いか。``docker_home`` が無いときに、リモートに存在しない
            パスを指す mount を警告する
        host_gateway_environment: コンテナからホストの loopback へ届かせるときに dev の
            インスタンスで上書きする環境変数 (#295。``BAO_ADDR`` のホストを
            ``host.docker.internal`` にした値)。与えると dev のインスタンスへ
            ``host.docker.internal:host-gateway`` の行も足す。``network_mode: host`` の
            dev サービスには当てない

    非 dev サービスへは、そのサービスが元々 ``env_file`` で参照していた由来の
    キーだけを列挙する。由来の内訳が渡されない場合 (両方 ``None``) は全キーを
    両方の由来とみなす。

    Returns:
        Path to generated .docker-compose.scale.yml
    """
    compose_file = compose_file or Path("compose.yml")
    override_file = Path(".docker-compose.scale.yml")
    if dev_service_name is None:
        dev_service_name = get_dev_service_name()

    config = _load_compose_config(compose_file)

    # Extract dev service (configurable via DEV_SERVICE_NAME)
    services = config.get('services', {})
    _drop_missing_env_files_for_all(services, compose_file.resolve().parent)
    dev_service = services.get(dev_service_name)
    if not dev_service:
        raise DockerError(f"No '{dev_service_name}' service found in compose file")

    secret_services = _services_receiving_secrets(compose_file, dev_service_name)

    group_volume, dev_environment = _resolve_group_environment(dev_environment)
    dev_excluded = _compute_dev_excluded(
        dev_service, dev_environment, secret_env_names,
        global_env_names, project_env_names)
    secret_names = _SecretNames(
        secret_env_names, global_env_names, project_env_names,
        dev_excluded=dev_excluded)

    spec = _DevInstanceSpec(
        group_volume=group_volume,
        project_name=get_project_name(),
        host_id=_host_id_for_hostname(dev_service, dev_service_name),
        dev_environment=dev_environment,
        vscode_volume=_vscode_volume(dev_service),
        vscode_cache_volume=_vscode_cache_volume(dev_service),
        host_gateway_environment=host_gateway_environment,
    )

    scaled_services = _build_scaled_services(
        services, dev_service, dev_service_name, scale, spec,
        secret_names=secret_names,
        secret_services=secret_services,
    )

    # 列挙を絞るだけでは、元の compose.yml が environment に**直書き**している
    # 変数が生成物に残る。adc では dev に鍵を書かないので、鍵ファイルのパスが
    # 残っていること自体が DefaultCredentialsError の原因になる。同じ理屈で、
    # 鍵の実体 (GCP_CREDENTIALS_BASE64__*) を直書き・名前参照している compose.yml
    # は列挙の絞り込みを迂回して鍵をコンテナへ渡してしまう (issue #134)。
    # したがって除外集合は列挙と生成物の両方へ同じものを適用する。
    #
    # 鍵モードのガードは要らない。dev_excluded_env_names は key モードでは
    # 鍵パスの 2 変数を返さないので、「鍵モードでは直書きのパスを尊重する」挙動は
    # そのまま保たれる。
    #
    # 取り除くのは **dev インスタンスだけ**。`GCP_AUTH_MODE` は dev コンテナの
    # 認証方式の宣言であり、独自に鍵をマウントしている非 dev サービス (batch 等) の
    # 明示設定まで消すと、そのサービスを壊してしまう。
    _drop_dev_excluded(scaled_services, dev_service_name, scale, dev_excluded)

    _prepare_remote_mounts(scaled_services, docker_home, remote)

    scaled_config = {
        'services': scaled_services,
        'volumes': _build_volumes_section(
            config, scale, spec.group_volume, spec.vscode_volume,
            spec.vscode_cache_volume, project_name=spec.project_name),
        'networks': _build_networks_section(config),
    }

    _write_compose(scaled_config, override_file)
    return override_file


def _host_id_for_hostname(dev_service: dict, dev_service_name: str) -> Optional[str]:
    """固定するホスト名に使う docker の daemon の ID を読む (#574)。

    ホスト名を書かない dev サービス (ホストか別のコンテナのネットワークを使う) では docker を
    呼ばない。読めないときは警告を 1 行出し、ホスト名を固定しない。docker の接続先をまたいで
    同じホスト名になるより、作り直しで変わる方が害が小さいため。
    """
    network_mode = str(dev_service.get('network_mode') or '')
    if network_mode.startswith(_SHARED_UTS_NETWORK_MODES):
        return None
    host_id = docker_host_id()
    if host_id is None:
        logger.warning(
            "docker の接続先の ID を読めないため、%s のホスト名を固定しません"
            " (作り直すとホスト名が変わります)", dev_service_name)
        return None
    return host_id


def _vscode_volume(dev_service: dict) -> Optional[str]:
    """dev インスタンスの ``~/.vscode-server/bin`` へ足すボリューム名 (#463)。

    共通の VS Code Server ボリューム 1 本を、インスタンスの数に依らずどの dev
    インスタンスにも付ける。プロジェクトが自分で ``~/.vscode-server`` か
    ``~/.vscode-server/bin`` をマウントしている場合は、その指定を奪わず同じパスへ
    2 つ付けないよう ``None`` を返す。``~/.vscode-server/data`` など下の別のパス
    だけの指定は、``bin`` と重ならないので足す。
    """
    if (_declares_target(dev_service, VSCODE_SERVER_TARGET)
            or _declares_target(dev_service, VSCODE_BIN_TARGET)):
        return None
    return VSCODE_SERVER_VOLUME


def _vscode_cache_volume(dev_service: dict) -> Optional[str]:
    """dev インスタンスの ``/vscode`` へ足す Dev Containers の共有の置き場 (#507)。

    どの dev インスタンスにも同じ 1 本を付ける。プロジェクトが自分で ``/vscode`` を
    マウントしている場合は、その指定を奪わず ``None`` を返す。
    """
    if _declares_target(dev_service, VSCODE_CACHE_TARGET):
        return None
    return VSCODE_CACHE_VOLUME


def _drop_dev_excluded(scaled_services: dict, dev_service_name: str, scale: int,
                       dev_excluded) -> None:
    """dev インスタンスだけから除外集合の変数を取り除く (非 dev サービスは触らない)"""
    for index in range(1, scale + 1):
        service = scaled_services.get(f'{dev_service_name}-{index}')
        if isinstance(service, dict):
            _drop_env_names(service, dev_excluded)


def _write_compose(scaled_config: dict, override_file: Path) -> None:
    try:
        with open(override_file, 'w') as f:
            yaml.dump(
                scaled_config,
                f,
                default_flow_style=False,
                sort_keys=False,
                allow_unicode=True
            )
    except IOError as e:
        raise DockerError(f"Failed to write {override_file}: {e}")
