"""ssh の設定の配布: ``Host`` の区画の取り出しと ``SSH_CONFIG_BASE64`` の値の組み立て (#552)

標準ライブラリだけの純粋な処理。値は tar.gz を base64 にしたもので、メンバーは
``config`` と ``bin/<名前>`` だけである。復元の側 (``containers/base/entrypoint.sh``) と
名前・秘密鍵・上限の規則を揃える。揃っていることは ``unpack_check`` を通すテストで確かめる。
"""

import base64
import binascii
import io
import re
import tarfile
from typing import Dict, List, Tuple

#: base64 の文字列の上限 (復元の側と同じ)
MAX_VALUE_CHARS = 65536
#: 展開後の合計の上限
MAX_EXPANDED_BYTES = 256 * 1024
#: メンバー数の上限
MAX_MEMBERS = 32

#: 固定する AWS の環境変数。``ProxyCommand`` の ``env`` へ足す順
AWS_ENV_KEYS = ("AWS_PROFILE", "AWS_REGION", "AWS_DEFAULT_REGION")

_HOST_RE = re.compile(r"^\s*Host(?:\s+|\s*=\s*)(\S.*?)\s*$", re.IGNORECASE)
_MATCH_RE = re.compile(r"^\s*Match(?:\s|=|$)", re.IGNORECASE)
_PROXY_RE = re.compile(r"^(\s*ProxyCommand)(\s*=\s*|\s+)(\S.*?)\s*$", re.IGNORECASE)
_AWS_VALUE_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_SCRIPT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_ENV_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=")


def _host_patterns(line: str) -> List[str]:
    m = _HOST_RE.match(line)
    return m.group(1).split() if m else []


def _is_listable_host(line: str) -> bool:
    patterns = _host_patterns(line)
    return bool(patterns) and not any(c in p for p in patterns for c in "*?!")


def list_host_lines(text: str) -> List[str]:
    """設定の ``Host`` の行を、ワイルドカードを含むもの (``Host *`` など) を除いて並べる"""
    lines = []
    for raw in text.splitlines():
        if _is_listable_host(raw):
            lines.append(raw.strip())
    return lines


def extract_blocks(text: str, hosts: List[str]) -> Tuple[str, List[str]]:
    """選んだ ``Host`` の行の区画を原文のまま連結して返す

    区画は ``Host`` の行から、次の ``Host`` / ``Match`` の行の手前まで。
    2 つ目の値は、手元に無かった行。
    """
    wanted = set(hosts)
    found = set()
    out: List[str] = []
    selected = False
    for raw in text.splitlines(keepends=True):
        stripped = raw.strip()
        if _HOST_RE.match(raw):
            selected = stripped in wanted
            if selected:
                found.add(stripped)
        elif _MATCH_RE.match(raw):
            selected = False
        if selected:
            out.append(raw if raw.endswith("\n") else raw + "\n")
    missing = [h for h in hosts if h not in found]
    return "".join(out), missing


def _pin_command(command: str, aws_env: Dict[str, str]) -> Tuple[str, set]:
    """``ProxyCommand`` の値を書き換える。戻りは (新しい値, 固定された鍵の集合)"""
    words = command.split()
    if words and words[0] == "env":
        # env の直後の K=V の語を読み、書かれていない鍵だけ足す
        i = 1
        present = set()
        while i < len(words):
            m = _ENV_ASSIGN_RE.match(words[i])
            if not m:
                break
            present.add(m.group(1))
            i += 1
        add = [f"{k}={aws_env[k]}" for k in AWS_ENV_KEYS if k in aws_env and k not in present]
        new = " ".join(["env", *add, *words[1:]])
        return new, (present & set(AWS_ENV_KEYS)) | {k for k in aws_env if k in AWS_ENV_KEYS}
    add = [f"{k}={aws_env[k]}" for k in AWS_ENV_KEYS if k in aws_env]
    if not add:
        return command, set()
    return "env " + " ".join(add) + " " + command, set(aws_env)


def pin_aws_env(config: str, aws_env: Dict[str, str]) -> Tuple[str, List[str]]:
    """各 ``ProxyCommand <X>`` を ``ProxyCommand env K=V… <X>`` に書き換える

    2 つ目の値は、固定の AWS 環境が 1 つも掛からない ``ProxyCommand`` を持つ区画の ``Host`` の行
    (環境の値に負ける区画)。
    """
    for key, value in aws_env.items():
        if key not in AWS_ENV_KEYS:
            raise ValueError(f"固定できない環境変数です: {key}")
        if not isinstance(value, str) or not _AWS_VALUE_RE.match(value):
            raise ValueError(f"{key} の値に使えない文字があります")

    out: List[str] = []
    unpinned: List[str] = []
    current_host = ""
    block_unpinned = False

    def close_block() -> None:
        if block_unpinned and current_host and current_host not in unpinned:
            unpinned.append(current_host)

    for raw in config.splitlines(keepends=True):
        if _HOST_RE.match(raw) or _MATCH_RE.match(raw):
            close_block()
            current_host = raw.strip() if _HOST_RE.match(raw) else ""
            block_unpinned = False
            out.append(raw)
            continue
        m = _PROXY_RE.match(raw)
        if m:
            newline = "\n" if raw.endswith("\n") else ""
            new_cmd, fixed = _pin_command(m.group(3), aws_env)
            if not fixed:
                block_unpinned = True
            out.append(f"{m.group(1)}{m.group(2)}{new_cmd}{newline}")
        else:
            out.append(raw)
    close_block()
    return "".join(out), unpinned


def is_private_key(name: str, data: bytes) -> bool:
    """名前が ``id_`` で始まる、または本文に ``PRIVATE KEY`` の行があれば真"""
    base = name.rsplit("/", 1)[-1]
    if base.startswith("id_"):
        return True
    return any(b"PRIVATE KEY" in line for line in data.splitlines())


def _valid_member_name(name: str) -> bool:
    if name == "config":
        return True
    if not name.startswith("bin/"):
        return False
    return bool(_SCRIPT_NAME_RE.match(name[len("bin/"):]))


def pack_value(config: str, scripts: Dict[str, bytes]) -> str:
    """``config`` と ``bin/<名前>`` を tar.gz にして base64 で返す

    秘密鍵・不正な名前・上限超過は ``ValueError``。
    """
    members: Dict[str, Tuple[bytes, int]] = {}
    config_bytes = config.encode("utf-8")
    if is_private_key("config", config_bytes):
        raise ValueError("秘密鍵は配りません: config")
    members["config"] = (config_bytes, 0o644)
    for name, data in scripts.items():
        if not _SCRIPT_NAME_RE.match(name):
            raise ValueError(f"スクリプトの名前に使えない形です: {name}")
        if is_private_key(name, data):
            raise ValueError(f"秘密鍵は配りません: {name}")
        members[f"bin/{name}"] = (data, 0o755)

    if len(members) > MAX_MEMBERS:
        raise ValueError(f"メンバーが多すぎます（上限 {MAX_MEMBERS}）")
    if sum(len(d) for d, _ in members.values()) > MAX_EXPANDED_BYTES:
        raise ValueError(f"展開後が大きすぎます（上限 {MAX_EXPANDED_BYTES} バイト）")

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, (data, mode) in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = mode
            info.mtime = 0
            tar.addfile(info, io.BytesIO(data))
    value = base64.b64encode(buffer.getvalue()).decode("ascii")
    if len(value) > MAX_VALUE_CHARS:
        raise ValueError(f"値が大きすぎます（上限 {MAX_VALUE_CHARS} 文字）")
    return value


def unpack_check(value: str) -> Dict[str, bytes]:
    """復元の側と同じ規則で値を読み、置いてよいメンバーを返す

    読めない値・上限超過は ``ValueError``。通常のファイルでないメンバー・名前の不正なもの・
    秘密鍵は返さない。
    """
    if len(value) > MAX_VALUE_CHARS:
        raise ValueError(f"値が大きすぎます（上限 {MAX_VALUE_CHARS} 文字）")
    try:
        raw = base64.b64decode(value, validate=True)
        tar = tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz")
    except (binascii.Error, tarfile.TarError, OSError, EOFError) as exc:
        raise ValueError(f"値を読めません: {exc}") from exc

    result: Dict[str, bytes] = {}
    with tar:
        try:
            infos = tar.getmembers()
            if len(infos) > MAX_MEMBERS:
                raise ValueError(f"メンバーが多すぎます（上限 {MAX_MEMBERS}）")
            if sum(i.size for i in infos if i.isreg()) > MAX_EXPANDED_BYTES:
                raise ValueError(f"展開後が大きすぎます（上限 {MAX_EXPANDED_BYTES} バイト）")
            for info in infos:
                if not info.isreg() or not _valid_member_name(info.name):
                    continue
                f = tar.extractfile(info)
                if f is None:
                    continue
                data = f.read()
                if is_private_key(info.name, data):
                    continue
                result[info.name] = data
        except (tarfile.TarError, OSError, EOFError) as exc:
            raise ValueError(f"値を読めません: {exc}") from exc
    return result
