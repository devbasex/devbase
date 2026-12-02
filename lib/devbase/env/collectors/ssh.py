"""ssh の設定の取り込み: ``~/.ssh/config`` の ``Host`` の区画とスクリプトを ``SSH_CONFIG_BASE64`` へ (#552)

``env init`` が手元の設定から ``Host`` の行を選ばせ、選んだ内容を取り込みの選択
(``.env.sources.yml`` の ``ssh`` の項目) に残す。``env sync`` は取り込みの選択から値を作り直す。
値の組み立ての規則は :mod:`devbase.env.ssh_config` にある。

ログには選んだ ``Host`` の行の数・スクリプトの名前・警告だけを出し、値や本文は出さない。
"""

import hashlib
import shlex
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from devbase.env import keys, ssh_config
from devbase.env.collector import Collector
from devbase.env.host_import import HostImport
from devbase.env.store import EnvFile, safe_input
from devbase.log import get_logger

logger = get_logger(__name__)

STEP = "ssh の設定"

#: 取り込みの選択の ``type``
SOURCE_TYPE = "ssh_blocks"

#: macOS の ssh だけが読む指定。コンテナの ssh は不正な指定として拒む
_MAC_ONLY_OPTIONS = ("usekeychain",)


def _config_path() -> Path:
    return Path.home() / ".ssh" / "config"


def _read_config() -> Optional[str]:
    path = _config_path()
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _read_scripts(paths: List[str]) -> Optional[Dict[str, bytes]]:
    """スクリプトのパス → 名前 (ファイル名)・本文。読めないものがあれば名前を挙げて ``None``"""
    scripts: Dict[str, bytes] = {}
    for raw in paths:
        path = Path(raw).expanduser()
        try:
            scripts[path.name] = path.read_bytes()
        except OSError:
            logger.warning("%s: スクリプトを読めないため書きません: %s", STEP, raw)
            return None
    return scripts


def _mac_only_blocks(config: str) -> List[str]:
    """macOS だけの指定を含む区画の ``Host`` の行"""
    found: List[str] = []
    host = ""
    for line in config.splitlines():
        if ssh_config._HOST_RE.match(line):
            host = line.strip()
        elif host and line.split(None, 1)[:1] and line.split(None, 1)[0].lower() in _MAC_ONLY_OPTIONS:
            if host not in found:
                found.append(host)
    return found


def _build(selection: dict) -> Optional[Tuple[str, Dict[str, bytes]]]:
    """取り込みの選択から (固定済みの config, スクリプト) を作る。作れなければ理由を出して ``None``"""
    text = _read_config()
    if text is None:
        logger.warning("%s: ~/.ssh/config を読めないため書きません", STEP)
        return None
    hosts = list(selection.get("hosts") or [])
    if not hosts:
        logger.warning("%s: 選んだ Host の行がないため書きません", STEP)
        return None
    config, missing = ssh_config.extract_blocks(text, hosts)
    if missing:
        logger.warning("%s: 選んだ Host の行が ~/.ssh/config にないため書きません: %s",
                       STEP, ", ".join(missing))
        return None
    try:
        config, unpinned = ssh_config.pin_aws_env(config, dict(selection.get("aws_env") or {}))
    except ValueError as e:
        logger.warning("%s: 固定の AWS 環境が不正なため書きません: %s", STEP, e)
        return None
    for line in unpinned:
        logger.warning("%s: %s の ProxyCommand は固定の AWS 環境を持たず、コンテナの環境の値に負けます",
                       STEP, line)
    for line in _mac_only_blocks(config):
        logger.warning("%s: %s は macOS だけの指定 (UseKeychain) を含み、コンテナの ssh が"
                       "読めないため置かれません", STEP, line)
    scripts = _read_scripts(list(selection.get("scripts") or []))
    if scripts is None:
        return None
    return config, scripts


def encode_selection(selection: dict) -> Optional[str]:
    """取り込みの選択から ``SSH_CONFIG_BASE64`` の値を作る。作れなければ ``None`` (書き込みを見送る)"""
    built = _build(selection)
    if built is None:
        return None
    config, scripts = built
    try:
        value = ssh_config.pack_value(config, scripts)
    except ValueError as e:
        logger.warning("%s: 値を作れないため書きません: %s", STEP, e)
        return None
    logger.info("%s: Host の行 %d 件・スクリプト %s", STEP, len(selection.get("hosts") or []),
                ", ".join(sorted(scripts)) or "なし")
    return value


def selection_digest(selection: dict) -> Optional[str]:
    """取り込みの選択が指す手元の内容のハッシュ (変更の検出用)。警告は出さず、作れなければ ``None``

    値そのものは gzip の時刻で毎回変わり得るため、固定済みの config とスクリプトの本文で求める。
    """
    text = _read_config()
    hosts = list(selection.get("hosts") or [])
    if text is None or not hosts:
        return None
    config, missing = ssh_config.extract_blocks(text, hosts)
    if missing:
        return None
    try:
        config, _ = ssh_config.pin_aws_env(config, dict(selection.get("aws_env") or {}))
    except ValueError:
        return None
    scripts = {}
    for raw in selection.get("scripts") or []:
        try:
            scripts[Path(raw).expanduser().name] = Path(raw).expanduser().read_bytes()
        except OSError:
            return None
    h = hashlib.sha256()
    h.update(config.encode("utf-8"))
    for name in sorted(scripts):
        h.update(b"\0" + name.encode("utf-8") + b"\0" + scripts[name])
    return h.hexdigest()


def _ask_scripts() -> List[str]:
    raw = safe_input("同梱するスクリプトのパス (空白区切り。ProxyCommand が呼ぶもの。空で無し): ")
    try:
        return shlex.split(raw)
    except ValueError:
        logger.info("%s: スクリプトのパスとして読めないため、同梱しません", STEP)
        return []


def _ask_aws_env() -> Dict[str, str]:
    """``ProxyCommand`` に固定する AWS 環境を尋ねる。空は固定しない"""
    aws_env: Dict[str, str] = {}
    for key in ssh_config.AWS_ENV_KEYS:
        value = safe_input(f"{key} (ProxyCommand に固定する値。空で固定しない): ").strip()
        if not value:
            continue
        if not ssh_config._AWS_VALUE_RE.match(value):
            logger.warning("%s: %s の値に使えない文字があるため固定しません", STEP, key)
            continue
        aws_env[key] = value
    return aws_env


def collect_ssh_config(env_file: EnvFile, *, host: HostImport) -> None:
    """``~/.ssh/config`` の ``Host`` の行を選ばせ、選んだ内容を ``SSH_CONFIG_BASE64`` へ書く"""
    print("\n=== ssh の設定 ===")
    text = _read_config()
    if text is None:
        logger.info("%s: ~/.ssh/config がありません", STEP)
        return
    names = ssh_config.list_host_lines(text)
    if not names:
        logger.info("%s: ~/.ssh/config に配れる Host の行がありません", STEP)
        return
    selection = host.choose(STEP, f"~/.ssh/config の Host の行 ({len(names)}件):", names,
                            "例: 1,3 / all で全部 / 空で取り込まない")
    if not selection:
        host.declined(STEP)
        return
    chosen = [names[i] for i in selection.indexes]
    scripts = _ask_scripts()
    aws_env = _ask_aws_env()
    chosen_selection = {"hosts": chosen, "scripts": scripts, "aws_env": aws_env}
    encoded = encode_selection(chosen_selection)
    if not encoded:
        return
    env_file.set(keys.SSH_CONFIG_BASE64, encoded)
    logger.info("%s: エンコード完了 (%d 文字)", keys.SSH_CONFIG_BASE64, len(encoded))
    host.record("ssh", chosen_selection)


COLLECTOR = Collector(
    name="ssh",
    display_name="ssh の設定 (SSH_CONFIG_BASE64)",
    collect_fn=collect_ssh_config,
    source_files=["~/.ssh/config"],
    source_type=SOURCE_TYPE,
    host_import=True,
)
